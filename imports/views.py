import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from .models import ImportRun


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
    messages.success(request, f"Import réussi : {row_count:,} lignes chargées dans '{settings.DUCKDB_TABLE_NAME}'.".replace(",", " "))
    log_action(
        "import",
        f"Import réussi : « {filename} » — {row_count:,} ligne(s) chargée(s).".replace(",", " "),
        user=request.user,
    )
    return redirect("imports:import_home")
