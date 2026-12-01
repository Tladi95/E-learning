from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import PendingSuperAdminChange, User
from accounts.permissions import IsActiveStudent, IsAdmin, IsSuperAdmin
from accounts.serializers import (
    AdminAccountSerializer,
    AdminInviteSerializer,
    EmailSerializer,
    LoginSerializer,
    PasswordSerializer,
    SignupSerializer,
    SuperAdminChangeConfirmSerializer,
    SuperAdminChangeRequestSerializer,
    TokenSerializer,
)
from accounts.services import (
    EmailDeliveryUnavailable,
    hash_email_token,
    issue_super_admin_change,
    issue_email_token,
    notify_admins_of_pending_student,
    revoke_user_sessions,
    send_admin_invite_email,
    send_or_raise_unavailable,
    send_password_reset_email,
    send_super_admin_change_confirmation,
    send_verification_email,
)
from learning.models import AuditLog, EmailToken


def user_data(user):
    return {
        "id": user.pk,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "status": user.status,
    }


@method_decorator(csrf_protect, name="dispatch")
class CsrfProtectedAPIView(APIView):
    pass


class CsrfView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        from django.middleware.csrf import get_token

        return Response({"csrfToken": get_token(request)})


class MeView(CsrfProtectedAPIView):
    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({"user": None})
        return Response({"user": user_data(request.user)})


