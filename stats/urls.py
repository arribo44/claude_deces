from django.urls import path

from . import views

app_name = "stats"

urlpatterns = [
    path("", views.stats_home, name="stats_home"),
    path("prenoms/", views.prenoms_dashboard, name="prenoms_dashboard"),
]
