import os
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import AdminProfile
from apps.accounts.models import DirectorProfile

from .models import LeadershipResource


class LeadershipResourceTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        from django.test import override_settings

        media_settings = override_settings(MEDIA_ROOT=self.media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.admin = User.objects.create_user(
            username='leadership-admin',
            password='password123',
            is_staff=True,
            is_superuser=True,
        )
        AdminProfile.objects.create(user=self.admin, approved=True)
        self.unapproved_admin = User.objects.create_user(
            username='unapproved-admin',
            password='password123',
        )
        AdminProfile.objects.create(user=self.unapproved_admin, approved=False)
        self.other_user = User.objects.create_user(
            username='student-user',
            password='password123',
        )

    def test_director_has_read_only_leadership_access(self):
        director = User.objects.create_user(
            username='director-user',
            password='password123',
        )
        DirectorProfile.objects.create(user=director, approved=True)
        self.client.login(username='director-user', password='password123')

        response = self.client.get(reverse('leadership:resources'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Add resource')
        self.assertNotContains(response, 'Publish message')

    def test_director_cannot_see_or_open_finance_resources(self):
        director = User.objects.create_user(username='director-finance', password='password123')
        DirectorProfile.objects.create(user=director, approved=True)
        finance = LeadershipResource.objects.create(
            title='Financial document', category='FINANCE',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('finance.pdf', b'%PDF-1.7\nfinance'),
        )
        LeadershipResource.objects.create(
            title='Financial message', category='finance',
            resource_type=LeadershipResource.TYPE_MESSAGE, content='Financial details',
        )
        governance = LeadershipResource.objects.create(
            title='Governance document', category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('policy.pdf', b'%PDF-1.7\npolicy'),
        )
        self.client.login(username='director-finance', password='password123')
        response = self.client.get(reverse('leadership:resources'))
        self.assertNotContains(response, 'Financial document')
        self.assertNotContains(response, 'Financial message')
        self.assertContains(response, 'Governance document')
        self.assertEqual(self.client.get(reverse('leadership:open_document', args=[finance.pk])).status_code, 404)
        response = self.client.get(reverse('leadership:open_document', args=[governance.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

        self.client.login(username='leadership-admin', password='password123')
        self.assertContains(self.client.get(reverse('leadership:resources')), 'Financial document')
        response = self.client.get(reverse('leadership:open_document', args=[finance.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_only_approved_admins_can_open_the_resources_page(self):
        self.client.login(username='student-user', password='password123')
        self.assertEqual(self.client.get(reverse('leadership:resources')).status_code, 403)

        self.client.login(username='unapproved-admin', password='password123')
        self.assertEqual(self.client.get(reverse('leadership:resources')).status_code, 403)

        self.client.login(username='leadership-admin', password='password123')
        response = self.client.get(reverse('leadership:resources'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'READ ONLY – STRICTLY FOR MANAGEMENT')
        self.assertContains(response, 'Published resources')
        self.assertContains(response, 'Add a document')
        self.assertContains(response, 'Write a message')
        self.assertNotContains(response, 'Delete')
        self.assertNotContains(response, 'Archive')
        self.assertNotContains(response, 'Download')

    def test_page_forms_publish_messages_and_validate_documents(self):
        self.client.login(username='leadership-admin', password='password123')
        response = self.client.post(reverse('leadership:create_message'), {
            'title': 'Leadership update',
            'category': 'operations',
            'content': 'The meeting begins at 9:00.',
        })
        self.assertRedirects(response, reverse('leadership:resources'))
        self.assertTrue(LeadershipResource.objects.filter(title='Leadership update').exists())

        invalid_response = self.client.post(
            reverse('leadership:create_document'),
            {
                'title': 'Invalid document',
                'category': 'governance',
                'document': SimpleUploadedFile('not-a-pdf.pdf', b'not a PDF'),
            },
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertContains(invalid_response, 'not a valid PDF', status_code=400)
        self.assertFalse(LeadershipResource.objects.filter(title='Invalid document').exists())

        response = self.client.post(
            reverse('leadership:create_document'),
            {
                'title': 'Board policy',
                'category': 'governance',
                'document': SimpleUploadedFile('board-policy.pdf', b'%PDF-1.7\nexample'),
            },
        )
        self.assertRedirects(response, reverse('leadership:resources'))
        self.assertTrue(LeadershipResource.objects.filter(title='Board policy').exists())

    def test_resources_are_read_only_in_portal_and_manageable_in_django_admin(self):
        resource = LeadershipResource.objects.create(
            title='Leadership briefing',
            category='operations',
            resource_type=LeadershipResource.TYPE_MESSAGE,
            content='Please review the new procedures.',
            created_by=self.admin,
        )
        self.client.login(username='leadership-admin', password='password123')
        response = self.client.get(reverse('leadership:resources'))
        self.assertContains(response, 'Leadership briefing')
        self.assertContains(response, 'Please review the new procedures.')
        self.assertContains(response, 'Operations')

        changelist = self.client.get('/admin/leadership/leadershipresource/')
        self.assertEqual(changelist.status_code, 200)
        change_page = self.client.get(f'/admin/leadership/leadershipresource/{resource.pk}/change/')
        self.assertEqual(change_page.status_code, 200)
        delete_page = self.client.get(f'/admin/leadership/leadershipresource/{resource.pk}/delete/')
        self.assertEqual(delete_page.status_code, 200)
        change_response = self.client.post(
            f'/admin/leadership/leadershipresource/{resource.pk}/change/',
            {
                'title': 'Updated briefing',
                'category': 'governance',
                'resource_type': LeadershipResource.TYPE_MESSAGE,
                'content': 'Updated management guidance.',
                'is_archived': '',
            },
        )
        self.assertEqual(change_response.status_code, 302)
        resource.refresh_from_db()
        self.assertEqual(resource.title, 'Updated briefing')

        delete_response = self.client.post(
            f'/admin/leadership/leadershipresource/{resource.pk}/delete/',
            {'post': 'yes'},
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(LeadershipResource.objects.filter(pk=resource.pk).exists())

    def test_django_admin_can_publish_messages_and_reject_invalid_documents(self):
        self.client.login(username='leadership-admin', password='password123')
        add_url = '/admin/leadership/leadershipresource/add/'
        response = self.client.post(add_url, {
            'title': 'Published message',
            'category': 'governance',
            'resource_type': LeadershipResource.TYPE_MESSAGE,
            'content': 'This is a management update.',
            'is_archived': '',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(LeadershipResource.objects.filter(title='Published message').exists())

        response = self.client.post(add_url, {
            'title': 'Invalid document',
            'category': 'governance',
            'resource_type': LeadershipResource.TYPE_DOCUMENT,
            'content': '',
            'is_archived': '',
            'document': SimpleUploadedFile('not-a-pdf.pdf', b'not a PDF'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'not a valid PDF')
        self.assertFalse(LeadershipResource.objects.filter(title='Invalid document').exists())

    def test_documents_open_only_for_approved_admins_and_private_media_route_blocks_them(self):
        resource = LeadershipResource.objects.create(
            title='Board policy',
            category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('board-policy.pdf', b'%PDF-1.7\nexample'),
            created_by=self.admin,
        )
        open_url = reverse('leadership:open_document', args=[resource.pk])

        self.client.login(username='student-user', password='password123')
        self.assertEqual(self.client.get(open_url).status_code, 403)

        self.client.login(username='leadership-admin', password='password123')
        response = self.client.get(open_url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Disposition'].startswith('inline;'))
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        response.close()

        media_response = self.client.get(reverse('serve_media', args=[resource.document.name]))
        self.assertEqual(media_response.status_code, 404)
        case_variant_response = self.client.get(
            reverse('serve_media', args=[resource.document.name.upper()])
        )
        self.assertEqual(case_variant_response.status_code, 404)

    def test_admin_model_validation_requires_message_text_and_limits_document_size(self):
        from django.core.exceptions import ValidationError

        message = LeadershipResource(
            title='Blank message',
            category='operations',
            resource_type=LeadershipResource.TYPE_MESSAGE,
            content='   ',
        )
        with self.assertRaises(ValidationError):
            message.full_clean()

        oversized_file = SimpleUploadedFile('large.pdf', b'%PDF-' + b'x' * (10 * 1024 * 1024))
        document = LeadershipResource(
            title='Oversized',
            category='operations',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=oversized_file,
        )
        with self.assertRaises(ValidationError):
            document.full_clean()

    def test_replacing_document_removes_old_file_after_commit(self):
        resource = LeadershipResource.objects.create(
            title='Replaceable policy',
            category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('old-policy.pdf', b'%PDF-1.7\nold'),
        )
        old_name = resource.document.name
        old_path = resource.document.path

        with self.captureOnCommitCallbacks(execute=True):
            resource.document = SimpleUploadedFile('new-policy.pdf', b'%PDF-1.7\nnew')
            resource.save()

        self.assertFalse(os.path.exists(old_path))
        self.assertTrue(resource.document.storage.exists(resource.document.name))
        self.assertNotEqual(old_name, resource.document.name)

    def test_deleting_resource_removes_its_unreferenced_file_after_commit(self):
        resource = LeadershipResource.objects.create(
            title='Disposable policy',
            category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('disposable.pdf', b'%PDF-1.7\npolicy'),
        )
        document_name = resource.document.name
        storage = resource.document.storage
        self.assertTrue(storage.exists(document_name))

        with self.captureOnCommitCallbacks(execute=True):
            resource.delete()

        self.assertFalse(storage.exists(document_name))

    def test_cleanup_keeps_documents_still_referenced_by_another_resource(self):
        resource = LeadershipResource.objects.create(
            title='Shared policy',
            category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=SimpleUploadedFile('shared.pdf', b'%PDF-1.7\nshared'),
        )
        document_name = resource.document.name
        storage = resource.document.storage
        another_resource = LeadershipResource.objects.create(
            title='Second reference',
            category='governance',
            resource_type=LeadershipResource.TYPE_DOCUMENT,
            document=document_name,
        )

        with self.captureOnCommitCallbacks(execute=True):
            resource.delete()
        self.assertTrue(storage.exists(document_name))

        with self.captureOnCommitCallbacks(execute=True):
            another_resource.document = SimpleUploadedFile('replacement.pdf', b'%PDF-1.7\nreplacement')
            another_resource.save()
        self.assertFalse(storage.exists(document_name))