class AdminAccessView(CsrfProtectedAPIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response({"user": user_data(request.user)})


class SuperAdminAccessView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        return Response({"user": user_data(request.user)})


class SuperAdminAdminsView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        admins = User.objects.filter(
            role=User.Role.ADMIN,
            status__in=(User.Status.INVITED, User.Status.ACTIVE),
        ).order_by("name", "email")
        return Response(AdminAccountSerializer(admins, many=True).data)

    def post(self, request):
        serializer = AdminInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            with transaction.atomic():
                admin = User.objects.create_user(
                    email=data["email"],
                    name=data["name"],
                    role=User.Role.ADMIN,
                    status=User.Status.INVITED,
                    invited_by=request.user,
                )
                raw_token = issue_email_token(
                    admin,
                    EmailToken.Type.ADMIN_INVITE,
                )
                AuditLog.objects.create(
                    actor=request.user,
                    action="ADMIN_INVITED",
                    target_id=str(admin.pk),
                )
        except IntegrityError:
            return Response(
                {"email": ["An account with this email already exists."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        send_or_raise_unavailable(send_admin_invite_email, admin, raw_token)
        return Response(
            AdminAccountSerializer(admin).data,
            status=status.HTTP_201_CREATED,
        )


class ResendAdminInviteView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        with transaction.atomic():
            admin = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.ADMIN,
                status=User.Status.INVITED,
            )
            raw_token = issue_email_token(admin, EmailToken.Type.ADMIN_INVITE)
            AuditLog.objects.create(
                actor=request.user,
                action="ADMIN_INVITE_RESENT",
                target_id=str(admin.pk),
            )

        send_or_raise_unavailable(send_admin_invite_email, admin, raw_token)
        return Response({"detail": "A new invitation email has been sent."})


class RevokeAdminAccessView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def delete(self, request, pk):
        with transaction.atomic():
            admin = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.ADMIN,
                status__in=(User.Status.INVITED, User.Status.ACTIVE),
            )
            admin.status = User.Status.REJECTED
            admin.save(update_fields=["status"])
            EmailToken.objects.filter(
                user=admin,
                type=EmailToken.Type.ADMIN_INVITE,
                used_at__isnull=True,
            ).update(used_at=timezone.now())
            revoke_user_sessions(admin)
            AuditLog.objects.create(
                actor=request.user,
                action="ADMIN_REVOKED",
                target_id=str(admin.pk),
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class SuperAdminChangeRequestView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request):
        serializer = SuperAdminChangeRequestSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        new_email = data.get("new_email") or None
        new_password_hash = (
            make_password(data["new_password"])
            if data.get("new_password")
            else ""
        )

        with transaction.atomic():
            if new_email and User.objects.filter(
                email__iexact=new_email
            ).exclude(pk=request.user.pk).exists():
                return Response(
                    {"new_email": ["An account with this email already exists."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            raw_token = issue_super_admin_change(
                request.user,
                new_email=new_email,
                new_password_hash=new_password_hash,
            )

        recipient = new_email or request.user.email
        changed_items = []
        if new_email:
            changed_items.append("your email address")
        if new_password_hash:
            changed_items.append("your password")
        send_or_raise_unavailable(
            send_super_admin_change_confirmation,
            request.user,
            raw_token,
            recipient,
            " and ".join(changed_items),
        )
        return Response(
            {"detail": f"A confirmation link has been sent to {recipient}."}
        )


class SuperAdminChangeConfirmView(CsrfProtectedAPIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request):
        serializer = SuperAdminChangeConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        now = timezone.now()
        with transaction.atomic():
            pending_change = (
                PendingSuperAdminChange.objects.select_for_update()
                .filter(
                    user=request.user,
                    token_hash=hash_email_token(serializer.validated_data["token"]),
                    used_at__isnull=True,
                    expires_at__gt=now,
                )
                .first()
            )
            if pending_change is None:
                return Response(
                    {"detail": "This confirmation link is invalid or has expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            user = get_object_or_404(
                User.objects.select_for_update(),
                pk=request.user.pk,
                role=User.Role.SUPER_ADMIN,
                status=User.Status.ACTIVE,
            )
            if pending_change.new_email and User.objects.filter(
                email__iexact=pending_change.new_email
            ).exclude(pk=user.pk).exists():
                return Response(
                    {"new_email": ["An account with this email already exists."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            update_fields = []
            if pending_change.new_email:
                user.email = pending_change.new_email
                user.email_verified_at = now
                update_fields.extend(["email", "email_verified_at"])
            password_changed = bool(pending_change.new_password_hash)
            if password_changed:
                user.password = pending_change.new_password_hash
                update_fields.append("password")
            user.save(update_fields=update_fields)
            pending_change.used_at = now
            pending_change.save(update_fields=["used_at"])

        if password_changed:
            update_session_auth_hash(request, user)
        return Response(
            {
                "detail": "Your account changes have been confirmed.",
                "password_changed": password_changed,
            }
        )


class StudentAccessView(CsrfProtectedAPIView):
    permission_classes = [IsActiveStudent]

    def get(self, request):
        return Response({"user": user_data(request.user)})


class SignupView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_signup"

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=data["email"],
                    name=data["name"],
                    password=data["password"],
                    role=User.Role.STUDENT,
                    status=User.Status.UNVERIFIED,
                )
                raw_token = issue_email_token(
                    user,
                    EmailToken.Type.VERIFY_EMAIL,
                )
        except IntegrityError:
            return Response(
                {"email": ["An account with this email already exists."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        send_or_raise_unavailable(send_verification_email, user, raw_token)
        return Response(
            {"detail": "Check your email for a verification link."},
            status=status.HTTP_201_CREATED,
        )


class LoginView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = User.objects.filter(email__iexact=data["email"]).first()
        if user is None or not user.check_password(data["password"]):
            return self.invalid_credentials()

        is_allowed_role = (
            user.role in {User.Role.SUPER_ADMIN, User.Role.ADMIN}
            if data["account_type"] == "ADMIN"
            else user.role == User.Role.STUDENT
        )
        if not is_allowed_role:
            return self.invalid_credentials()

        if user.status == User.Status.UNVERIFIED:
            return Response(
                {
                    "code": "email_not_verified",
                    "detail": "Please verify your email before signing in.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        if (
            user.role in {User.Role.SUPER_ADMIN, User.Role.ADMIN}
            and user.status != User.Status.ACTIVE
        ):
            return self.invalid_credentials()
        if user.status == User.Status.INVITED or not user.is_active:
            return self.invalid_credentials()

        login(
            request,
            user,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        return Response({"user": user_data(user)})

    @staticmethod
    def invalid_credentials():
        return Response(
            {
                "code": "invalid_credentials",
                "detail": "Invalid email or password",
            },
            status=status.HTTP_401_UNAUTHORIZED,
        )


class LogoutView(CsrfProtectedAPIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResendVerificationView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_verification_resend"

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        user = User.objects.filter(
            email__iexact=email,
            role=User.Role.STUDENT,
            status=User.Status.UNVERIFIED,
        ).first()

        if user is not None:
            with transaction.atomic():
                raw_token = issue_email_token(
                    user,
                    EmailToken.Type.VERIFY_EMAIL,
                )
            send_or_raise_unavailable(send_verification_email, user, raw_token)

        return Response(
            {"detail": "If the account needs verification, a new link has been sent."}
        )


class VerifyEmailView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = TokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_token = serializer.validated_data["token"]

        with transaction.atomic():
            email_token = (
                EmailToken.objects.select_for_update()
                .select_related("user")
                .filter(
                    token_hash=hash_email_token(raw_token),
                    type=EmailToken.Type.VERIFY_EMAIL,
                    used_at__isnull=True,
                    expires_at__gt=timezone.now(),
                )
                .first()
            )
            if (
                email_token is None
                or email_token.user.role != User.Role.STUDENT
                or email_token.user.status != User.Status.UNVERIFIED
            ):
                return Response(
                    {"detail": "This verification link is invalid or has expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            user = email_token.user
            user.email_verified_at = timezone.now()
            user.status = User.Status.PENDING_APPROVAL
            user.save(update_fields=["email_verified_at", "status"])
            email_token.used_at = timezone.now()
            email_token.save(update_fields=["used_at"])

        send_or_raise_unavailable(notify_admins_of_pending_student, user)
        return Response(
            {
                "detail": (
                    "Email verified. Your account is waiting for admin approval."
                )
            }
        )


class AcceptInviteView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            email_token = (
                EmailToken.objects.select_for_update()
                .select_related("user")
                .filter(
                    token_hash=hash_email_token(data["token"]),
                    type=EmailToken.Type.ADMIN_INVITE,
                    used_at__isnull=True,
                    expires_at__gt=timezone.now(),
                )
                .first()
            )
            if (
                email_token is None
                or email_token.user.role != User.Role.ADMIN
                or email_token.user.status != User.Status.INVITED
            ):
                return Response(
                    {"detail": "This invitation link is invalid or has expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            user = email_token.user
            try:
                validate_password(data["password"], user=user)
            except DjangoValidationError as exc:
                return Response(
                    {"password": list(exc.messages)},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.set_password(data["password"])
            user.email_verified_at = timezone.now()
            user.status = User.Status.ACTIVE
            user.save(
                update_fields=["password", "email_verified_at", "status"]
            )
            email_token.used_at = timezone.now()
            email_token.save(update_fields=["used_at"])

        return Response(
            {"detail": "Your admin account is ready. You can now sign in."}
        )


class PasswordResetRequestView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password_reset"

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"],
            status__in=(
                User.Status.ACTIVE,
                User.Status.PENDING_APPROVAL,
                User.Status.REJECTED,
            ),
        ).first()
        if user is not None:
            with transaction.atomic():
                raw_token = issue_email_token(
                    user,
                    EmailToken.Type.RESET_PASSWORD,
                )
            send_or_raise_unavailable(send_password_reset_email, user, raw_token)

        return Response(
            {
                "detail": (
                    "If an account exists for that email, a password reset link "
                    "has been sent."
                )
            }
        )


class PasswordResetConfirmView(CsrfProtectedAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            email_token = (
                EmailToken.objects.select_for_update()
                .select_related("user")
                .filter(
                    token_hash=hash_email_token(data["token"]),
                    type=EmailToken.Type.RESET_PASSWORD,
                    used_at__isnull=True,
                    expires_at__gt=timezone.now(),
                )
                .first()
            )
            if email_token is None:
                return Response(
                    {"detail": "This password reset link is invalid or has expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            user = email_token.user
            try:
                validate_password(data["password"], user=user)
            except DjangoValidationError as exc:
                return Response(
                    {"password": list(exc.messages)},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.set_password(data["password"])
            user.save(update_fields=["password"])
            email_token.used_at = timezone.now()
            email_token.save(update_fields=["used_at"])

        return Response({"detail": "Your password has been reset. You can sign in."})
