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
    SuperAdminAdminsView,
    SuperAdminAccessView,
    SuperAdminChangeConfirmView,
    SuperAdminChangeRequestView,
    VerifyEmailView,
    ResendAdminInviteView,
    RevokeAdminAccessView,
)

urlpatterns = [
    path("csrf/", CsrfView.as_view(), name="auth-csrf"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("admin/", AdminAccessView.as_view(), name="auth-admin"),
    path("super-admin/", SuperAdminAccessView.as_view(), name="auth-super-admin"),
    path(
        "super-admin/admins/",
        SuperAdminAdminsView.as_view(),
        name="super-admin-admin-list",
    ),
    path(
        "super-admin/admins/<int:pk>/resend/",
        ResendAdminInviteView.as_view(),
        name="super-admin-admin-resend",
    ),
    path(
        "super-admin/admins/<int:pk>/",
        RevokeAdminAccessView.as_view(),
        name="super-admin-admin-revoke",
    ),
    path(
        "super-admin/account/change-request/",
        SuperAdminChangeRequestView.as_view(),
        name="super-admin-change-request",
    ),
    path(
        "super-admin/account/change-confirm/",
        SuperAdminChangeConfirmView.as_view(),
        name="super-admin-change-confirm",
    ),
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
