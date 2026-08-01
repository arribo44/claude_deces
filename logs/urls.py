from django.urls import path

from . import views

app_name = "logs"

urlpatterns = [
    path("", views.log_list, name="log_list"),
    path("purger/", views.log_purge, name="log_purge"),
    path("<int:pk>/detail/", views.log_detail, name="log_detail"),
]
