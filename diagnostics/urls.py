from django.urls import path

from . import views

app_name = "diagnostics"

urlpatterns = [
    path("", views.check_list, name="check_list"),
    path("<slug:slug>/", views.check_detail, name="check_detail"),
    path("<slug:slug>/exporter/", views.check_export, name="check_export"),
]
