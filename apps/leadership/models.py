import hashlib
import json
import logging
import secrets
from contextlib import nullcontext

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models
from django.utils import timezone

from .validators import validate_leadership_document

logger = logging.getLogger(__name__)


class LeadershipResource(models.Model):
    TYPE_DOCUMENT = 'document'
    TYPE_MESSAGE = 'message'
    TYPE_CHOICES = [
        (TYPE_DOCUMENT, 'Document'),
        (TYPE_MESSAGE, 'Message'),
    ]

    CATEGORY_CHOICES = [
        ('governance', 'Governance'),
        ('operations', 'Operations'),
        ('curriculum', 'Curriculum'),
        ('staffing', 'Staffing'),
        ('finance', 'Finance'),
        ('other', 'Other'),
    ]

    DIRECTOR_RESTRICTED = 'restricted'
    DIRECTOR_FINANCE = 'finance'
    DIRECTOR_NON_FINANCIAL = 'non_financial'
    DIRECTOR_CLASSIFICATION_CHOICES = [
        (DIRECTOR_RESTRICTED, 'Restricted or unreviewed'),
        (DIRECTOR_FINANCE, 'Finance'),
        (DIRECTOR_NON_FINANCIAL, 'Non-financial'),
    ]

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    resource_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    content = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    document = models.FileField(
        upload_to='leadership_private/',
        blank=True,
        validators=[validate_leadership_document],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='leadership_resources',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_archived = models.BooleanField(default=False)
    director_classification = models.CharField(
        max_length=20, choices=DIRECTOR_CLASSIFICATION_CHOICES, default=DIRECTOR_RESTRICTED,
    )
    director_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='director_resource_reviews', editable=False,
    )
    director_reviewed_at = models.DateTimeField(null=True, blank=True, editable=False)
    director_review_digest = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        ordering = ['is_archived', '-created_at']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        review_fields = {'director_reviewed_by', 'director_reviewed_at', 'director_review_digest'}
        protected_fields = {
            'title', 'category', 'resource_type', 'content', 'document', 'is_archived',
            'director_classification',
        }
        update_fields = kwargs.get('update_fields')
        relevant_fields = protected_fields if update_fields is None else protected_fields.intersection(update_fields)
        if self.pk and relevant_fields:
            previous = type(self).objects.using(self._state.db).filter(pk=self.pk).values(
                *relevant_fields, 'director_review_digest',
            ).first()
            changed = previous and previous['director_review_digest'] and any(
                previous[field] != (self.document.name if field == 'document' else getattr(self, field))
                for field in relevant_fields
            )
            if (previous and previous['director_review_digest'] and 'document' in relevant_fields
                    and self.document and not self.document._committed):
                changed = True
            if changed:
                self.director_reviewed_by = None
                self.director_reviewed_at = None
                self.director_review_digest = ''
                if update_fields is not None:
                    kwargs['update_fields'] = set(update_fields) | review_fields
        super().save(*args, **kwargs)

    def _director_content_digest(self, document=None):
        metadata = {
            'title': self.title,
            'category': self.category,
            'resource_type': self.resource_type,
            'content': self.content,
            'document': self.document.name if self.document else '',
            'is_archived': self.is_archived,
            'director_classification': self.director_classification,
        }
        digest = hashlib.sha256(json.dumps(metadata, sort_keys=True, ensure_ascii=True).encode('utf-8'))
        if self.resource_type == self.TYPE_DOCUMENT:
            if not self.document:
                raise ValidationError('The document is unavailable for review.')
            source = nullcontext(document) if document is not None else self.document.open('rb')
            with source as content:
                content.seek(0)
                for chunk in iter(lambda: content.read(65536), b''):
                    digest.update(chunk)
        elif self.resource_type != self.TYPE_MESSAGE or not self.content.strip():
            raise ValidationError('The resource content is unavailable for review.')
        return digest.hexdigest()

    def approve_director_release(self, reviewer):
        from apps.accounts.models import AdminProfile

        if not self.pk or not reviewer.is_authenticated or not AdminProfile.objects.filter(
            user=reviewer, approved=True, user__is_active=True, user__director_profile__isnull=True,
        ).exists():
            raise ValidationError('An approved administrator must review a saved resource.')
        if (self.is_archived or self.category.casefold() == 'finance'
                or self.director_classification != self.DIRECTOR_NON_FINANCIAL):
            raise ValidationError('Only active non-financial resources can be approved for Directors.')
        try:
            digest = self._director_content_digest()
        except OSError:
            raise ValidationError('The resource file could not be read for review.') from None
        self.director_reviewed_by = reviewer
        self.director_reviewed_at = timezone.now()
        self.director_review_digest = digest
        self.save(update_fields=['director_reviewed_by', 'director_reviewed_at', 'director_review_digest'])

    def eligible_for_director(self, user, document=None):
        from apps.accounts.models import DirectorProfile

        if not user.is_authenticated or not self.pk:
            return False
        resource = type(self).objects.using(self._state.db).filter(pk=self.pk).first()
        if (resource is None or not resource.director_reviewed_by_id or not resource.director_reviewed_at
                or not resource.director_review_digest or resource.is_archived
                or resource.category.casefold() == 'finance'
                or resource.director_classification != resource.DIRECTOR_NON_FINANCIAL):
            return False
        if not DirectorProfile.objects.filter(user=user, approved=True, user__is_active=True).exists():
            return False
        try:
            return secrets.compare_digest(
                resource.director_review_digest, resource._director_content_digest(document),
            )
        except (OSError, ValidationError):
            logger.warning('Director resource review verification failed for resource %s.', self.pk)
            return False

    def clean(self):
        super().clean()
        if self.resource_type == self.TYPE_DOCUMENT:
            if not self.document:
                raise ValidationError({'document': 'A document is required for document resources.'})
            if self.content:
                raise ValidationError({'content': 'Documents cannot also contain a message.'})
        elif self.resource_type == self.TYPE_MESSAGE:
            if not self.content or not self.content.strip():
                raise ValidationError({'content': 'Write a message before publishing.'})
            if self.document:
                raise ValidationError({'document': 'Messages cannot include an uploaded document.'})
