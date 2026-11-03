from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AdminProfile
from apps.students.models import FinancialRecord, Payment, StudentProfile
from apps.teachers.models import TeacherProfile


class AccountsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='student1', password='password123')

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
