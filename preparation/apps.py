from django.apps import AppConfig


class PreparationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'preparation'

    def ready(self):
        from . import steps  # noqa: F401 — enregistre les handlers dans STEP_REGISTRY
