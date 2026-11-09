from django.contrib import admin
from django import forms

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
    list_display = ['title', 'resource_type', 'category', 'created_at', 'is_archived']
    list_filter = ['resource_type', 'category', 'is_archived', 'created_at']
    search_fields = ['title', 'content']
    readonly_fields = ['created_by', 'created_at', 'updated_at']
    fieldsets = [
        (None, {'fields': ['title', 'category', 'resource_type', 'content', 'document', 'is_archived']}),
        ('Publication details', {'fields': ['created_by', 'created_at', 'updated_at']}),
    ]

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
