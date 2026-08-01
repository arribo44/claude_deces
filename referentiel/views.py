from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from core import duckdb_utils

from . import communes, geonames
from .models import HISTORY_LIMIT, FavoriteQuery, QueryHistoryEntry

QUERY_ROW_LIMIT = 500
PAGE_SIZE_CHOICES = [25, 50, 100, 200, 500]
DEFAULT_PAGE_SIZE = 50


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
def referentiel_communes(request):
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1

    try:
        page_size = int(request.GET.get("page_size", DEFAULT_PAGE_SIZE))
    except ValueError:
        page_size = DEFAULT_PAGE_SIZE
    if page_size not in PAGE_SIZE_CHOICES:
        page_size = DEFAULT_PAGE_SIZE

    context = {
        "csv_exists": communes.csv_exists(),
        "columns": [],
        "column_headers": [],
        "filters": {},
        "page": page,
        "page_size": page_size,
        "page_size_choices": PAGE_SIZE_CHOICES,
        "rows": [],
        "total_count": 0,
        "total_pages": 0,
    }

    if communes.csv_exists():
        con = communes.connect()
        columns = communes.get_columns(con)
        filters = {col: request.GET.get(col, "").strip() for col in columns}

        sort_col = request.GET.get("sort", "")
        if sort_col not in columns:
            sort_col = columns[0] if columns else ""
        sort_dir = request.GET.get("dir", "asc")
        if sort_dir not in ("asc", "desc"):
            sort_dir = "asc"

        where_sql, params = communes.build_where(con, filters)
        total_count = communes.get_total_count(con, where_sql, params)
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        page = min(page, total_pages)
        rows = communes.get_page(con, columns, where_sql, params, page, page_size, sort_col, sort_dir)

        base_qs = request.GET.copy()
        for key in ("sort", "dir", "page"):
            base_qs.pop(key, None)
        base_qs_encoded = base_qs.urlencode()

        nav_qs = request.GET.copy()
        nav_qs.pop("page", None)
        nav_qs_encoded = nav_qs.urlencode()

        column_headers = []
        for col in columns:
            is_active = col == sort_col
            if is_active:
                next_dir = "desc" if sort_dir == "asc" else "asc"
                icon = "fa-sort-up" if sort_dir == "asc" else "fa-sort-down"
            else:
                next_dir = "asc"
                icon = "fa-sort"
            sep = "&" if base_qs_encoded else ""
            url = f"?{base_qs_encoded}{sep}sort={col}&dir={next_dir}"
            column_headers.append({"name": col, "url": url, "icon": icon, "active": is_active})

        context.update(
            {
                "columns": columns,
                "column_headers": column_headers,
                "filters": filters,
                "page": page,
                "page_size": page_size,
                "rows": rows,
                "total_count": total_count,
                "total_pages": total_pages,
                "has_prev": page > 1,
                "has_next": page < total_pages,
                "nav_qs": nav_qs_encoded,
            }
        )
        con.close()

    return render(request, "referentiel/communes.html", context)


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
