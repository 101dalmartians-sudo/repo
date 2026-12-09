import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404


def serve_media(request, path):
    if not path:
        raise Http404('File not found.')

    normalized_path = Path(path)
    if normalized_path.is_absolute() or normalized_path.root or normalized_path.drive or '..' in normalized_path.parts:
        raise Http404('File not found.')
    private_roots = {
        'assignments',
        'leadership_private',
        'finance',
        'receipts',
        'invoices',
        'private',
    }
    if not normalized_path.parts or normalized_path.parts[0].casefold() in private_roots:
        raise Http404('File not found.')

    try:
        media_root = Path(settings.MEDIA_ROOT).resolve(strict=True)
        candidate = media_root
        for part in normalized_path.parts:
            candidate = candidate / part
            is_junction = getattr(candidate, 'is_junction', None)
            if candidate.is_symlink() or (is_junction and is_junction()):
                raise Http404('File not found.')
        file_path = candidate.resolve(strict=True)
        relative_path = file_path.relative_to(media_root)
        if not relative_path.parts or relative_path.parts[0].casefold() in private_roots:
            raise Http404('File not found.')
        if not file_path.is_file():
            raise Http404('File not found.')
        file_handle = file_path.open('rb')
    except (OSError, RuntimeError, ValueError):
        raise Http404('File not found.') from None

    content_type, encoding = mimetypes.guess_type(str(file_path))
    response = FileResponse(file_handle, content_type=content_type or 'application/octet-stream')
    if encoding:
        response['Content-Encoding'] = encoding
    response['Cache-Control'] = 'public, max-age=3600'
    return response