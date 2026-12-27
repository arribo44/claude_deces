from django.urls import path

from . import prenoms_views, views

app_name = "stats"

urlpatterns = [
    path("", views.stats_home, name="stats_home"),
    path("prenoms/", views.prenoms_dashboard, name="prenoms_dashboard"),
    path("prenoms/evolution/", prenoms_views.evolution, name="prenoms_evolution"),
    path("prenoms/commune/", prenoms_views.commune, name="prenoms_commune"),
    path("prenoms/palmares/", prenoms_views.palmares, name="prenoms_palmares"),
]
