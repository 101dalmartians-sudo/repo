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


@login_required
@require_GET
def resources(request):
    if not _is_approved_admin(request.user):
        return HttpResponseForbidden('This section is restricted to approved administrators.')

    return render(request, 'leadership/resources.html', _page_context(
        can_manage=True,
    ))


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
    if not _is_approved_admin(request.user):
        return HttpResponseForbidden('This section is restricted to approved administrators.')

    resource = get_object_or_404(
        LeadershipResource.objects.filter(is_archived=False),
        pk=pk,
        resource_type=LeadershipResource.TYPE_DOCUMENT,
    )
    try:
        document = resource.document.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404('Document not found.')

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
