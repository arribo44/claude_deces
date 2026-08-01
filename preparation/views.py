import time
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from .forms import StepMetaForm
from .models import PreparationStep, PreparationStepRun
from .registry import CATEGORIES, STEP_REGISTRY, get_handler, registry_choices


@login_required(login_url="login")
def step_list(request):
    categorie = request.GET.get("categorie", "")
    steps = PreparationStep.objects.all()
    if categorie:
        steps = [s for s in steps if STEP_REGISTRY.get(s.step_type) and STEP_REGISTRY[s.step_type].category == categorie]

    # Pour les étapes dont le formulaire de configuration a de vrais champs (ex. l'année à
    # traiter pour "Table PROD des PRENOMS"), on les affiche en ligne à côté du bouton
    # "Exécuter" plutôt que d'imposer un aller-retour par "Configurer" : voir step_run, qui
    # applique ces champs à la volée avant de lancer l'étape.
    run_forms = {}
    with duckdb_utils.read_connection() as con:
        if con is not None:
            for step in steps:
                handler = STEP_REGISTRY.get(step.step_type)
                if handler is None:
                    continue
                form = handler.build_form(con, initial=step.config)
                if form.fields:
                    run_forms[step.pk] = form

    context = {
        "steps": steps,
        "db_exists": duckdb_utils.db_exists(),
        "categories": CATEGORIES,
        "categorie_active": categorie,
        "run_forms": run_forms,
    }
    return render(request, "preparation/step_list.html", context)


@login_required(login_url="login")
def step_create(request):
    step_type = request.GET.get("step_type") or request.POST.get("step_type")
    step_types = registry_choices()

    if not step_type:
        return render(request, "preparation/step_form.html", {"step_types": step_types})

    if step_type not in STEP_REGISTRY:
        messages.error(request, "Type d'étape inconnu.")
        return redirect("preparation:step_list")

    handler = get_handler(step_type)

    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect("preparation:step_list")

        if request.method == "POST":
            meta_form = StepMetaForm(request.POST)
            config_form = handler.build_form(con, data=request.POST)
            if meta_form.is_valid() and config_form.is_valid():
                try:
                    config = handler.clean_config(con, config_form)
                except Exception as exc:
                    messages.error(request, str(exc))
                else:
                    PreparationStep.objects.create(
                        step_type=step_type,
                        name=meta_form.cleaned_data["name"],
                        order=meta_form.cleaned_data["order"],
                        is_active=meta_form.cleaned_data["is_active"],
                        config=config,
                    )
                    messages.success(request, "Étape créée.")
                    return redirect("preparation:step_list")
        else:
            next_order = (PreparationStep.objects.count() + 1) * 10
            meta_form = StepMetaForm(initial={"name": handler.label, "order": next_order, "is_active": True})
            config_form = handler.build_form(con)

    context = {
        "step_types": step_types,
        "selected_step_type": step_type,
        "handler": handler,
        "meta_form": meta_form,
        "config_form": config_form,
    }
    return render(request, "preparation/step_form.html", context)


@login_required(login_url="login")
def step_edit_config(request, pk):
    step = get_object_or_404(PreparationStep, pk=pk)
    handler = STEP_REGISTRY.get(step.step_type)
    if handler is None:
        messages.error(request, "Type d'étape inconnu.")
        return redirect("preparation:step_list")

    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect("preparation:step_list")

        if request.method == "POST":
            config_form = handler.build_form(con, data=request.POST)
            if config_form.is_valid():
                try:
                    config = handler.clean_config(con, config_form)
                except Exception as exc:
                    messages.error(request, str(exc))
                else:
                    step.config = config
                    # Contrairement à step_edit_order, on laisse ici updated_at avancer : changer
                    # la configuration change potentiellement le résultat de l'étape, qui doit
                    # donc repasser "en attente" pour inciter à la ré-exécuter.
                    step.save()
                    messages.success(request, f"Configuration de « {step.name} » mise à jour.")
                    return redirect("preparation:step_list")
        else:
            config_form = handler.build_form(con, initial=step.config)

    context = {
        "step": step,
        "handler": handler,
        "config_form": config_form,
    }
    return render(request, "preparation/step_edit_config.html", context)


