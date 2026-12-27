from django.conf import settings
from django.db import models

DECISION_CHOICES = [
    ("accepte", "Acceptée"),
    ("refuse", "Refusée"),
]


class PrenomDecision(models.Model):
    """Décision de l'utilisateur pour un prénom suspect, valable pour toutes ses occurrences
    (même sexe). Conservée d'une analyse ou d'un import à l'autre : un prénom déjà tranché
    n'est plus reproposé."""

    sexe = models.CharField(max_length=1)
    prenom = models.CharField(max_length=100)
    decision = models.CharField(max_length=10, choices=DECISION_CHOICES)
    # Prénom retenu si acceptée : la suggestion, ou une autre correction saisie.
    correction = models.CharField(max_length=100, blank=True)
    suggestion = models.CharField(max_length=100, blank=True)
    confiance = models.PositiveSmallIntegerField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    decided_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sexe", "prenom"], name="uniq_prenom_decision")
        ]
        ordering = ["-decided_at"]

    def __str__(self):
        return f"{self.sexe} {self.prenom} : {self.decision} {self.correction}"


class PrenomDecisionLigne(models.Model):
    """Exception pour une ligne précise (Id_HASH) : prime sur la décision du prénom et sur
    la correction automatique. Un même Id_HASH peut désigner plusieurs lignes (doublons
    d'une même personne) : la décision s'applique alors à toutes."""

    id_hash = models.CharField(max_length=128)
    sexe = models.CharField(max_length=1)
    prenom = models.CharField(max_length=100)
    decision = models.CharField(max_length=10, choices=DECISION_CHOICES)
    correction = models.CharField(max_length=100, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    decided_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["id_hash", "sexe", "prenom"], name="uniq_prenom_decision_ligne"
            )
        ]
        ordering = ["-decided_at"]

    def __str__(self):
        return f"{self.id_hash} {self.prenom} : {self.decision} {self.correction}"
