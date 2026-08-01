from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from core import duckdb_utils

from . import geonames
from .models import HISTORY_LIMIT, FavoriteQuery, QueryHistoryEntry

QUERY_ROW_LIMIT = 500


def _read_connection():
    return duckdb_utils.read_connection(path=settings.DUCKDB_GEONAMES_PATH)


def _write_connection():
    return duckdb_utils.write_connection(
        path=settings.DUCKDB_GEONAMES_PATH, lock_path=settings.DUCKDB_GEONAMES_WRITE_LOCK_PATH
    )


@login_required(login_url="login")
def referentiel_home(request):
    with _read_connection() as con:
        total_count = geonames.total_count(con) if con is not None else 0
        counts = geonames.country_counts(con) if con is not None else []

    context = {
        "available_files": geonames.available_import_files(),
        "total_count": total_count,
        "country_counts": counts,
    }
    return render(request, "referentiel/home.html", context)


@login_required(login_url="login")
def referentiel_import(request):
    if request.method != "POST":
        return redirect("referentiel:home")

    filename = request.POST.get("csv_filename", "")
    csv_path = settings.REFERENTIEL_DIR / filename

    if not filename or filename not in geonames.available_import_files() or not csv_path.is_file():
        messages.error(request, "Fichier CSV invalide.")
        return redirect("referentiel:home")

    try:
        with _write_connection() as con:
            added = geonames.import_csv(con, str(csv_path))
    except TimeoutError as exc:
        messages.error(request, str(exc))
    except Exception as exc:
        messages.error(request, f"Échec de l'import : {exc}")
    else:
        messages.success(request, f"Import réussi : {added:,} ligne(s) ajoutée(s) depuis « {filename} ».".replace(",", " "))

    return redirect("referentiel:home")


@login_required(login_url="login")
def referentiel_purge_country(request):
    if request.method != "POST":
        return redirect("referentiel:home")

    country_code = request.POST.get("country_code", "").strip()
    if not country_code:
        messages.error(request, "Code pays manquant.")
        return redirect("referentiel:home")

    try:
        with _write_connection() as con:
            removed = geonames.purge_country(con, country_code)
    except TimeoutError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{removed:,} enregistrement(s) supprimé(s) pour « {country_code} ».".replace(",", " "))

    return redirect("referentiel:home")


@login_required(login_url="login")
def referentiel_purge_all(request):
    if request.method != "POST":
        return redirect("referentiel:home")

    try:
        with _write_connection() as con:
            removed = geonames.purge_all(con)
    except TimeoutError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Table purgée : {removed:,} enregistrement(s) supprimé(s).".replace(",", " "))

    return redirect("referentiel:home")


@login_required(login_url="login")
def referentiel_query(request):
    sql = request.POST.get("sql", "") if request.method == "POST" else request.GET.get("sql", "")
    columns = []
    rows = []
    row_count = None
    error = None

    if request.method == "POST" and sql.strip():
        with _read_connection() as con:
            if con is None:
                error = "Aucune donnée : importez d'abord un fichier CSV."
            else:
                try:
                    result = con.execute(sql)
                    fetched = result.fetchmany(QUERY_ROW_LIMIT)
                    columns = [d[0] for d in result.description] if result.description else []
                    rows = fetched
                    row_count = len(rows)
                except Exception as exc:
                    error = str(exc)

        QueryHistoryEntry.objects.create(sql=sql, triggered_by=request.user)
        stale_ids = QueryHistoryEntry.objects.order_by("-executed_at").values_list("pk", flat=True)[HISTORY_LIMIT:]
        QueryHistoryEntry.objects.filter(pk__in=list(stale_ids)).delete()

    favorite_sqls = set(FavoriteQuery.objects.values_list("sql", flat=True))
    history = [
        {"sql": h.sql, "executed_at": h.executed_at, "is_favorite": h.sql in favorite_sqls}
        for h in QueryHistoryEntry.objects.all()[:HISTORY_LIMIT]
    ]
    favorites = FavoriteQuery.objects.all()

    context = {
        "sql": sql,
        "columns": columns,
        "rows": rows,
        "row_count": row_count,
        "row_limit": QUERY_ROW_LIMIT,
        "error": error,
        "history": history,
        "favorites": favorites,
    }
    return render(request, "referentiel/query.html", context)


@login_required(login_url="login")
def referentiel_favorite_toggle(request):
    if request.method != "POST":
        return redirect("referentiel:query")

    sql = request.POST.get("sql", "")
    if sql.strip():
        existing = FavoriteQuery.objects.filter(sql=sql).first()
        if existing:
            existing.delete()
        else:
            FavoriteQuery.objects.create(sql=sql, triggered_by=request.user)

    # Redirige en GET avec le sql en query string : réaffiche la requête dans la zone de
    # texte sans la ré-exécuter (pas de nouvelle entrée d'historique pour un simple clic
    # sur le cœur).
    url = reverse("referentiel:query")
    if sql.strip():
        url = f"{url}?{urlencode({'sql': sql})}"
    return redirect(url)
