from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models

from .validators import validate_leadership_document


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

    class Meta:
        ordering = ['is_archived', '-created_at']

    def __str__(self):
        return self.title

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