@login_required(login_url="login")
def step_renumber(request):
    if request.method != "POST":
        return redirect("preparation:step_list")

    steps = list(PreparationStep.objects.all())
    for index, step in enumerate(steps, start=1):
        new_order = index * 10
        if step.order != new_order:
            step.order = new_order
            # update_fields limité à "order" : ne doit pas avancer updated_at (voir
            # step_edit_order ci-dessous pour la même remarque).
            step.save(update_fields=["order"])

    messages.success(request, f"{len(steps)} étape(s) renumérotée(s) de 10 en 10.")
    return redirect("preparation:step_list")


@login_required(login_url="login")
def step_edit_order(request, pk):
    if request.method != "POST":
        return redirect("preparation:step_list")

    step = get_object_or_404(PreparationStep, pk=pk)
    try:
        new_order = int(request.POST.get("order", ""))
    except (TypeError, ValueError):
        messages.error(request, "Numéro d'ordre invalide.")
        return redirect("preparation:step_list")

    if new_order < 0:
        messages.error(request, "Le numéro d'ordre doit être positif.")
        return redirect("preparation:step_list")

    step.order = new_order
    # update_fields limité à "order" : ne doit pas avancer updated_at (sinon l'étape
    # repasserait "en attente" alors que seul son rang d'exécution a changé).
    step.save(update_fields=["order"])
    messages.success(request, f"Ordre de « {step.name} » mis à jour : {new_order}.")
    return redirect("preparation:step_list")


def _step_list_url(categorie: str) -> str:
    """Reconstruit l'URL de la liste des étapes en conservant le filtre de catégorie actif
    ("Jour", "Nom / Prénom", etc.), pour que l'utilisateur reste sur le même onglet après
    avoir déclenché une étape."""
    url = reverse("preparation:step_list")
    return f"{url}?categorie={categorie}" if categorie else url


@login_required(login_url="login")
def step_run(request, pk):
    categorie = request.POST.get("categorie", "")
    if request.method != "POST":
        return redirect(_step_list_url(categorie))
    step = get_object_or_404(PreparationStep, pk=pk)
    handler = STEP_REGISTRY.get(step.step_type)

    if handler is not None:
        with duckdb_utils.read_connection() as con:
            if con is not None:
                # Si l'étape a un formulaire de configuration avec de vrais champs (ex.
                # l'année pour "Table PROD des PRENOMS"), la valeur saisie juste avant de
                # cliquer "Exécuter" met à jour la configuration stockée, sans passer par
                # la page "Configurer" séparée.
                run_form = handler.build_form(con, data=request.POST)
                if run_form.fields:
                    if not run_form.is_valid():
                        messages.error(request, "Paramètres invalides pour cette exécution.")
                        return redirect(_step_list_url(categorie))
                    try:
                        step.config = handler.clean_config(con, run_form)
                    except Exception as exc:
                        messages.error(request, str(exc))
                        return redirect(_step_list_url(categorie))
                    step.save(update_fields=["config"])

    _run_step(step, request.user)
    return redirect(_step_list_url(categorie))


@login_required(login_url="login")
def step_run_all(request):
    categorie = request.POST.get("categorie", "")
    if request.method != "POST":
        return redirect(_step_list_url(categorie))
    pending = [s for s in PreparationStep.objects.all() if s.is_pending]
    if not pending:
        messages.info(request, "Aucune étape en attente.")
        return redirect(_step_list_url(categorie))

    log_action(
        "batch",
        f"Lancement du batch de préparation : {len(pending)} étape(s) en attente.",
        user=request.user,
    )
    for step in pending:
        if not _run_step(step, request.user):
            break
    return redirect(_step_list_url(categorie))


def _run_step(step: PreparationStep, user) -> bool:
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
        log_action("preparation", f"Étape « {step.name} » en échec : {exc}", user=user)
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
    log_action("preparation", f"Étape « {step.name} » exécutée : {summary}", user=user, run_id=run_id)
    return True
