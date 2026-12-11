from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.urls import reverse
from django.http import HttpResponseForbidden, HttpResponseRedirect
from django.contrib.auth.models import User
from django.core.paginator import Paginator

from decimal import Decimal

from django.db.models import Case, F, IntegerField, Q, Sum, Value, When
from django.utils import timezone

from apps.finance.services import FinancialService
from apps.news.forms import HomepageInquiryForm
from apps.students.models import StudentProfile, FinancialRecord, AttendanceRecord
from apps.teachers.models import TeacherProfile
from apps.notifications.models import Notification
from apps.news.models import (
    GalleryImage,
    HomePageContactSection,
    HomepageInquiry,
    HomepageSettings,
    News,
)
from apps.grades.models import Grade
from apps.reports.services import BiWeeklyReportService


@never_cache
@ensure_csrf_cookie
def login_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:accounts_home')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            if hasattr(user, 'director_profile') and not user.director_profile.approved:
                messages.error(request, 'Your director account is awaiting administrator approval.')
                return render(request, 'accounts/login.html')
            if hasattr(user, 'director_profile') and not user.is_active:
                messages.error(request, 'Your account is inactive.')
                return render(request, 'accounts/login.html')
            login(request, user)
            return redirect('accounts:accounts_home')
        messages.error(request, 'Invalid username or password.')

    return render(request, 'accounts/login.html')


def logout_view(request):
    logout(request)
    return redirect('accounts:login')


@login_required
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, 'Your password has been changed successfully.')
        return redirect('accounts:accounts_home')
    return render(request, 'accounts/change_password.html', {'form': form})


def home(request):
    # Public landing page for unauthenticated users
    if not request.user.is_authenticated:
        inquiry_form = HomepageInquiryForm(request.POST or None)
        if request.method == 'POST':
            if inquiry_form.is_valid():
                inquiry_form.save()
                return HttpResponseRedirect(f"{reverse('accounts:accounts_home')}#contact")

        homepage_settings = HomepageSettings.get_solo()
        news = News.objects.all().order_by('-created_at')[:5]
        gallery_images = list(GalleryImage.objects.filter(active=True).order_by('order', '-created_at')[:8])
        contact_section = homepage_settings.contact_section or HomePageContactSection.objects.first() or HomePageContactSection()
        homepage_feature_cards = list(homepage_settings.feature_cards.filter(is_active=True).order_by('order', 'id'))
        for index, card in enumerate(homepage_feature_cards):
            card.fallback_gallery_image = gallery_images[index] if index < len(gallery_images) else None

        hero_heading = (homepage_settings.hero_heading or 'Aspire Academy').strip() or 'Aspire Academy'
        heading_parts = hero_heading.split(maxsplit=1)
        hero_heading_primary = heading_parts[0]
        hero_heading_accent = heading_parts[1] if len(heading_parts) > 1 else ''

        return render(request, 'home.html', {
            'news': news,
            'gallery_images': gallery_images,
            'contact_section': contact_section,
            'homepage_settings': homepage_settings,
            'homepage_feature_cards': homepage_feature_cards,
            'hero_heading_primary': hero_heading_primary,
            'hero_heading_accent': hero_heading_accent,
            'inquiry_form': inquiry_form,
            'notifications_count': 0,
        })

    # Authenticated users: route to their dashboards
    profile = None
    role = None
    if hasattr(request.user, 'director_profile'):
        profile = request.user.director_profile
        role = 'director'
    elif hasattr(request.user, 'student_profile'):
        profile = request.user.student_profile
        role = 'student'
    elif hasattr(request.user, 'teacher_profile'):
        profile = request.user.teacher_profile
        role = 'teacher'
    elif hasattr(request.user, 'admin_profile'):
        profile = request.user.admin_profile
        role = 'admin'
    else:
        return render(request, 'accounts/unknown_role.html')

    # require admin approval (email verification removed; approval alone is sufficient)
    if not getattr(profile, 'approved', False):
        return render(request, 'accounts/approval_pending.html')

    if role == 'student':
        return redirect('students_dashboard')
    if role == 'teacher':
        return redirect('teachers_dashboard')
    if role == 'director':
        return redirect('accounts:director_dashboard')
    return redirect('accounts:admin_dashboard')


