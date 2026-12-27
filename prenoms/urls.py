from django.urls import path

from . import views

app_name = "prenoms"

urlpatterns = [
    path("", views.validation_list, name="validation_list"),
    path("decider/", views.validation_decide, name="validation_decide"),
]
