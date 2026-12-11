from datetime import date, timedelta
from decimal import Decimal
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.auth.models import Permission
from django.conf import settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import CommandError
from django.http import Http404
from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AdminProfile, DirectorProfile
from apps.accounts.management.commands import migrate_staging
from apps.calendarapp.models import CalendarEvent
from apps.grades.models import Grade
from apps.leadership.models import LeadershipResource
from apps.reports.models import BiWeeklyReport, ReportingPeriod
from apps.students.models import FinancialRecord, Payment, StudentProfile
from apps.teachers.models import TeacherProfile
from aspireacademy.media_views import serve_media


class PublicMediaSecurityTests(SimpleTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.media_root = Path(self.temp.name) / 'media'
        self.media_root.mkdir()
        self.settings_override = self.settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        public = self.media_root / 'news'
        public.mkdir()
        (public / 'public.txt').write_bytes(b'public')

    def test_public_file_is_served_and_traversal_is_denied(self):
        response = self.client.get(reverse('serve_media', args=['news/public.txt']))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'public')
        response.close()
        request = RequestFactory().get('/')
        for path in ('../outside.txt', 'news/../../outside.txt', '/absolute.txt'):
            with self.subTest(path=path), self.assertRaises(Http404):
                serve_media(request, path)

    def test_symlinks_to_private_and_outside_files_are_denied(self):
        private = self.media_root / 'leadership_private'
        private.mkdir()
        (private / 'private.txt').write_bytes(b'private')
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (outside / 'outside.txt').write_bytes(b'outside')
        try:
            (self.media_root / 'private-alias').symlink_to(private, target_is_directory=True)
            (self.media_root / 'news' / 'nested-alias').symlink_to(outside, target_is_directory=True)
            (self.media_root / 'news' / 'file-alias.txt').symlink_to(private / 'private.txt')
        except OSError as exc:
            self.skipTest(f'Symlink creation is unavailable: {exc.__class__.__name__}')
        for path in ('private-alias/private.txt', 'news/nested-alias/outside.txt', 'news/file-alias.txt'):
            with self.subTest(path=path):
                response = self.client.get(reverse('serve_media', args=[path]))
                try:
                    self.assertEqual(response.status_code, 404)
                finally:
                    response.close()

    def test_missing_files_and_filesystem_errors_return_404(self):
        self.assertEqual(self.client.get(reverse('serve_media', args=['news/missing.txt'])).status_code, 404)
        with patch.object(Path, 'resolve', side_effect=PermissionError):
            with self.assertRaises(Http404):
                serve_media(RequestFactory().get('/'), 'news/public.txt')


