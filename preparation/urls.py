from django.urls import path

from . import views

app_name = "preparation"

urlpatterns = [
    path("", views.step_list, name="step_list"),
    path("ajouter/", views.step_create, name="step_create"),
    path("renumeroter/", views.step_renumber, name="step_renumber"),
    path("<int:pk>/ordre/", views.step_edit_order, name="step_edit_order"),
    path("<int:pk>/configurer/", views.step_edit_config, name="step_edit_config"),
    path("<int:pk>/executer/", views.step_run, name="step_run"),
    path("executer-tout/", views.step_run_all, name="step_run_all"),
]