@login_required
def director_dashboard(request):
    if not hasattr(request.user, 'director_profile'):
        return redirect('accounts:accounts_home')

    director_profile = request.user.director_profile
    if not director_profile.approved:
        return redirect('accounts:accounts_home')

    return render(request, 'accounts/director_dashboard.html', {
        'director_profile': director_profile,
    })


@login_required
@never_cache
def director_academic_reports(request):
    if not hasattr(request.user, 'director_profile') or not request.user.director_profile.approved:
        return redirect('accounts:accounts_home')

    from apps.reports.models import BiWeeklyReport, ReportingPeriod

    published_reports = BiWeeklyReport.objects.select_related(
        'period', 'student', 'student__user'
    ).filter(status='published').order_by('-published_at', '-created_at', '-pk')
    periods = ReportingPeriod.objects.filter(
        reports__status='published',
    ).distinct().order_by('-year', '-start_date')
    years = list(periods.order_by('-year').values_list('year', flat=True).distinct())
    year = request.GET.get('year', '')
    term = request.GET.get('term', '')
    valid_terms = {'term1', 'term2', 'term3'}
    filter_error = ''
    if year and (len(year) != 4 or not year.isascii() or not year.isdigit() or int(year) not in years):
        filter_error = 'Choose a valid reporting year.'
    elif term and term not in valid_terms:
        filter_error = 'Choose a valid term.'
    else:
        if year:
            published_reports = published_reports.filter(period__year=int(year))
        if term:
            published_reports = published_reports.filter(period__term=term)
    if filter_error:
        published_reports = published_reports.none()

    return render(request, 'accounts/director_academic_reports.html', {
        'reports_page': Paginator(published_reports, 25).get_page(request.GET.get('page')),
        'years': years,
        'selected_year': year,
        'selected_term': term,
        'filter_error': filter_error,
    })


@login_required
@never_cache
def director_teacher_overview(request):
    if not hasattr(request.user, 'director_profile') or not request.user.director_profile.approved:
        return redirect('accounts:accounts_home')

    teachers = TeacherProfile.objects.filter(approved=True).select_related('user').order_by(
        'user__last_name', 'user__first_name', 'user__username',
    )
    department_rows = [
        {
            'department': department,
            'count': teachers.filter(department=department).count(),
        }
        for department in teachers.values_list('department', flat=True).distinct().order_by('department')
    ]
    return render(request, 'accounts/director_teacher_overview.html', {
        'department_rows': department_rows,
        'approved_teacher_count': teachers.count(),
        'approved_student_count': StudentProfile.objects.filter(approved=True).count(),
        'teachers': teachers,
    })


