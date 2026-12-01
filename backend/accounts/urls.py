from django.urls import path

from accounts.views import (
    AdminAccessView,
    AcceptInviteView,
    CsrfView,
    LoginView,
    LogoutView,
    MeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    ResendVerificationView,
    SignupView,
    StudentAccessView,
    SuperAdminAccessView,
    VerifyEmailView,
)

urlpatterns = [
    path("csrf/", CsrfView.as_view(), name="auth-csrf"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("admin/", AdminAccessView.as_view(), name="auth-admin"),
    path("super-admin/", SuperAdminAccessView.as_view(), name="auth-super-admin"),
    path("student/", StudentAccessView.as_view(), name="auth-student"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("signup/", SignupView.as_view(), name="auth-signup"),
    path(
        "verify-email/",
        VerifyEmailView.as_view(),
        name="auth-verify-email",
    ),
    path(
        "resend-verification/",
        ResendVerificationView.as_view(),
        name="auth-resend-verification",
    ),
    path(
        "accept-invite/",
        AcceptInviteView.as_view(),
        name="auth-accept-invite",
    ),
    path(
        "password-reset/",
        PasswordResetRequestView.as_view(),
        name="auth-password-reset",
    ),
    path(
        "password-reset/confirm/",
        PasswordResetConfirmView.as_view(),
        name="auth-password-reset-confirm",
    ),
]
