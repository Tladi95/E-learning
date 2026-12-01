from django.urls import include, path

urlpatterns = [
    path("api/auth/", include("accounts.urls")),
    path("api/learning/", include("learning.urls")),
    path("api/admin/materials/", include("learning.material_urls")),
]
