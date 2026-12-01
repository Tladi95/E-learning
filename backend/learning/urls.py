from django.urls import path

from learning.views import StudentGroupDetailView, StudentGroupListCreateView

urlpatterns = [
    path("groups/", StudentGroupListCreateView.as_view(), name="group-list-create"),
    path("groups/<int:pk>/", StudentGroupDetailView.as_view(), name="group-detail"),
]
