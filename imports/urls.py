from django.urls import path

from . import views

app_name = "imports"

urlpatterns = [
    path("", views.import_home, name="import_home"),
    path("lancer/", views.import_run, name="import_run"),
]
