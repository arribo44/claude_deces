import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from preparation.runner import active_batch, reset_steps

from .models import ImportRun

# Colonnes du fichier source dont dépendent les étapes de préparation.
COLONNES_REQUISES = {
    "nom", "prenoms", "sexe", "age", "date_naissance0", "code_insee_naissance",
    "commune_naissance", "pays_naissance", "date_deces0", "code_insee_deces",
    "fichier_origine", "date_naissance", "date_deces",
}


def _check_parquet(con, path: str):
    """Refuse un fichier inexploitable avant de remplacer les données de pré-PROD."""
    rows = con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [path]).fetchall()
    missing = COLONNES_REQUISES - {r[0] for r in rows}
    if missing:
        raise ValueError(f"colonne(s) manquante(s) dans le fichier : {', '.join(sorted(missing))}.")
    if not con.execute("SELECT COUNT(*) FROM read_parquet(?)", [path]).fetchone()[0]:
        raise ValueError("le fichier ne contient aucune ligne.")


@login_required(login_url="login")
def import_home(request):
    parquet_files = sorted(p.name for p in settings.PARQUET_DIR.glob("*.parquet"))
    runs = ImportRun.objects.all()[:20]
    context = {
        "parquet_files": parquet_files,
        "runs": runs,
        "db_exists": duckdb_utils.db_exists(),
    }
    return render(request, "imports/import_home.html", context)


@login_required(login_url="login")
def import_run(request):
    if request.method != "POST":
        return redirect("imports:import_home")

    filename = request.POST.get("parquet_filename", "")
    parquet_path = settings.PARQUET_DIR / filename

    if not filename or not parquet_path.is_file() or parquet_path.suffix != ".parquet":
        messages.error(request, "Fichier parquet invalide.")
        return redirect("imports:import_home")

    if active_batch() is not None:
        messages.error(request, "Un lot de préparation est en cours : attendez sa fin pour importer.")
        return redirect("imports:import_home")

    run = ImportRun.objects.create(
        parquet_filename=filename,
        target_table=settings.DUCKDB_TABLE_NAME,
        status="running",
        started_at=timezone.now(),
        triggered_by=request.user,
    )

    start = time.monotonic()
    try:
        with duckdb_utils.write_connection() as con:
            _check_parquet(con, str(parquet_path))
            con.execute(
                f'CREATE OR REPLACE TABLE {settings.DUCKDB_TABLE_NAME} AS '
                f'SELECT * FROM read_parquet(?)',
                [str(parquet_path)],
            )
            row_count = con.execute(f"SELECT COUNT(*) FROM {settings.DUCKDB_TABLE_NAME}").fetchone()[0]
    except TimeoutError as exc:
        run.status = "failed"
        run.error_message = str(exc)
        run.finished_at = timezone.now()
        run.duration_seconds = time.monotonic() - start
        run.save()
        messages.error(request, str(exc))
        log_action("import", f"Échec import « {filename} » : {exc}", user=request.user)
        return redirect("imports:import_home")
    except Exception as exc:
        run.status = "failed"
        run.error_message = str(exc)
        run.finished_at = timezone.now()
        run.duration_seconds = time.monotonic() - start
        run.save()
        messages.error(request, f"Échec de l'import : {exc}")
        log_action("import", f"Échec import « {filename} » : {exc}", user=request.user)
        return redirect("imports:import_home")

    run.status = "success"
    run.row_count = row_count
    run.finished_at = timezone.now()
    run.duration_seconds = time.monotonic() - start
    run.save()
    # Données remplacées : toute la chaîne de nettoyage est à rejouer.
    reset_steps()
    messages.info(request, "Toutes les étapes de préparation sont repassées en attente.")
    messages.success(request, f"Import réussi : {row_count:,} lignes chargées dans '{settings.DUCKDB_TABLE_NAME}'.".replace(",", " "))
    log_action(
        "import",
        f"Import réussi : « {filename} » — {row_count:,} ligne(s) chargée(s).".replace(",", " "),
        user=request.user,
    )
    return redirect("imports:import_home")
