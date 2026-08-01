from django.conf import settings
from django.db import models

# Les données référentielles (table "geonames") vivent dans leur propre base DuckDB
# (settings.DUCKDB_GEONAMES_PATH), pas dans l'ORM Django (voir referentiel/geonames.py).
# Seuls l'historique et les favoris du requêteur SQL sont stockés ici (db.sqlite3), au même
# titre que PreparationStep/ImportRun.

HISTORY_LIMIT = 5


class QueryHistoryEntry(models.Model):
    """Une requête SQL exécutée depuis le requêteur du référentiel. Seules les
    HISTORY_LIMIT (5) plus récentes sont conservées (voir referentiel/views.py)."""

    sql = models.TextField()
    executed_at = models.DateTimeField(auto_now_add=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["-executed_at"]


class FavoriteQuery(models.Model):
    """Requête SQL sauvegardée par l'utilisateur (cœur dans le requêteur), indépendante de
    l'historique glissant : conservée jusqu'à suppression explicite."""

    sql = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["-created_at"]
