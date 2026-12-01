from rest_framework.permissions import BasePermission

from accounts.models import User


class IsSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role == User.Role.SUPER_ADMIN
            and user.status == User.Status.ACTIVE
        )


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in {User.Role.SUPER_ADMIN, User.Role.ADMIN}
            and user.status == User.Status.ACTIVE
        )


class IsActiveStudent(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.role == User.Role.STUDENT
            and user.status == User.Status.ACTIVE
        )
