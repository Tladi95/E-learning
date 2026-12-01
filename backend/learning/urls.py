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
from learning.student_material_views import (
    StudentGroupListView,
    StudentMaterialDetailView,
    StudentMaterialFileUrlView,
    StudentMaterialListView,
)

urlpatterns = [
    path("groups/", StudentGroupListCreateView.as_view(), name="group-list-create"),
    path("groups/<int:pk>/", StudentGroupDetailView.as_view(), name="group-detail"),
    path("student/groups/", StudentGroupListView.as_view(), name="student-groups"),
    path(
        "student/materials/",
        StudentMaterialListView.as_view(),
        name="student-material-list",
    ),
    path(
        "student/materials/<int:pk>/",
        StudentMaterialDetailView.as_view(),
        name="student-material-detail",
    ),
    path(
        "student/materials/<int:pk>/files/<int:file_pk>/preview/",
        StudentMaterialFileUrlView.as_view(),
        {"disposition": "inline"},
        name="student-material-file-preview",
    ),
    path(
        "student/materials/<int:pk>/files/<int:file_pk>/download/",
        StudentMaterialFileUrlView.as_view(),
        {"disposition": "attachment"},
        name="student-material-file-download",
    ),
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
