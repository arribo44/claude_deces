from django.urls import path

from . import views

app_name = "databrowse"

urlpatterns = [
    path("", views.deces_list, name="deces_list"),
    path("exporter/", views.deces_export, name="deces_export"),
]
