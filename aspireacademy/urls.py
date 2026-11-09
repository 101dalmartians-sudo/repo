from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from .media_views import serve_media

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include(('apps.accounts.urls', 'accounts'), namespace='accounts')),
    path('students/', include('apps.students.urls')),
    path('teachers/', include('apps.teachers.urls')),
    path('assignments/', include('apps.assignments.urls')),
    path('grades/', include('apps.grades.urls')),
    path('notifications/', include('apps.notifications.urls')),
    path('calendar/', include('apps.calendarapp.urls')),
    path('news/', include('apps.news.urls')),
    path('leadership-resources/', include(('apps.leadership.urls', 'leadership'), namespace='leadership')),
    path('finance/', include(('apps.finance.urls', 'finance'), namespace='finance')),
    path('reports/', include(('apps.reports.urls', 'reports'), namespace='reports')),
    path('media/<path:path>', serve_media, name='serve_media'),
]

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
