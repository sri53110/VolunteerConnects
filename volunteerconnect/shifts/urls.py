from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("live/shifts/", views.live_shifts, name="live_shifts"),
    path("login/", auth_views.LoginView.as_view(template_name="login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("shifts/new/", views.shift_create, name="shift_create"),
    path("shifts/<int:pk>/", views.shift_detail, name="shift_detail"),
    path("shifts/<int:pk>/signup/", views.signup_view, name="signup"),
    path("shifts/<int:pk>/assign/", views.assign_view, name="assign"),
    path("shifts/<int:pk>/capacity/", views.capacity_view, name="capacity"),
    path("shifts/<int:pk>/status/", views.status_view, name="shift_status"),
    path("shifts/<int:pk>/announce/", views.announce_view, name="announce"),
    path("signups/<int:pk>/withdraw/", views.withdraw_view, name="withdraw"),
    path("signups/<int:pk>/attendance/", views.attendance_view, name="attendance"),
    path("audit/", views.audit_view, name="audit"),
]
