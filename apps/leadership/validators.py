from pathlib import Path
import zipfile

from django.core.exceptions import ValidationError


MAX_DOCUMENT_SIZE = 10 * 1024 * 1024


def validate_leadership_document(uploaded_file):
    if uploaded_file.size > MAX_DOCUMENT_SIZE:
        raise ValidationError('Documents must be 10 MB or smaller.')

    extension = Path(uploaded_file.name).suffix.lower()
    if extension not in {'.pdf', '.docx'}:
        raise ValidationError('Upload a PDF or DOCX document.')

    try:
        uploaded_file.seek(0)
        if extension == '.pdf':
            if b'%PDF-' not in uploaded_file.read(1024):
                raise ValidationError('The uploaded file is not a valid PDF document.')
        else:
            uploaded_file.seek(0)
            if not zipfile.is_zipfile(uploaded_file):
                raise ValidationError('The uploaded file is not a valid DOCX document.')
            uploaded_file.seek(0)
            with zipfile.ZipFile(uploaded_file) as archive:
                if 'word/document.xml' not in archive.namelist():
                    raise ValidationError('The uploaded file is not a valid DOCX document.')
    except (OSError, zipfile.BadZipFile):
        raise ValidationError('The uploaded document could not be validated.')
    finally:
        uploaded_file.seek(0)
