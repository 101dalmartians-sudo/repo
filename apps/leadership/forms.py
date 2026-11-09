from django import forms
from django.core.exceptions import ValidationError

from .models import LeadershipResource


MAX_MESSAGE_LENGTH = 10000


class DocumentResourceForm(forms.ModelForm):
    class Meta:
        model = LeadershipResource
        fields = ['title', 'category', 'document']
        widgets = {
            'title': forms.TextInput(attrs={'maxlength': 200}),
            'document': forms.ClearableFileInput(attrs={
                'accept': '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            }),
        }
        help_texts = {
            'document': 'PDF or DOCX; maximum file size 10 MB.',
        }

    def clean_document(self):
        uploaded_file = self.cleaned_data.get('document')
        if not uploaded_file:
            raise ValidationError('Choose a PDF or DOCX document to upload.')
        return uploaded_file

    def save(self, commit=True):
        resource = super().save(commit=False)
        resource.resource_type = LeadershipResource.TYPE_DOCUMENT
        resource.content = ''
        if commit:
            resource.save()
            self.save_m2m()
        return resource


class MessageResourceForm(forms.ModelForm):
    content = forms.CharField(
        max_length=MAX_MESSAGE_LENGTH,
        widget=forms.Textarea(attrs={'rows': 6, 'maxlength': MAX_MESSAGE_LENGTH}),
        label='Message',
    )

    class Meta:
        model = LeadershipResource
        fields = ['title', 'category', 'content']
        widgets = {
            'title': forms.TextInput(attrs={'maxlength': 200}),
        }

    def clean_content(self):
        content = self.cleaned_data['content']
        if not content.strip():
            raise ValidationError('Write a message before publishing.')
        return content

    def save(self, commit=True):
        resource = super().save(commit=False)
        resource.resource_type = LeadershipResource.TYPE_MESSAGE
        resource.document = ''
        if commit:
            resource.save()
            self.save_m2m()
        return resource
