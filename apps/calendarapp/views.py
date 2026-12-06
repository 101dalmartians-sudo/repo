from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import render

from .models import CalendarEvent


@login_required
def index(request):
    if hasattr(request.user, 'director_profile') and not request.user.director_profile.approved:
        return HttpResponseForbidden('This section is restricted to approved directors.')

    events = CalendarEvent.objects.order_by('start_date', 'title')
    if hasattr(request.user, 'director_profile'):
        events = events.filter(is_global=True)
    elif hasattr(request.user, 'student_profile'):
        events = events.filter(
            Q(is_global=True) | Q(target_class=request.user.student_profile.current_class)
        )
    elif hasattr(request.user, 'teacher_profile'):
        events = events.filter(is_global=True)
    elif hasattr(request.user, 'admin_profile'):
        pass
    else:
        events = CalendarEvent.objects.none()

    if request.method == 'POST':
        return render(request, 'calendar/index.html', {'events': events, 'readonly': True}, status=403)

    return render(request, 'calendar/index.html', {'events': events, 'readonly': True})