@login_required
def admin_dashboard(request):
    if hasattr(request.user, 'director_profile'):
        return HttpResponseForbidden('This section is restricted to administrators.')

    if not hasattr(request.user, 'admin_profile'):
        return redirect('accounts:accounts_home')

    admin_profile = request.user.admin_profile
    if not admin_profile.approved:
        return redirect('accounts:accounts_home')

    total_students = StudentProfile.objects.filter(approved=True).count()
    known_terms = [term for term, _ in FinancialRecord.TERM_CHOICES]
    has_ambiguous_financial_period = (
        FinancialRecord.objects.exclude(term__in=known_terms).exists()
        or FinancialRecord.objects.filter(year__lte=0).exists()
    )
    latest_financial_record = None
    if not has_ambiguous_financial_period:
        latest_financial_record = FinancialRecord.objects.filter(
            term__in=known_terms,
            year=timezone.localdate().year,
        ).annotate(
            term_order=Case(
                When(term='term3', then=Value(3)),
                When(term='term2', then=Value(2)),
                When(term='term1', then=Value(1)),
                output_field=IntegerField(),
            )
        ).order_by('-year', '-term_order', '-pk').first()
    total_fees_collected = None
    total_outstanding = None
    overdue_accounts = None

    if latest_financial_record:
        current_period_records = FinancialRecord.objects.filter(
            term=latest_financial_record.term,
            year=latest_financial_record.year,
        )
        total_fees_collected = current_period_records.aggregate(
            total=Sum(F('transport_paid') + F('tuition_paid'))
        )['total'] or Decimal('0.00')
        total_outstanding = current_period_records.aggregate(
            total=Sum(F('transport_balance') + F('tuition_balance'))
        )['total'] or Decimal('0.00')
        overdue_accounts = current_period_records.filter(
            Q(status='overdue') | (
                Q(due_date__lt=timezone.now().date())
                & (Q(transport_balance__gt=0) | Q(tuition_balance__gt=0))
            )
        ).values('student_id').distinct().count()

    latest_fee_income = FinancialService.get_effective_payments().select_related(
        'student__user'
    ).filter(
        financial_record__isnull=False,
    ).order_by('-payment_date', '-created_at', '-pk')[:4]
    attendance_rate = AttendanceRecord.objects.filter(status='present').count()
    attendance_total = AttendanceRecord.objects.count() or 1
    attendance_percentage = (attendance_rate / attendance_total) * 100 if attendance_total else 0
    notifications_count = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()

    return render(request, 'accounts/admin_dashboard.html', {
        'admin_profile': admin_profile,
        'notifications_count': notifications_count,
        'total_students': total_students,
        'total_fees_collected': total_fees_collected,
        'total_outstanding': total_outstanding,
        'current_term': latest_financial_record,
        'has_ambiguous_financial_period': has_ambiguous_financial_period,
        'latest_fee_income': latest_fee_income,
        'attendance_percentage': attendance_percentage,
        'overdue_accounts': overdue_accounts,
        'reporting_metrics': BiWeeklyReportService.get_admin_metrics(),
    })


def signup_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:accounts_home')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        email = request.POST.get('email', '').strip()
        role = request.POST.get('role')

        if not username or not password or not role:
            messages.error(request, 'Please fill all required fields.')
        elif User.objects.filter(username=username).exists():
            messages.error(request, 'Username already taken.')
        else:
            user = User.objects.create_user(username=username, password=password, email=email)
            if role == 'student':
                student_id = request.POST.get('student_id', '') or f"S{user.id:04d}"
                current_class = request.POST.get('current_class', '')
                StudentProfile.objects.create(user=user, student_id=student_id, current_class=current_class)
            elif role == 'teacher':
                department = request.POST.get('department', '')
                TeacherProfile.objects.create(user=user, department=department)
            else:  # admin
                from .models import AdminProfile
                approved_admins = AdminProfile.objects.filter(approved=True).count()
                if approved_admins >= 10:
                    messages.error(request, 'Maximum number of admins reached. Cannot register new admin.')
                    user.delete()
                    return render(request, 'accounts/signup.html')

                if approved_admins < 5:
                    AdminProfile.objects.create(user=user, approved=True, email_verified=True)
                    user.is_staff = True
                    user.is_superuser = True
                    user.save()
                else:
                    AdminProfile.objects.create(user=user)
            # skip email verification flow; new accounts await admin approval if not auto-approved
            return redirect('accounts:accounts_home')

    return render(request, 'accounts/signup.html')

# Verification endpoints removed; admin approval is now the only acceptance step.


@login_required
def admin_approvals(request):
    # simple admin approvals page that lists pending admin profiles for approval
    if not request.user.is_staff:
        return redirect('accounts:accounts_home')

    from .models import AdminProfile, DirectorProfile
    pending = AdminProfile.objects.filter(approved=False)
    pending_directors = DirectorProfile.objects.filter(approved=False)
    if request.method == 'POST':
        action = request.POST.get('action')
        profile_id = request.POST.get('profile_id')
        profile_type = request.POST.get('profile_type', 'admin')
        if profile_type == 'director':
            try:
                profile = DirectorProfile.objects.get(pk=profile_id)
            except DirectorProfile.DoesNotExist:
                profile = None
            if profile and action == 'approve':
                profile.approved = True
                profile.email_verified = True
                profile.save()
                messages.success(request, f'Approved {profile.user.username}')
            elif profile and action == 'reject':
                profile.user.delete()
                messages.success(request, 'Rejected and removed account.')
        else:
            try:
                profile = AdminProfile.objects.get(pk=profile_id)
            except AdminProfile.DoesNotExist:
                profile = None
            if profile and action == 'approve':
                if AdminProfile.objects.filter(approved=True).count() >= 10:
                    messages.error(request, 'Cannot approve: admin limit reached.')
                else:
                    profile.approved = True
                    profile.email_verified = True
                    profile.user.is_staff = True
                    profile.user.is_superuser = True
                    profile.user.save()
                    profile.save()
                    messages.success(request, f'Approved {profile.user.username}')
            elif profile and action == 'reject':
                profile.user.delete()
                messages.success(request, 'Rejected and removed account.')

    return render(request, 'accounts/admin_approvals.html', {
        'pending': pending,
        'pending_directors': pending_directors,
    })


