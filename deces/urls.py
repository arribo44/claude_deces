from django.urls import path

from . import views

app_name = "deces"

urlpatterns = [
    path("", views.recherche, name="recherche"),
    path("personne/<str:id_hash>/", views.personne, name="personne"),
    path("nom/", views.nom, name="nom"),
    path("commune/<str:code>/", views.commune, name="commune"),
    path("jumeaux/", views.jumeaux, name="jumeaux"),
    path("communes.json", views.communes_json, name="communes_json"),
]
