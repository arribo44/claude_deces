from django.conf import settings
from django.db import models

# Les diagnostics eux-mêmes sont des requêtes SELECT fixes définies dans
# diagnostics/checks.py et exécutées directement sur la base DuckDB de préparation. Seul le
# choix de l'utilisateur de masquer un diagnostic est stocké ici.


class HiddenCheck(models.Model):
    """Diagnostic masqué de la page de liste (et donc non calculé). Réversible : supprimer
    la ligne réaffiche le diagnostic."""

    slug = models.SlugField(max_length=100, unique=True)
    hidden_at = models.DateTimeField(auto_now_add=True)
    hidden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return self.slug


class CheckResult(models.Model):
    """Dernier compteur calculé pour un diagnostic : la page de liste lit ce cache au lieu
    d'exécuter les 30+ requêtes à chaque affichage (≈ 30 s sur 29 M de lignes). Recalculé à
    la demande (bouton « Recalculer »)."""

    slug = models.SlugField(max_length=100, unique=True)
    count = models.BigIntegerField(null=True, blank=True)
    error = models.TextField(blank=True)
    computed_at = models.DateTimeField()
    duration_seconds = models.FloatField(default=0)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return f"{self.slug} = {self.count}"
