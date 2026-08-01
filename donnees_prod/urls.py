from django.urls import path

from . import views

app_name = "donnees_prod"

urlpatterns = [
    path("", views.donnees_prod_list, name="list"),
    path("exporter/", views.donnees_prod_export, name="export"),
    path("purger/", views.donnees_prod_purge, name="purge"),
]
