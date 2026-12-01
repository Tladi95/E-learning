import smtplib

from django.contrib.auth import login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsActiveStudent, IsAdmin, IsSuperAdmin
from accounts.serializers import (
    EmailSerializer,
    LoginSerializer,
    PasswordSerializer,
    SignupSerializer,
    TokenSerializer,
)
from accounts.services import (
    hash_email_token,
    issue_email_token,
    notify_admins_of_pending_student,
    send_password_reset_email,
    send_verification_email,
)
from learning.models import EmailToken


class EmailDeliveryUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Email delivery is temporarily unavailable. Please try again."
    default_code = "email_delivery_unavailable"


def send_or_raise_unavailable(send, *args):
    try:
        return send(*args)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryUnavailable() from exc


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
