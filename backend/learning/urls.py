from django.urls import path

from learning.views import (
    ActiveStudentGroupsView,
    ActiveStudentRemovalView,
    AdminStudentsView,
    PendingStudentCountView,
    StudentApprovalView,
    StudentGroupDetailView,
    StudentGroupListCreateView,
    StudentRejectionView,
)

urlpatterns = [
    path("groups/", StudentGroupListCreateView.as_view(), name="group-list-create"),
    path("groups/<int:pk>/", StudentGroupDetailView.as_view(), name="group-detail"),
    path("students/", AdminStudentsView.as_view(), name="admin-student-list"),
    path(
        "students/pending-count/",
        PendingStudentCountView.as_view(),
        name="pending-student-count",
    ),
    path(
        "students/<int:pk>/approve/",
        StudentApprovalView.as_view(),
        name="student-approve",
    ),
    path(
        "students/<int:pk>/reject/",
        StudentRejectionView.as_view(),
        name="student-reject",
    ),
    path(
        "students/<int:pk>/groups/",
        ActiveStudentGroupsView.as_view(),
        name="active-student-groups",
    ),
    path(
        "students/<int:pk>/",
        ActiveStudentRemovalView.as_view(),
        name="active-student-remove",
    ),
]
