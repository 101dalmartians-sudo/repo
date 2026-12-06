from django.http import Http404, HttpResponseForbidden


class DirectorAccessMiddleware:
    read_only_views = {
        'accounts:accounts_home',
        'accounts:login',
        'accounts:director_dashboard',
        'accounts:director_academic_reports',
        'accounts:director_teacher_overview',
        'leadership:resources',
        'leadership:open_document',
        'calendar_index',
    }
    account_views = {'accounts:logout', 'accounts:change_password'}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.user.is_authenticated or not hasattr(request.user, 'director_profile'):
            return None

        view_name = request.resolver_match.view_name
        if view_name in self.account_views:
            return None
        if view_name in self.read_only_views and request.method in ('GET', 'HEAD'):
            return None
        if view_name == 'serve_media':
            raise Http404('File not found.')
        return HttpResponseForbidden('This section is not available to directors.')
