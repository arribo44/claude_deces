from django.urls import path

from . import views

app_name = "referentiel"

urlpatterns = [
    path("", views.referentiel_home, name="home"),
    path("communes/", views.referentiel_communes, name="communes"),
    path("importer/", views.referentiel_import, name="import"),
    path("purger-pays/", views.referentiel_purge_country, name="purge_country"),
    path("purger-tout/", views.referentiel_purge_all, name="purge_all"),
    path("requeter/", views.referentiel_query, name="query"),
    path("requeter/favori/", views.referentiel_favorite_toggle, name="favorite_toggle"),
]
