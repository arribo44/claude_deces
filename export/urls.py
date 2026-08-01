from django.urls import path

from . import views

app_name = "export"

urlpatterns = [
    path("", views.export_home, name="export_home"),
]
