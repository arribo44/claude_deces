from django.conf import settings
from django.db import models


class PreparationStep(models.Model):
    """Une instance configurée d'un type d'étape (voir preparation.registry)."""

    STATUS_CHOICES = [
        ("never_run", "Jamais exécuté"),
        ("success", "Succès"),
        ("failed", "Échec"),
    ]

    step_type = models.CharField(max_length=100)
    name = models.CharField(max_length=255)
    order = models.PositiveIntegerField(default=0)
    config = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    last_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="never_run")
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.order}. {self.name}"

    @property
    def is_pending(self) -> bool:
        if not self.is_active:
            return False
        if self.last_status != "success":
            return True
        if self.last_run_at is None:
            return True
        return self.updated_at > self.last_run_at


class PreparationStepRun(models.Model):
    STATUS_CHOICES = [
        ("success", "Succès"),
        ("failed", "Échec"),
    ]

    step = models.ForeignKey(PreparationStep, related_name="runs", on_delete=models.CASCADE)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField()
    duration_seconds = models.FloatField(null=True, blank=True)
    result_summary = models.TextField(blank=True)
    error_message = models.TextField(blank=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.step.name} — {self.status}"


class PreparationBatch(models.Model):
    """Une exécution de "Exécuter tout" (voir preparation/runner.py)."""

    STATUS_CHOICES = [
        ("running", "En cours"),
        ("success", "Succès"),
        ("failed", "Échec"),
    ]

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="running")
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    total_steps = models.PositiveIntegerField(default=0)
    done_steps = models.PositiveIntegerField(default=0)
    current_step = models.CharField(max_length=255, blank=True)
    message = models.TextField(blank=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["status"], condition=models.Q(status="running"), name="uniq_lot_en_cours"
            )
        ]

    def __str__(self):
        return f"Lot du {self.started_at:%d/%m/%Y %H:%M} — {self.status}"