@login_required
def manage_profiles(request):
    # allow admins to view and approve/reject student and teacher profiles
    if not request.user.is_staff:
        return redirect('accounts:accounts_home')

    pending_students = StudentProfile.objects.filter(approved=False)
    pending_teachers = TeacherProfile.objects.filter(approved=False)

    if request.method == 'POST':
        action = request.POST.get('action')
        profile_type = request.POST.get('type')
        profile_id = request.POST.get('profile_id')

        if profile_type == 'student':
            try:
                prof = StudentProfile.objects.get(pk=profile_id)
            except StudentProfile.DoesNotExist:
                prof = None
        else:
            try:
                prof = TeacherProfile.objects.get(pk=profile_id)
            except TeacherProfile.DoesNotExist:
                prof = None

        if prof and action == 'approve':
            prof.approved = True
            prof.email_verified = True
            prof.save()
            # notify all approved admins
            from .models import AdminProfile
            admins = AdminProfile.objects.filter(approved=True)
            for a in admins:
                Notification.objects.create(
                    recipient=a.user,
                    title=f"Approved {prof.user.username}",
                    message=f"{request.user.username} approved {prof.user.username} ({profile_type}).",
                )
            messages.success(request, f'Approved {prof.user.username}')
        elif prof and action == 'reject':
            username = prof.user.username
            prof.user.delete()
            from .models import AdminProfile
            admins = AdminProfile.objects.filter(approved=True)
            for a in admins:
                Notification.objects.create(
                    recipient=a.user,
                    title=f"Rejected {username}",
                    message=f"{request.user.username} rejected and removed {username} ({profile_type}).",
                )
            messages.success(request, f'Rejected and removed {username}')

        return redirect('accounts:manage_profiles')

    return render(request, 'accounts/manage_profiles.html', {
        'pending_students': pending_students,
        'pending_teachers': pending_teachers,
    })


@login_required
def edit_profile(request, profile_type, profile_id):
    if not request.user.is_staff:
        return redirect('accounts:accounts_home')

    if profile_type == 'student':
        try:
            prof = StudentProfile.objects.get(pk=profile_id)
        except StudentProfile.DoesNotExist:
            return redirect('accounts:manage_profiles')
    else:
        try:
            prof = TeacherProfile.objects.get(pk=profile_id)
        except TeacherProfile.DoesNotExist:
            return redirect('accounts:manage_profiles')

    if request.method == 'POST':
        # allow editing simple fields
        if profile_type == 'student':
            prof.student_id = request.POST.get('student_id', prof.student_id)
            prof.current_class = request.POST.get('current_class', prof.current_class)
        else:
            prof.department = request.POST.get('department', prof.department)
            prof.work_email = request.POST.get('work_email', prof.work_email)
            prof.phone_number = request.POST.get('phone_number', prof.phone_number)
        
        # handle profile picture upload
        if 'profile_picture' in request.FILES:
            prof.profile_picture = request.FILES['profile_picture']
        
        prof.save()

        # notify admins of edit
        from .models import AdminProfile
        admins = AdminProfile.objects.filter(approved=True)
        for a in admins:
            Notification.objects.create(
                recipient=a.user,
                title=f"Edited {prof.user.username}",
                message=f"{request.user.username} edited {prof.user.username} ({profile_type}).",
            )

        messages.success(request, 'Profile updated')
        return redirect('accounts:manage_profiles')

    return render(request, 'accounts/edit_profile.html', {'profile': prof, 'type': profile_type})
