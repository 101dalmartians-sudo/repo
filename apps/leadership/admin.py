from django.contrib import admin
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import AdminProfile

from .models import LeadershipResource


class LeadershipResourceAdminForm(forms.ModelForm):
    class Meta:
        model = LeadershipResource
        fields = '__all__'
        widgets = {
            'content': forms.Textarea(attrs={'rows': 8, 'maxlength': 10000}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['document'].help_text = 'Upload a valid PDF or DOCX document (maximum 10 MB).'


@admin.register(LeadershipResource)
class LeadershipResourceAdmin(admin.ModelAdmin):
    form = LeadershipResourceAdminForm
    list_display = ['title', 'resource_type', 'category', 'director_classification', 'created_at', 'is_archived']
    list_filter = ['resource_type', 'category', 'director_classification', 'is_archived', 'created_at']
    search_fields = ['title', 'content']
    readonly_fields = ['created_by', 'created_at', 'updated_at', 'director_reviewed_by', 'director_reviewed_at']
    actions = ['approve_director_release', 'revoke_director_release']
    fieldsets = [
        (None, {'fields': ['title', 'category', 'resource_type', 'content', 'document', 'is_archived', 'director_classification']}),
        ('Publication details', {'fields': ['created_by', 'created_at', 'updated_at', 'director_reviewed_by', 'director_reviewed_at']}),
    ]

    @admin.action(description='Record review for potential Director release')
    def approve_director_release(self, request, queryset):
        approved = 0
        for resource in queryset:
            try:
                with transaction.atomic():
                    resource.approve_director_release(request.user)
                    self.log_change(request, resource, 'Recorded Director release review.')
            except ValidationError as exc:
                self.message_user(request, f'{resource}: {exc.messages[0]}', level=messages.ERROR)
            else:
                approved += 1
        if approved:
            self.message_user(request, f'{approved} resource(s) reviewed and released to approved Directors.')

    @admin.action(description='Revoke Director release review')
    def revoke_director_release(self, request, queryset):
        if not AdminProfile.objects.filter(
            user=request.user, approved=True, user__is_active=True, user__director_profile__isnull=True,
        ).exists():
            self.message_user(request, 'Only approved administrators can revoke a review.', level=messages.ERROR)
            return
        count = 0
        for resource in queryset:
            with transaction.atomic():
                resource.director_reviewed_by = None
                resource.director_reviewed_at = None
                resource.director_review_digest = ''
                resource.save(update_fields=['director_reviewed_by', 'director_reviewed_at', 'director_review_digest'])
                self.log_change(request, resource, 'Revoked Director release review.')
                count += 1
        self.message_user(request, f'Review revoked for {count} resource(s).')

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
