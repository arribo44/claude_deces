from django.urls import path

from . import views

app_name = "diagnostics"

urlpatterns = [
    path("", views.check_list, name="check_list"),
    path("recalculer/", views.check_recompute_all, name="check_recompute_all"),
    path("<slug:slug>/", views.check_detail, name="check_detail"),
    path("<slug:slug>/exporter/", views.check_export, name="check_export"),
    path("<slug:slug>/recalculer/", views.check_recompute, name="check_recompute"),
    path("<slug:slug>/masquer/", views.check_hide, name="check_hide"),
    path("<slug:slug>/reafficher/", views.check_restore, name="check_restore"),
]
