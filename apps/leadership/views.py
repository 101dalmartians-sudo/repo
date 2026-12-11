from shutil import copyfileobj
from tempfile import SpooledTemporaryFile

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from .forms import DocumentResourceForm, MessageResourceForm
from .models import LeadershipResource


def _is_approved_admin(user):
    if not user.is_authenticated or not user.is_active:
        return False
    if hasattr(user, 'director_profile'):
        return False
    try:
        return user.admin_profile.approved
    except AttributeError:
        return False


def _is_approved_director(user):
    return (
        user.is_authenticated and user.is_active
        and hasattr(user, 'director_profile') and user.director_profile.approved
    )


@login_required
@require_GET
def resources(request):
    if _is_approved_admin(request.user):
        context = _page_context(can_manage=True)
    elif _is_approved_director(request.user):
        candidates = LeadershipResource.objects.filter(
            is_archived=False,
            director_classification=LeadershipResource.DIRECTOR_NON_FINANCIAL,
            director_reviewed_by__isnull=False,
            director_reviewed_at__isnull=False,
        ).exclude(category__iexact='finance')
        context = {
            'resources': [item for item in candidates if item.eligible_for_director(request.user)],
            'can_manage_leadership': False,
        }
    else:
        return HttpResponseForbidden('This section is restricted to approved leadership.')

    response = render(request, 'leadership/resources.html', context)
    response['Cache-Control'] = 'private, no-store'
    return response


def _page_context(document_form=None, message_form=None, can_manage=None):
    return {
        'resources': LeadershipResource.objects.filter(is_archived=False),
        'document_form': document_form or DocumentResourceForm(),
        'message_form': message_form or MessageResourceForm(),
        'can_manage_leadership': bool(can_manage),
    }


@login_required
@require_POST
def create_document(request):
    if not _is_approved_admin(request.user):
        return HttpResponseForbidden('Only approved administrators can publish resources.')

    form = DocumentResourceForm(request.POST, request.FILES)
    if form.is_valid():
        resource = form.save(commit=False)
        resource.created_by = request.user
        resource.save()
        messages.success(request, 'Leadership document published.')
        return redirect('leadership:resources')

    return render(request, 'leadership/resources.html', _page_context(
        document_form=form,
        can_manage=True,
    ), status=400)


@login_required
@require_POST
def create_message(request):
    if not _is_approved_admin(request.user):
        return HttpResponseForbidden('Only approved administrators can publish resources.')

    form = MessageResourceForm(request.POST)
    if form.is_valid():
        resource = form.save(commit=False)
        resource.created_by = request.user
        resource.save()
        messages.success(request, 'Leadership message published.')
        return redirect('leadership:resources')

    return render(request, 'leadership/resources.html', _page_context(
        message_form=form,
        can_manage=True,
    ), status=400)


@login_required
@require_GET
def open_document(request, pk):
    is_admin = _is_approved_admin(request.user)
    is_director = _is_approved_director(request.user)
    if not (is_admin or is_director):
        return HttpResponseForbidden('This section is restricted to approved leadership.')

    resource = get_object_or_404(
        LeadershipResource.objects.filter(is_archived=False),
        pk=pk,
        resource_type=LeadershipResource.TYPE_DOCUMENT,
    )
    if is_director:
        if not resource.eligible_for_director(request.user):
            raise Http404('Document not found.')
        document = SpooledTemporaryFile(max_size=1024 * 1024, mode='w+b')
        try:
            with resource.document.open('rb') as source:
                copyfileobj(source, document)
            if not resource.eligible_for_director(request.user, document):
                document.close()
                raise Http404('Document not found.')
            document.seek(0)
        except OSError:
            document.close()
            raise Http404('Document not found.') from None
    else:
        try:
            document = resource.document.open('rb')
        except OSError:
            raise Http404('Document not found.') from None

    content_types = {
        '.pdf': 'application/pdf',
        '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    }
    extension = resource.document.name.lower().rsplit('.', 1)[-1]
    response = FileResponse(
        document,
        content_type=content_types.get(f'.{extension}', 'application/octet-stream'),
        filename=resource.document.name.rsplit('/', 1)[-1].rsplit('\\', 1)[-1],
    )
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
