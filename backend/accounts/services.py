import hashlib
import secrets
import smtplib
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.mail import EmailMessage, send_mail
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from accounts.models import PendingSuperAdminChange, User
from learning.models import EmailToken

TOKEN_LIFETIMES = {
    EmailToken.Type.VERIFY_EMAIL: timedelta(hours=24),
    EmailToken.Type.RESET_PASSWORD: timedelta(hours=1),
    EmailToken.Type.ADMIN_INVITE: timedelta(hours=48),
}
SUPER_ADMIN_CHANGE_LIFETIME = timedelta(hours=1)


class EmailDeliveryUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Email delivery is temporarily unavailable. Please try again."
    default_code = "email_delivery_unavailable"


def send_or_raise_unavailable(send, *args):
    try:
        return send(*args)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryUnavailable() from exc


def issue_email_token(user, token_type):
    raw_token = secrets.token_urlsafe(32)
    now = timezone.now()
    EmailToken.objects.filter(
        user=user,
        type=token_type,
        used_at__isnull=True,
    ).update(used_at=now)
    EmailToken.objects.create(
        user=user,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        type=token_type,
        expires_at=now + TOKEN_LIFETIMES[token_type],
    )
    return raw_token


def issue_super_admin_change(user, *, new_email, new_password_hash):
    raw_token = secrets.token_urlsafe(32)
    now = timezone.now()
    PendingSuperAdminChange.objects.filter(
        user=user,
        used_at__isnull=True,
    ).update(used_at=now)
    PendingSuperAdminChange.objects.create(
        user=user,
        token_hash=hash_email_token(raw_token),
        new_email=new_email,
        new_password_hash=new_password_hash or "",
        expires_at=now + SUPER_ADMIN_CHANGE_LIFETIME,
    )
    return raw_token


def revoke_user_sessions(user):
    session_keys = []
    for session in Session.objects.filter(
        expire_date__gt=timezone.now()
    ).iterator():
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            session_keys.append(session.session_key)
    if session_keys:
        Session.objects.filter(session_key__in=session_keys).delete()


def hash_email_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def send_verification_email(user, raw_token):
    link = (
        f"{settings.FRONTEND_URL.rstrip('/')}/verify-email"
        f"?token={quote(raw_token)}"
    )
    return send_mail(
        "Verify your Okuhle Digital account",
        (
            f"Hi {user.name},\n\n"
            "Please verify your email address to continue:\n"
            f"{link}\n\n"
            "This link expires in 24 hours and can only be used once."
        ),
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )


def send_password_reset_email(user, raw_token):
    link = (
        f"{settings.FRONTEND_URL.rstrip('/')}/password-reset/confirm"
        f"?token={quote(raw_token)}"
    )
    return send_mail(
        "Reset your Okuhle Digital password",
        (
            f"Hi {user.name},\n\n"
            "Use this link to choose a new password:\n"
            f"{link}\n\n"
            "This link expires in 1 hour and can only be used once."
        ),
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )


def send_admin_invite_email(user, raw_token):
    link = (
        f"{settings.FRONTEND_URL.rstrip('/')}/accept-invite"
        f"?token={quote(raw_token)}"
    )
    return send_mail(
        "You’re invited to Okuhle Digital",
        (
            f"Hi {user.name},\n\n"
            "You have been invited to join Okuhle Digital as an admin. "
            "Use this link to set your password:\n"
            f"{link}\n\n"
            "This invitation expires in 48 hours and can only be used once."
        ),
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )


def send_super_admin_change_confirmation(user, raw_token, recipient, summary):
    link = (
        f"{settings.FRONTEND_URL.rstrip('/')}/admin/settings/confirm"
        f"?token={quote(raw_token)}"
    )
    return send_mail(
        "Confirm your Okuhle Digital account change",
        (
            f"Hi {user.name},\n\n"
            f"Confirm this requested change to your super-admin account: {summary}.\n"
            "If you did not request this change, you can ignore this email.\n\n"
            f"Confirm the change here:\n{link}\n\n"
            "This link expires in 1 hour and can only be used once."
        ),
        settings.DEFAULT_FROM_EMAIL,
        [recipient],
        fail_silently=False,
    )


def notify_admins_of_pending_student(user):
    recipients = list(
        User.objects.filter(
            role__in=(User.Role.SUPER_ADMIN, User.Role.ADMIN),
            status=User.Status.ACTIVE,
        ).values_list("email", flat=True)
    )
    if not recipients:
        return 0
    message = EmailMessage(
        "A student is waiting for approval",
        f"{user.name} ({user.email}) has verified their email and is waiting for approval.",
        settings.DEFAULT_FROM_EMAIL,
        bcc=recipients,
    )
    return message.send(fail_silently=False)


def send_student_approved_email(user, group_names):
    return send_mail(
        "Your Okuhle Digital account is approved",
        (
            "Your account is approved. You were added to: "
            f"{', '.join(group_names)}. "
            "Log in to see your materials."
        ),
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )
