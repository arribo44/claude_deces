"""Exécution des étapes de préparation, à l'unité ou en lot.

Le lot ("Exécuter tout") tourne dans un processus séparé (commande "executer_etapes") pour ne
pas dépendre de la requête web : fermer la page ou relancer le navigateur ne l'arrête pas. Ce
processus garde un verrou fichier pendant toute sa durée, ce qui permet de détecter un lot
interrompu (arrêt de la machine, processus tué)."""

import datetime
import fcntl
import subprocess
import sys
import time
import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from .models import PreparationBatch, PreparationStep, PreparationStepRun
from .registry import STEP_REGISTRY

# Délai laissé au processus du lot pour démarrer et prendre son verrou.
DELAI_DEMARRAGE = datetime.timedelta(seconds=60)


class LotDejaEnCours(Exception):
    pass


def run_step(step: PreparationStep, user) -> bool:
    """Exécute une étape, enregistre l'historique, retourne True si succès."""
    handler = STEP_REGISTRY.get(step.step_type)
    started_at = timezone.now()
    start = time.monotonic()

    if handler is None:
        step.last_status = "failed"
        step.last_error = f"Type d'étape inconnu : {step.step_type}"
        step.last_run_at = timezone.now()
        # updated_at exclu volontairement : ne doit pas re-déclencher "en attente".
        step.save(update_fields=["last_status", "last_error", "last_run_at"])
        log_action("preparation", f"Étape « {step.name} » en échec : type d'étape inconnu.", user=user)
        return False

    run_id = str(uuid.uuid4())
    try:
        with duckdb_utils.write_connection() as con:
            summary = handler.apply(con, step.config, run_id)
    except Exception as exc:
        finished_at = timezone.now()
        PreparationStepRun.objects.create(
            step=step,
            status="failed",
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=time.monotonic() - start,
            error_message=str(exc),
            triggered_by=user,
        )
        step.last_status = "failed"
        step.last_error = str(exc)
        step.last_run_at = finished_at
        step.save(update_fields=["last_status", "last_error", "last_run_at"])
        log_action("preparation", f"Étape « {step.name} » en échec : {exc}"[:500], user=user)
        return False

    finished_at = timezone.now()
    PreparationStepRun.objects.create(
        step=step,
        status="success",
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=time.monotonic() - start,
        result_summary=summary,
        triggered_by=user,
    )
    step.last_status = "success"
    step.last_error = ""
    step.last_run_at = finished_at
    # updated_at exclu volontairement : sinon l'étape resterait "en attente" juste après son
    # propre succès, puisque save() avancerait updated_at au-delà de last_run_at.
    step.save(update_fields=["last_status", "last_error", "last_run_at"])
    log_action("preparation", f"Étape « {step.name} » exécutée : {summary}"[:500], user=user, run_id=run_id)
    return True


def reset_steps() -> int:
    """Remet toutes les étapes à "jamais exécuté" : à appeler après un import, qui remplace
    les données de pré-PROD et impose donc de rejouer toute la chaîne."""
    return PreparationStep.objects.update(last_status="never_run", last_error="")


def _lock_path():
    return settings.DUCKDB_PREP_PATH.with_name(".lot_preparation.lock")


def _lock_is_held() -> bool:
    path = _lock_path()
    if not path.exists():
        return False
    with open(path, "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def active_batch():
    """Lot en cours, ou None. Un lot "en cours" dont le processus a disparu est marqué en
    échec : les étapes non jouées restent en attente et peuvent être relancées."""
    batch = PreparationBatch.objects.filter(status="running").first()
    if batch is None or _lock_is_held():
        return batch
    if timezone.now() - batch.started_at < DELAI_DEMARRAGE:
        return batch
    # Mise à jour conditionnelle : le lot a pu se terminer entre-temps.
    PreparationBatch.objects.filter(pk=batch.pk, status="running").update(
        status="failed", finished_at=timezone.now(), message="Lot interrompu avant la fin."
    )
    return None


def create_batch(user) -> PreparationBatch:
    if active_batch() is not None:
        raise LotDejaEnCours()
    total = sum(1 for s in PreparationStep.objects.all() if s.is_pending)
    try:
        # La contrainte d'unicité sur "running" départage deux clics simultanés.
        with transaction.atomic():
            batch = PreparationBatch.objects.create(total_steps=total, triggered_by=user)
    except IntegrityError:
        raise LotDejaEnCours()
    log_action("batch", f"Lancement du batch de préparation : {total} étape(s) en attente.", user=user)
    return batch


def start_batch(user) -> PreparationBatch:
    """Crée un lot et le lance dans un processus détaché."""
    batch = create_batch(user)
    log_path = _lock_path().with_name("lot_preparation.log")
    try:
        with open(log_path, "a") as output:
            subprocess.Popen(
                [sys.executable, str(settings.BASE_DIR / "manage.py"), "executer_etapes", "--lot", str(batch.pk)],
                cwd=settings.BASE_DIR,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        _finish(batch, "failed", f"Lancement impossible : {exc}")
        raise
    return batch


def run_batch(batch: PreparationBatch) -> bool:
    """Exécute, dans l'ordre, les étapes en attente ; s'arrête au premier échec."""
    path = _lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            for step in [s for s in PreparationStep.objects.all() if s.is_pending]:
                batch.current_step = step.name
                batch.save(update_fields=["current_step"])
                if not run_step(step, batch.triggered_by):
                    _finish(batch, "failed", f"Arrêt sur « {step.name} » : {step.last_error}")
                    return False
                batch.done_steps += 1
                batch.save(update_fields=["done_steps"])
        except BaseException as exc:
            _finish(batch, "failed", f"Lot interrompu : {exc or type(exc).__name__}")
            raise
        _finish(batch, "success", f"{batch.done_steps} étape(s) exécutée(s).")
        return True


def _finish(batch, status, message):
    batch.status = status
    batch.message = message
    batch.current_step = ""
    batch.finished_at = timezone.now()
    batch.save()
    log_action("batch", f"Fin du batch de préparation : {message}"[:500], user=batch.triggered_by)
