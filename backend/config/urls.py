from django.urls import include, path

urlpatterns = [
    path("api/", include("routing.urls")),
    path("", include("routing.urls")),  # also works if the host strips the /api prefix
]