class DatabaseURLSettingsTests(SimpleTestCase):
    def test_invalid_database_url_does_not_fall_back_to_sqlite(self):
        settings_file = Path(__file__).resolve().parents[2] / 'aspireacademy' / 'settings.py'
        with patch.dict(os.environ, {
            'DJANGO_DEBUG': 'True',
            'DATABASE_URL': 'invalid-scheme://user:synthetic-secret@host/database',
        }):
            with self.assertRaisesMessage(ImproperlyConfigured, 'Invalid DATABASE_URL') as raised:
                runpy.run_path(str(settings_file))
        self.assertNotIn('synthetic-secret', str(raised.exception))

    def test_valid_postgresql_database_url_is_used(self):
        settings_file = Path(__file__).resolve().parents[2] / 'aspireacademy' / 'settings.py'
        with patch.dict(os.environ, {
            'DJANGO_DEBUG': 'True',
            'DATABASE_URL': 'postgresql://synthetic:synthetic@localhost/synthetic',
        }):
            configured = runpy.run_path(str(settings_file))
        self.assertEqual(configured['DATABASES']['default']['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(configured['DATABASES']['default']['NAME'], 'synthetic')

    def test_sqlite_url_and_unset_database_url(self):
        settings_file = Path(__file__).resolve().parents[2] / 'aspireacademy' / 'settings.py'
        for url in ('sqlite:///:memory:', ''):
            with self.subTest(url=url), patch.dict(os.environ, {
                'DJANGO_DEBUG': 'True',
                'DATABASE_URL': url,
                'DATABASE_ENGINE': 'django.db.backends.sqlite3',
                'DATABASE_NAME': ':memory:',
            }):
                configured = runpy.run_path(str(settings_file))
                self.assertEqual(configured['DATABASES']['default']['ENGINE'], 'django.db.backends.sqlite3')
                self.assertEqual(configured['DATABASES']['default']['NAME'], ':memory:')


class StagingMigrationSafetyTests(SimpleTestCase):
    def setUp(self):
        self.environment = {
            'APP_ENVIRONMENT': 'staging',
            'DATABASE_URL': 'postgresql://synthetic',
            'STAGING_DB_EXPECTED_HOST': 'staging-db',
            'STAGING_DB_EXPECTED_PORT': '5432',
            'STAGING_DB_EXPECTED_NAME': 'staging',
        }
        self.database = {
            'ENGINE': 'django.db.backends.postgresql',
            'HOST': 'staging-db',
            'PORT': '5432',
            'NAME': 'staging',
            'OPTIONS': {'sslmode': 'require'},
        }

    def test_only_matching_explicit_staging_target_runs_migrations(self):
        with patch.dict(os.environ, self.environment, clear=True), \
                patch.object(settings, 'DATABASES', {'default': self.database}), \
                patch.object(migrate_staging, 'call_command') as migrate:
            migrate_staging.Command().handle(verbosity=0)
        migrate.assert_called_once_with('migrate', database='default', interactive=False, verbosity=0)

    def test_unverified_targets_are_rejected_without_migrating(self):
        cases = [
            ({'APP_ENVIRONMENT': 'production'}, {}),
            ({'DATABASE_URL': ''}, {}),
            ({'STAGING_DB_EXPECTED_HOST': ''}, {}),
            ({}, {'ENGINE': 'django.db.backends.sqlite3'}),
            ({}, {'HOST': 'production-db'}),
            ({}, {'PORT': '5433'}),
            ({}, {'NAME': 'production'}),
            ({}, {'OPTIONS': {'host': 'production-db'}}),
            ({}, {'OPTIONS': {'service': 'production'}}),
        ]
        for environment_changes, database_changes in cases:
            with self.subTest(environment=environment_changes, database=database_changes):
                environment = {**self.environment, **environment_changes}
                database = {**self.database, **database_changes}
                with patch.dict(os.environ, environment, clear=True), \
                        patch.object(settings, 'DATABASES', {'default': database}), \
                        patch.object(migrate_staging, 'call_command') as migrate:
                    with self.assertRaises(CommandError):
                        migrate_staging.Command().handle(verbosity=0)
                    migrate.assert_not_called()


class DirectorProvisioningTests(TestCase):
    def test_staff_and_superusers_are_rejected_without_changing_their_accounts(self):
        for staff, superuser in ((True, False), (False, True), (True, True)):
            with self.subTest(staff=staff, superuser=superuser):
                user = User.objects.create_user(
                    username=f'privileged-{staff}-{superuser}',
                    is_staff=staff, is_superuser=superuser,
                )
                AdminProfile.objects.create(user=user, approved=True)
                with self.assertRaises(ValidationError):
                    DirectorProfile.objects.create(user=user, approved=True)
                user.refresh_from_db()
                self.assertEqual(user.is_staff, staff)
                self.assertEqual(user.is_superuser, superuser)
                self.assertTrue(user.admin_profile.approved)
                self.assertFalse(DirectorProfile.objects.filter(user=user).exists())

    def test_admin_form_reports_invalid_privileged_user(self):
        admin = User.objects.create_superuser(username='director-admin', password='password123')
        target = User.objects.create_superuser(username='existing-admin', password='password123')
        self.client.force_login(admin)
        response = self.client.post(reverse('admin:accounts_directorprofile_add'), {
            'user': target.pk, 'approved': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Staff and superuser accounts cannot have a Director profile.')
        target.refresh_from_db()
        self.assertTrue(target.is_staff)
        self.assertTrue(target.is_superuser)
        self.assertFalse(DirectorProfile.objects.filter(user=target).exists())


class LoginCsrfTests(TestCase):
    ORIGIN = 'https://aspire-portal.onrender.com'

    def setUp(self):
        self.user = User.objects.create_user(username='csrf-user', password='password123')
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST='aspire-portal.onrender.com')
        self.url = reverse('accounts:login')
        patcher = self.settings(
            CSRF_COOKIE_SECURE=True, SESSION_COOKIE_SECURE=True, SECURE_SSL_REDIRECT=False,
            ALLOWED_HOSTS=['aspire-portal.onrender.com'], CSRF_TRUSTED_ORIGINS=[self.ORIGIN],
        )
        patcher.enable()
        self.addCleanup(patcher.disable)

    def _token(self):
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertTrue(self.client.cookies['csrftoken']['secure'])
        return self.client.cookies['csrftoken'].value, response.content.decode()

    def _post(self, data, **extra):
        return self.client.post(self.url, data, secure=True, HTTP_ORIGIN=self.ORIGIN, **extra)

    def test_login_page_is_not_cacheable_and_always_sets_the_csrf_cookie(self):
        response = self.client.get(self.url, secure=True)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('csrftoken', response.cookies)

    def test_post_without_or_with_wrong_token_is_rejected(self):
        self._token()
        credentials = {'username': 'csrf-user', 'password': 'password123'}
        self.assertEqual(self._post(credentials).status_code, 403)
        self.assertEqual(self._post({**credentials, 'csrfmiddlewaretoken': 'x' * 64}).status_code, 403)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_form_has_one_token_and_posts_to_login_endpoint(self):
        _, html = self._token()
        self.assertEqual(html.count('<form'), 1)
        self.assertEqual(html.count('name="csrfmiddlewaretoken"'), 1)
        self.assertIn(f'action="{self.url}"', html)
        self.assertLess(html.index('<form'), html.index('csrfmiddlewaretoken'))
        self.assertLess(html.index('csrfmiddlewaretoken'), html.index('</form>'))

    def test_reusing_a_token_after_login_is_rejected_by_csrf(self):
        import re
        _, html = self._token()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
        data = {'username': 'csrf-user', 'password': 'password123', 'csrfmiddlewaretoken': token}
        self.assertEqual(self._post(data).status_code, 302)
        self.assertEqual(self._post(data).status_code, 403)

    def test_valid_token_logs_in_and_keeps_role_routing(self):
        import re
        _, html = self._token()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
        response = self._post({'username': 'csrf-user', 'password': 'password123', 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('accounts:accounts_home'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_invalid_credentials_with_valid_token_show_login_error_not_csrf_failure(self):
        import re
        _, html = self._token()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
        response = self._post({'username': 'csrf-user', 'password': 'wrong', 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid username or password.')


class DirectorSecurityTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.director = User.objects.create_user(
            username='security-director',
            password='password123',
        )
        self.profile = DirectorProfile.objects.create(
            user=self.director,
            approved=True,
        )

    def test_director_flags_are_non_privileged(self):
        self.director.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertFalse(self.director.is_staff)
        self.assertFalse(self.director.is_superuser)
        self.assertTrue(self.profile.approved)

        self.director.is_staff = True
        self.director.is_superuser = True
        self.director.save()
        self.director.refresh_from_db()
        self.assertFalse(self.director.is_staff)
        self.assertFalse(self.director.is_superuser)

    def test_unapproved_and_inactive_directors_cannot_login_or_access_urls(self):
        unapproved = User.objects.create_user(username='pending-director', password='password123')
        DirectorProfile.objects.create(user=unapproved, approved=False)

        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'pending-director', 'password': 'password123'},
        )
        self.assertContains(response, 'awaiting administrator approval')
        self.assertFalse('_auth_user_id' in self.client.session)

        inactive = User.objects.create_user(
            username='inactive-director',
            password='password123',
            is_active=False,
        )
        DirectorProfile.objects.create(user=inactive, approved=True)
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'inactive-director', 'password': 'password123'},
        )
        self.assertContains(response, 'Invalid username or password')

    def test_approved_director_cannot_access_admin_or_finance(self):
        self.client.login(username='security-director', password='password123')

        self.assertEqual(self.client.get('/admin/').status_code, 403)

        finance_urls = [
            reverse('finance:finance_dashboard'),
            reverse('finance:finance_expenses'),
            reverse('finance:finance_expense_add'),
            reverse('finance:finance_budget_management'),
            reverse('finance:finance_income_management'),
            reverse('finance:finance_profit_loss'),
            reverse('finance:finance_monthly_reports'),
            reverse('finance:finance_export_excel', args=['expenses']),
        ]
        for url in finance_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertIn(response.status_code, (403, 404))

    def test_director_cannot_mutate_role_specific_backend_endpoints(self):
        self.client.login(username='security-director', password='password123')

        forbidden_posts = [
            (reverse('grades_entry'), {}),
            (reverse('reports:admin_reports_dashboard'), {'action': 'publish'}),
            (reverse('leadership:create_message'), {
                'title': 'Unauthorized',
                'category': 'operations',
                'content': 'Unauthorized change.',
            }),
            (reverse('leadership:create_document'), {}),
            (reverse('calendar_index'), {'title': 'Unauthorized event'}),
        ]
        for url, data in forbidden_posts:
            with self.subTest(url=url):
                response = self.client.post(url, data)
                self.assertIn(response.status_code, (302, 403, 404))

        read_only_urls = [
            reverse('teachers_dashboard'),
            reverse('teachers_attendance_workspace'),
            reverse('teachers_exams_workspace'),
            reverse('students_dashboard'),
            reverse('student_profile'),
        ]
        for url in read_only_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertIn(response.status_code, (302, 403, 404))

    def test_director_cannot_read_private_media(self):
        self.client.login(username='security-director', password='password123')

        resources = self.client.get(reverse('leadership:resources'))
        self.assertEqual(resources.status_code, 200)

        self.assertEqual(
            self.client.get(reverse('serve_media', args=['leadership_private/secret.pdf'])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('serve_media', args=['finance/receipts/receipt.pdf'])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('serve_media', args=['invoices/receipt.pdf'])).status_code,
            404,
        )


class DirectorRevocationTests(TestCase):
    def setUp(self):
        media_dir = TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        media_settings = self.settings(MEDIA_ROOT=media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        self.director = User.objects.create_user(username='revocation-director', password='password123')
        self.profile = DirectorProfile.objects.create(user=self.director, approved=True)
        CalendarEvent.objects.create(
            title='Private calendar test event',
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 1),
            is_global=True,
        )
        self.resource = LeadershipResource.objects.create(
            title='Test policy',
            category='governance',
            director_classification=LeadershipResource.DIRECTOR_NON_FINANCIAL,
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('policy.pdf', b'%PDF-1.7\nexample'),
        )
        reviewer = User.objects.create_user(username='revocation-reviewer')
        AdminProfile.objects.create(user=reviewer, approved=True)
        self.resource.approve_director_release(reviewer)
        self.urls = [
            reverse('accounts:director_dashboard'),
            reverse('leadership:resources'),
            reverse('leadership:open_document', args=[self.resource.pk]),
            reverse('calendar_index'),
            reverse('accounts:director_academic_reports'),
            reverse('accounts:director_teacher_overview'),
        ]
        self.assertTrue(self.client.login(username='revocation-director', password='password123'))

    def test_revoked_approval_denies_existing_session_on_every_workspace(self):
        for url in self.urls:
            with self.subTest(stage='approved', url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                response.close()
        self.assertContains(self.client.get(reverse('calendar_index')), 'Private calendar test event')
        session_key = self.client.session.session_key
        self.profile.approved = False
        self.profile.save(update_fields=['approved'])

        for url in self.urls:
            with self.subTest(stage='revoked', url=url):
                response = self.client.get(url)
                self.assertIn(response.status_code, (302, 403))
                self.assertNotContains(response, 'Private calendar test event', status_code=response.status_code)
                response.close()
        self.assertEqual(self.client.session.session_key, session_key)
        self.assertEqual(self.client.post(reverse('calendar_index')).status_code, 403)

    def test_deactivation_denies_existing_session_on_every_workspace(self):
        self.assertContains(self.client.get(reverse('calendar_index')), 'Private calendar test event')
        self.director.is_active = False
        self.director.save(update_fields=['is_active'])
        for url in self.urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith(reverse('accounts:login')))

    def test_other_profiles_do_not_override_director_revocation_or_read_only_access(self):
        TeacherProfile.objects.create(user=self.director, department='Test', approved=True)
        AdminProfile.objects.create(user=self.director, approved=True)
        self.assertEqual(self.client.get(reverse('accounts:admin_dashboard')).status_code, 403)
        response = self.client.get(reverse('leadership:resources'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.post(reverse('leadership:create_message'), {
            'title': 'Unauthorized',
            'category': 'operations',
            'content': 'Unauthorized change',
        }).status_code, 403)

        self.profile.approved = False
        self.profile.save(update_fields=['approved'])
        for url in (reverse('calendar_index'), reverse('leadership:resources'),
                    reverse('leadership:open_document', args=[self.resource.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_overlapping_roles_cannot_access_finances_or_change_grades(self):
        student = StudentProfile.objects.create(
            user=self.director, student_id='overlap-student', current_class='A', approved=True,
        )
        TeacherProfile.objects.create(user=self.director, department='Test', approved=True)
        AdminProfile.objects.create(user=self.director, approved=True)
        FinancialRecord.objects.create(
            student=student, term='term1', year=2026, school_tuition=Decimal('1234.56'),
        )
        grade = Grade.objects.create(student=student, subject='Math', term='term1', percentage=65)
        self.director.user_permissions.add(Permission.objects.get(codename='change_grade'))
        CalendarEvent.objects.create(
            title='Class-only event', start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 1), target_class='A', is_global=False,
        )
        self.assertRedirects(
            self.client.get(reverse('accounts:accounts_home')),
            reverse('accounts:director_dashboard'),
        )
        self.assertNotContains(self.client.get(reverse('calendar_index')), 'Class-only event')

        for approved in (True, False):
            self.profile.approved = approved
            self.profile.save(update_fields=['approved'])
            with self.subTest(approved=approved):
                for url in (
                    reverse('students_dashboard'),
                    reverse('student_profile'),
                    reverse('payment_receipt', args=['synthetic-receipt']),
                    reverse('teachers_dashboard'),
                    reverse('teachers_attendance_workspace'),
                    reverse('reports:teacher_periods'),
                    reverse('reports:admin_reports_dashboard'),
                    reverse('finance:finance_dashboard'),
                    reverse('finance:finance_export_excel', args=['expenses']),
                    reverse('accounts:admin_dashboard'),
                ):
                    self.assertEqual(self.client.get(url).status_code, 403, url)
                response = self.client.post(reverse('grades_entry'), {
                    'student_id': str(student.pk), 'subject': 'Math',
                    'term': 'term1', 'percentage': '88',
                })
                self.assertEqual(response.status_code, 403)
                grade.refresh_from_db()
                self.assertEqual(grade.percentage, Decimal('65'))
                response = self.client.post(reverse('grades_entry'), {
                    'student_id': str(student.pk), 'subject': 'Science',
                    'term': 'term1', 'percentage': '88',
                })
                self.assertEqual(response.status_code, 403)
                self.assertEqual(Grade.objects.filter(student=student).count(), 1)

    def test_director_cannot_use_unlisted_media_or_post_to_read_only_views(self):
        from django.conf import settings

        attachment = Path(settings.MEDIA_ROOT) / 'assignments' / 'test.txt'
        attachment.parent.mkdir()
        attachment.write_text('private test attachment')
        self.assertEqual(
            self.client.get(reverse('serve_media', args=['assignments/test.txt'])).status_code, 404,
        )
        self.assertEqual(self.client.post(reverse('accounts:director_dashboard')).status_code, 403)
        self.assertEqual(self.client.post(reverse('accounts:director_academic_reports')).status_code, 403)
        self.assertEqual(self.client.get(reverse('accounts:change_password')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 302)


class DirectorWorkspaceDetailsTests(TestCase):
    def setUp(self):
        director = User.objects.create_user(username='details-director')
        DirectorProfile.objects.create(user=director, approved=True)
        self.client.force_login(director)
        self.student = StudentProfile.objects.create(
            user=User.objects.create_user(username='details-student', first_name='Synthetic', last_name='Student'),
            student_id='SYN-001', current_class='Form A', approved=True,
        )
        now = timezone.now()
        self.period = ReportingPeriod.objects.create(
            name='First reporting period', start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 14), term='term1', year=2026,
            submission_opens=now, submission_deadline=now, approval_deadline=now,
        )

    def test_calendar_shows_global_event_details_but_not_class_events(self):
        CalendarEvent.objects.create(
            title='School-wide event', description='Synthetic event details',
            start_date=date(2026, 3, 10), end_date=date(2026, 3, 12), is_global=True,
        )
        CalendarEvent.objects.create(
            title='Class-only event', description='Private class details',
            start_date=date(2026, 3, 11), end_date=date(2026, 3, 11),
            target_class='Form A', is_global=False,
        )
        url = reverse('calendar_index')
        response = self.client.get(url)
        for value in ('School-wide event', 'Synthetic event details', 'Mar 10, 2026', 'Mar 12, 2026'):
            self.assertContains(response, value)
        self.assertNotContains(response, 'Class-only event')
        self.assertNotContains(response, 'Private class details')
        self.assertEqual(self.client.post(url, {'title': 'Unauthorized'}).status_code, 403)
        self.assertEqual(CalendarEvent.objects.count(), 2)

    def test_published_commentary_is_visible_but_other_report_data_is_not(self):
        BiWeeklyReport.objects.create(
            period=self.period, student=self.student, status='published',
            content={
                'strengths': 'Synthetic strength',
                'subject_comments': {'Mathematics': 'Synthetic subject comment'},
                'draft_academic_entries': {'Mathematics': 'SECRET SCORE'},
            },
            approval_notes='PRIVATE APPROVAL NOTE',
        )
        other_period = ReportingPeriod.objects.create(
            name='Draft period', start_date=date(2026, 2, 1),
            end_date=date(2026, 2, 14), term='term2', year=2026,
            submission_opens=timezone.now(), submission_deadline=timezone.now(),
            approval_deadline=timezone.now(),
        )
        BiWeeklyReport.objects.create(
            period=other_period, student=self.student, status='draft',
            content={'strengths': 'PRIVATE DRAFT'},
        )
        url = reverse('accounts:director_academic_reports')
        response = self.client.get(url, {'year': '2026', 'term': 'term1'})
        for value in ('Synthetic Student', 'SYN-001', 'Form A', 'First reporting period',
                      'Synthetic strength', 'Synthetic subject comment'):
            self.assertContains(response, value)
        for value in ('PRIVATE DRAFT', 'SECRET SCORE', 'PRIVATE APPROVAL NOTE'):
            self.assertNotContains(response, value)
        self.assertIn('no-store', response['Cache-Control'])
        response = self.client.get(url, {'term': 'term2'})
        self.assertNotContains(response, 'Synthetic strength')
        self.assertContains(response, 'No published reports match')
        self.assertContains(self.client.get(url, {'year': 'not-a-year'}), 'Choose a valid reporting year.')
        self.assertContains(self.client.get(url, {'term': 'invalid'}), 'Choose a valid term.')

    def test_teacher_details_show_only_approved_staff(self):
        approved = User.objects.create_user(username='details-teacher', first_name='Approved', last_name='Teacher')
        TeacherProfile.objects.create(
            user=approved, department='Science', approved=True,
            work_email='teacher@example.test', phone_number='555-0101',
        )
        pending = User.objects.create_user(username='pending-teacher', first_name='Pending', last_name='Teacher')
        TeacherProfile.objects.create(user=pending, department='Private Department', approved=False)
        response = self.client.get(reverse('accounts:director_teacher_overview'))
        for value in ('Approved Teacher', 'Science', 'teacher@example.test', '555-0101',
                      'Class allocations are not available'):
            self.assertContains(response, value)
        self.assertNotContains(response, 'Pending Teacher')
        self.assertNotContains(response, 'Private Department')
        self.assertIn('no-store', response['Cache-Control'])

    def test_published_reports_are_paginated_without_losing_filters(self):
        for index in range(26):
            student = StudentProfile.objects.create(
                user=User.objects.create_user(username=f'pagination-student-{index}'),
                student_id=f'PAGE-{index}', current_class='Form A', approved=True,
            )
            BiWeeklyReport.objects.create(period=self.period, student=student, status='published')
        url = reverse('accounts:director_academic_reports')
        response = self.client.get(url, {'year': '2026', 'term': 'term1'})
        self.assertContains(response, 'Page 1 of 2')
        self.assertContains(response, 'year=2026&amp;term=term1&amp;page=2')
        response = self.client.get(url, {'year': '2026', 'term': 'term1', 'page': 2})
        self.assertContains(response, 'Page 2 of 2')
        self.assertEqual(len(response.context['reports_page']), 1)


class AccountsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='student1', password='password123')

    def test_director_profile_is_routed_to_directors_dashboard(self):
        director_user = User.objects.create_user(username='director1', password='password123')
        DirectorProfile.objects.create(user=director_user, approved=True)
        self.client.login(username='director1', password='password123')

        response = self.client.get(reverse('accounts:accounts_home'))
        self.assertRedirects(response, reverse('accounts:director_dashboard'))

        dashboard = self.client.get(reverse('accounts:director_dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, 'Welcome, Director')
        self.assertContains(dashboard, 'Leadership Resources')
        self.assertContains(dashboard, 'Open Resources')
        self.assertContains(dashboard, 'School Calendar')
        self.assertContains(dashboard, 'Academic Reports')
        self.assertContains(dashboard, 'Teacher Overview')

    def test_login_page_loads(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Login')

    def test_login_invalid(self):
        response = self.client.post(reverse('accounts:login'), {'username': 'student1', 'password': 'wrong'})
        self.assertContains(response, 'Invalid username or password.')

    def test_authenticated_redirects_home(self):
        self.client.login(username='student1', password='password123')
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 302)

    def test_signup_student_creates_profile_and_sends_email(self):
        response = self.client.post(
            reverse('accounts:signup'),
            {
                'username': 'student2',
                'password': 'password456',
                'email': 'student2@example.com',
                'role': 'student',
                'student_id': 'S002',
                'current_class': 'Form 1',
            },
        )
        user = User.objects.get(username='student2')
        self.assertTrue(hasattr(user, 'student_profile'))
        self.assertEqual(user.student_profile.student_id, 'S002')
        # email verification flow removed; no verification email should be sent
        self.assertEqual(len(mail.outbox), 0)

    # email verification endpoints are deprecated in this flow; tests removed

    def test_signup_admin_auto_approves_first_five(self):
        for i in range(4):
            response = self.client.post(
                reverse('accounts:signup'),
                {
                    'username': f'admin{i}',
                    'password': 'password123',
                    'email': f'admin{i}@example.com',
                    'role': 'admin',
                },
            )
            self.assertEqual(response.status_code, 302)
            admin_user = User.objects.get(username=f'admin{i}')
            self.assertTrue(admin_user.is_staff)
            self.assertTrue(admin_user.is_superuser)
            self.assertTrue(admin_user.admin_profile.approved)

        response = self.client.post(
            reverse('accounts:signup'),
            {
                'username': 'admin4',
                'password': 'password123',
                'email': 'admin4@example.com',
                'role': 'admin',
            },
        )
        admin_user = User.objects.get(username='admin4')
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.admin_profile.approved)

        response = self.client.post(
            reverse('accounts:signup'),
            {
                'username': 'admin5',
                'password': 'password123',
                'email': 'admin5@example.com',
                'role': 'admin',
            },
        )
        admin_user = User.objects.get(username='admin5')
        self.assertFalse(admin_user.is_staff)
        self.assertFalse(admin_user.is_superuser)
        self.assertFalse(admin_user.admin_profile.approved)

    def test_signup_admin_rejects_when_admin_limit_reached(self):
        for i in range(10):
            admin_user = User.objects.create_user(
                username=f'admin{i}',
                password='password123',
                email=f'admin{i}@example.com',
            )
            AdminProfile.objects.create(user=admin_user, email_verified=True, approved=True)

        response = self.client.post(
            reverse('accounts:signup'),
            {
                'username': 'admin_new',
                'password': 'password456',
                'email': 'admin_new@example.com',
                'role': 'admin',
            },
        )

        self.assertContains(response, 'Maximum number of admins reached')
        self.assertFalse(User.objects.filter(username='admin_new').exists())

    def test_admin_approvals_promotes_admin_to_superuser(self):
        admin_user = User.objects.create_superuser(username='superadmin', email='superadmin@example.com', password='password123')
        AdminProfile.objects.create(user=admin_user, email_verified=True, approved=True)
        self.client.login(username='superadmin', password='password123')

        pending_user = User.objects.create_user(username='pendingadmin', password='password123', email='pending@example.com')
        pending_profile = AdminProfile.objects.create(user=pending_user, email_verified=True, approved=False)

        response = self.client.post(
            reverse('accounts:admin_approvals'),
            {'action': 'approve', 'profile_id': str(pending_profile.id)},
            follow=True,
        )

        self.assertContains(response, 'Approved pendingadmin')
        pending_user.refresh_from_db()
        pending_profile.refresh_from_db()
        self.assertTrue(pending_user.is_superuser)
        self.assertTrue(pending_user.is_staff)
        self.assertTrue(pending_profile.approved)

    def test_admin_home_is_not_blocked_by_missing_student_or_teacher_profile(self):
        user = User.objects.create_user(username='admin1', password='password123')
        AdminProfile.objects.create(user=user, approved=True)
        self.client.login(username='admin1', password='password123')

        response = self.client.get(reverse('accounts:accounts_home'))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('accounts:admin_dashboard'))

    def test_admin_dashboard_page_renders(self):
        user = User.objects.create_user(username='admin3', password='password123')
        AdminProfile.objects.create(user=user, approved=True)
        self.client.login(username='admin3', password='password123')

        response = self.client.get(reverse('accounts:admin_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Dashboard')
        self.assertContains(response, 'No financial records available.')

    def test_admin_dashboard_financial_metrics_use_chronologically_latest_period(self):
        admin_user = User.objects.create_user(username='finance_admin', password='password123')
        AdminProfile.objects.create(user=admin_user, approved=True)
        self.client.login(username='finance_admin', password='password123')

        first_student_user = User.objects.create_user(username='finance_student1')
        first_student = StudentProfile.objects.create(
            user=first_student_user,
            student_id='F001',
            current_class='Form 1',
        )
        second_student_user = User.objects.create_user(username='finance_student2')
        second_student = StudentProfile.objects.create(
            user=second_student_user,
            student_id='F002',
            current_class='Form 2',
        )
        yesterday = date(2026, 11, 1)
        latest_term_record = FinancialRecord.objects.create(
            student=first_student,
            term='term3',
            year=2026,
            due_date=yesterday,
            school_tuition=Decimal('1000.00'),
            tuition_paid=Decimal('300.00'),
        )
        historical_record = FinancialRecord.objects.create(
            student=first_student,
            term='term1',
            year=2025,
            school_tuition=Decimal('900.00'),
        )
        FinancialRecord.objects.create(
            student=second_student,
            term='term1',
            year=2026,
        )
        FinancialRecord.objects.create(
            student=second_student,
            term='term3',
            year=2026,
            due_date=yesterday,
            school_tuition=Decimal('50.00'),
            tuition_paid=Decimal('10.00'),
        )
        later_created_historical_record = FinancialRecord.objects.create(
            student=second_student,
            term='term2',
            year=2026,
            school_tuition=Decimal('500.00'),
        )
        FinancialRecord.objects.create(
            student=second_student,
            term='term3',
            year=2027,
            school_tuition=Decimal('2000.00'),
        )

        Payment.objects.create(
            student=first_student,
            financial_record=historical_record,
            amount=Decimal('900.00'),
        )
        Payment.objects.create(
            student=first_student,
            financial_record=latest_term_record,
            amount=Decimal('150.00'),
        )
        Payment.objects.create(
            student=first_student,
            financial_record=latest_term_record,
            amount=Decimal('100.00'),
        )
        Payment.objects.create(
            student=first_student,
            financial_record=latest_term_record,
            amount=Decimal('600.00'),
            status='pending',
            is_approved=False,
        )
        Payment.objects.create(
            student=first_student,
            financial_record=latest_term_record,
            amount=Decimal('400.00'),
            is_reversed=True,
        )

        with patch(
            'apps.accounts.views.timezone.localdate',
            return_value=date(2026, 11, 2),
        ):
            response = self.client.get(reverse('accounts:admin_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(later_created_historical_record.term, 'term2')
        self.assertEqual(response.context['current_term'].term, 'term3')
        self.assertEqual(response.context['current_term'].year, 2026)
        self.assertEqual(response.context['total_fees_collected'], Decimal('310.00'))
        self.assertEqual(response.context['total_outstanding'], Decimal('740.00'))
        self.assertEqual(response.context['overdue_accounts'], 2)
        self.assertContains(response, 'Term 3 2026')
        self.assertContains(
            response,
            '<p class="dashboard-stat-value dashboard-stat-value--green">310.00</p>',
            html=True,
        )
        self.assertContains(
            response,
            '<strong class="dashboard-finance-value dashboard-finance-value--green">310.00</strong>',
            html=True,
        )
        self.assertContains(
            response,
            '<p class="dashboard-stat-value dashboard-stat-value--red">740.00</p>',
            html=True,
        )
        self.assertContains(
            response,
            '<strong class="dashboard-finance-value dashboard-finance-value--red">740.00</strong>',
            html=True,
        )
        self.assertContains(
            response,
            '<p class="dashboard-stat-value dashboard-stat-value--orange">2</p>',
            html=True,
        )
        self.assertContains(
            response,
            '<strong class="dashboard-finance-value dashboard-finance-value--orange">2</strong>',
            html=True,
        )

    def test_admin_dashboard_ignores_future_year_financial_records(self):
        admin_user = User.objects.create_user(username='period_admin', password='password123')
        AdminProfile.objects.create(user=admin_user, approved=True)
        self.client.login(username='period_admin', password='password123')

        student_user = User.objects.create_user(username='period_student')
        student = StudentProfile.objects.create(
            user=student_user,
            student_id='PERIOD-001',
            current_class='Form 1',
        )
        current_year_record = FinancialRecord.objects.create(
            student=student,
            term='term3',
            year=2026,
        )
        FinancialRecord.objects.create(
            student=student,
            term='term3',
            year=2027,
        )

        with patch(
            'apps.accounts.views.timezone.localdate',
            return_value=date(2026, 11, 2),
        ):
            response = self.client.get(reverse('accounts:admin_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['current_term'], current_year_record)
        self.assertContains(response, 'Term 3 2026')

    def test_admin_dashboard_shows_unavailable_when_current_year_has_no_records(self):
        admin_user = User.objects.create_user(username='future_period_admin', password='password123')
        AdminProfile.objects.create(user=admin_user, approved=True)
        self.client.login(username='future_period_admin', password='password123')

        student_user = User.objects.create_user(username='future_period_student')
        student = StudentProfile.objects.create(
            user=student_user,
            student_id='FUTURE-001',
            current_class='Form 1',
        )
        FinancialRecord.objects.create(student=student, term='term3', year=2027)

        with patch(
            'apps.accounts.views.timezone.localdate',
            return_value=date(2026, 11, 2),
        ):
            response = self.client.get(reverse('accounts:admin_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['current_term'])
        self.assertContains(response, 'Unavailable')
        self.assertContains(response, 'No financial records available.')

    def test_admin_dashboard_does_not_guess_for_unknown_term_values(self):
        admin_user = User.objects.create_user(username='ambiguous_admin', password='password123')
        AdminProfile.objects.create(user=admin_user, approved=True)
        self.client.login(username='ambiguous_admin', password='password123')

        student_user = User.objects.create_user(username='ambiguous_student')
        student = StudentProfile.objects.create(
            user=student_user,
            student_id='AMBIGUOUS-001',
            current_class='Form 1',
        )
        record = FinancialRecord.objects.create(student=student, term='term1', year=2026)
        FinancialRecord.objects.filter(pk=record.pk).update(term='semester-a')

        response = self.client.get(reverse('accounts:admin_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['current_term'])
        self.assertTrue(response.context['has_ambiguous_financial_period'])
        self.assertContains(response, 'Term data needs review.')

        FinancialRecord.objects.filter(pk=record.pk).update(term='term1', year=0)
        response = self.client.get(reverse('accounts:admin_dashboard'))

        self.assertIsNone(response.context['current_term'])
        self.assertTrue(response.context['has_ambiguous_financial_period'])

    def test_admin_dashboard_shows_latest_four_effective_payment_records(self):
        admin_user = User.objects.create_user(username='payment_admin', password='password123')
        AdminProfile.objects.create(user=admin_user, approved=True)
        self.client.login(username='payment_admin', password='password123')

        student_user = User.objects.create_user(
            username='payment_student',
            first_name='Taylor',
            last_name='Moyo',
        )
        student = StudentProfile.objects.create(
            user=student_user,
            student_id='P001',
            current_class='Form 1',
        )
        record = FinancialRecord.objects.create(
            student=student,
            term='term1',
            year=2026,
            school_tuition=Decimal('1000.00'),
        )
        payment_dates = [
            timezone.now() - timedelta(days=offset)
            for offset in range(5)
        ]
        payments = [
            Payment.objects.create(
                student=student,
                financial_record=record,
                amount=Decimal('100.00') + offset,
                payment_date=payment_date,
            )
            for offset, payment_date in enumerate(payment_dates)
        ]
        Payment.objects.create(
            student=student,
            financial_record=record,
            amount=Decimal('999.00'),
            payment_date=timezone.now() + timedelta(days=1),
            status='pending',
            is_approved=False,
        )
        Payment.objects.create(
            student=student,
            financial_record=record,
            amount=Decimal('888.00'),
            payment_date=timezone.now() + timedelta(days=1),
            is_reversed=True,
        )
        Payment.objects.create(
            student=student,
            amount=Decimal('777.00'),
            payment_date=timezone.now() + timedelta(days=2),
        )

        response = self.client.get(reverse('accounts:admin_dashboard'))

        latest_payment_ids = [
            payment.pk for payment in response.context['latest_fee_income']
        ]
        self.assertEqual(latest_payment_ids, [payment.pk for payment in payments[:4]])
        self.assertContains(response, 'Taylor&nbsp;Moyo')

    def test_admin_pending_approval_shows_pending_page(self):
        user = User.objects.create_user(username='admin2', password='password123')
        AdminProfile.objects.create(user=user, approved=False)
        self.client.login(username='admin2', password='password123')

        response = self.client.get(reverse('accounts:accounts_home'))
        self.assertContains(response, 'Awaiting admin approval')

    def test_home_requires_email_verification_and_admin_approval(self):
        user = User.objects.create_user(username='student4', password='password123', email='student4@example.com')
        profile = StudentProfile.objects.create(user=user, student_id='S004', current_class='Form 3')
        self.client.login(username='student4', password='password123')
        response = self.client.get(reverse('accounts:accounts_home'))
        # email verification removed; account awaits admin approval
        self.assertContains(response, 'Awaiting admin approval')
