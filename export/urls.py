from django.urls import path

from . import views

app_name = "export"

urlpatterns = [
    path("", views.export_home, name="export_home"),
    path("csv/<str:filename>/", views.csv_view, name="csv_view"),
    path("csv/<str:filename>/telecharger/", views.csv_download, name="csv_download"),
    path("csv/<str:filename>/ouvrir/", views.csv_open, name="csv_open"),
]
