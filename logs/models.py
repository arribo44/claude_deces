from django.conf import settings
from django.db import models


class ActionLog(models.Model):
    """Journal des actions effectuées dans le back office (Import, Export, Préparation,
    lancement de batch). Alimenté via logs.services.log_action depuis les vues des autres
    apps — voir preparation/views.py, imports/views.py, export/views.py, databrowse/views.py,
    diagnostics/views.py."""

    CATEGORY_CHOICES = [
        ("import", "Import"),
        ("export", "Export"),
        ("preparation", "Préparation"),
        ("batch", "Batch"),
        ("diagnostic", "Diagnostic"),
    ]

    created_at = models.DateTimeField(auto_now_add=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    label = models.CharField(max_length=500)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    # Identifiant de l'exécution côté DuckDB (preparation.runner.run_step), permettant de
    # relier cette entrée au détail avant/après enregistré dans
    # core.duckdb_utils.AUDIT_TABLE_NAME (table "preparation_audit_log"). Vide si l'action
    # n'a pas de détail ligne-par-ligne (import, export, batch).
    run_id = models.CharField(max_length=36, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at} — {self.label}"
