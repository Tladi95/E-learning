from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from accounts.models import User


class SignupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, trim_whitespace=True)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(
        min_length=8,
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return email

    def validate(self, attrs):
        user = User(email=attrs["email"], name=attrs["name"])
        try:
            validate_password(attrs["password"], user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )
    account_type = serializers.ChoiceField(choices=("ADMIN", "STUDENT"))


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=32, max_length=256, trim_whitespace=True)


class PasswordSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=32, max_length=256, trim_whitespace=True)
    password = serializers.CharField(
        min_length=8,
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class AdminInviteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, trim_whitespace=True)
    email = serializers.EmailField(max_length=254)

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return email


class AdminAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "name", "email", "status", "last_login"]
        read_only_fields = fields


class SuperAdminChangeRequestSerializer(serializers.Serializer):
    current_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )
    new_email = serializers.EmailField(
        max_length=254,
        required=False,
        allow_blank=True,
    )
    new_password = serializers.CharField(
        min_length=8,
        max_length=128,
        required=False,
        trim_whitespace=False,
        write_only=True,
    )

    def validate_new_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        request = self.context["request"]
        user = request.user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError(
                {"current_password": "The current password is incorrect."}
            )

        new_email = attrs.get("new_email") or None
        if new_email and new_email.casefold() == user.email.casefold():
            raise serializers.ValidationError(
                {"new_email": "Enter a different email address."}
            )
        if new_email and User.objects.filter(email__iexact=new_email).exists():
            raise serializers.ValidationError(
                {"new_email": "An account with this email already exists."}
            )

        new_password = attrs.get("new_password")
        if not new_email and not new_password:
            raise serializers.ValidationError(
                "Enter a new email address, a new password, or both."
            )
        if new_password:
            try:
                validate_password(new_password, user=user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(
                    {"new_password": exc.messages}
                ) from exc
        return attrs


class SuperAdminChangeConfirmSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=32, max_length=256, trim_whitespace=True)
