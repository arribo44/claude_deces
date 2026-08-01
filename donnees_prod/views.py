import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from core import duckdb_utils
from databrowse import queries as databrowse_queries
from export.queries import export_to_file
from logs.services import log_action


def _format_dates_iso(rows: list) -> list:
    """Affiche les colonnes DATE/TIMESTAMP au format AAAA-MM-JJ (sans heure), plutôt que le
    format localisé français par défaut de Django ("27 février 1970")."""
    for row in rows:
        for key, value in row.items():
            if isinstance(value, datetime.date):
                row[key] = value.strftime("%Y-%m-%d")
    return rows

PAGE_SIZE_CHOICES = [25, 50, 100, 200, 500]
DEFAULT_PAGE_SIZE = 50

EXPORT_WARN_THRESHOLD = 5000
EXPORT_MAX_THRESHOLD = 10000


def _read_connection():
    return duckdb_utils.read_connection(path=settings.DUCKDB_FINALE_PATH)


def _resolve_table(request, tables: list) -> str:
    table = request.GET.get("table") or request.POST.get("table", "")
    if table not in tables:
        table = tables[0]
    return table


@login_required(login_url="login")
def donnees_prod_list(request):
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
        "db_exists": duckdb_utils.db_exists(settings.DUCKDB_FINALE_PATH),
        "tables": [],
        "table": None,
        "columns": [],
        "column_headers": [],
        "filters": {},
        "page": page,
        "page_size": page_size,
        "page_size_choices": PAGE_SIZE_CHOICES,
        "rows": [],
        "total_count": 0,
        "total_pages": 0,
        "export_warn_threshold": EXPORT_WARN_THRESHOLD,
        "export_max_threshold": EXPORT_MAX_THRESHOLD,
        "fichier_values": [],
    }

    with _read_connection() as con:
        if con is not None:
            tables = duckdb_utils.list_tables(con)
            context["tables"] = tables

            if tables:
                table = _resolve_table(request, tables)
                context["table"] = table

                # Colonnes lues dynamiquement depuis le schéma courant de la table
                # sélectionnée : s'adapte automatiquement (ex. table "DECES" quand elle
                # sera créée, colonnes ajoutées ensuite), sans modification de code.
                columns = duckdb_utils.get_columns(con, table_name=table)
                filters = {col: request.GET.get(col, "").strip() for col in columns}

                if "FICHIER" in columns:
                    context["fichier_values"] = [
                        r[0]
                        for r in con.execute(
                            f'SELECT DISTINCT FICHIER FROM {table} WHERE FICHIER IS NOT NULL ORDER BY 1'
                        ).fetchall()
                    ]

                sort_col = request.GET.get("sort", "")
                if sort_col not in columns:
                    sort_col = columns[0] if columns else ""
                sort_dir = request.GET.get("dir", "asc")
                if sort_dir not in ("asc", "desc"):
                    sort_dir = "asc"

                where_sql, params = databrowse_queries.build_where(con, filters, table=table)
                total_count = databrowse_queries.get_total_count(con, where_sql, params, table=table)
                total_pages = max(1, (total_count + page_size - 1) // page_size)
                page = min(page, total_pages)
                rows = databrowse_queries.get_page(
                    con, columns, where_sql, params, page, page_size, sort_col, sort_dir, table=table
                )
                rows = _format_dates_iso(rows)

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

    return render(request, "donnees_prod/list.html", context)


@login_required(login_url="login")
def donnees_prod_export(request):
    if request.method != "POST":
        return redirect("donnees_prod:list")

    redirect_qs = request.POST.copy()
    redirect_qs.pop("csrfmiddlewaretoken", None)
    redirect_url = reverse("donnees_prod:list")
    if redirect_qs:
        redirect_url = f"{redirect_url}?{redirect_qs.urlencode()}"

    with _read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible.")
            return redirect(redirect_url)

        tables = duckdb_utils.list_tables(con)
        if not tables:
            messages.error(request, "Aucune table disponible.")
            return redirect(redirect_url)

        table = _resolve_table(request, tables)
        columns = duckdb_utils.get_columns(con, table_name=table)
        filters = {col: request.POST.get(col, "").strip() for col in columns}
        where_sql, params = databrowse_queries.build_where(con, filters, table=table)
        total_count = databrowse_queries.get_total_count(con, where_sql, params, table=table)

        if total_count == 0:
            messages.warning(request, "Aucun enregistrement à exporter pour ces filtres.")
            return redirect(redirect_url)

        if total_count > EXPORT_MAX_THRESHOLD:
            messages.error(
                request,
                (
                    f"Export refusé : {total_count:,} enregistrement(s) dépassent la limite de "
                    f"{EXPORT_MAX_THRESHOLD:,} autorisée pour un export. Affinez les filtres."
                ).replace(",", " "),
            )
            log_action(
                "export",
                f"Export refusé (Données PROD, table {table}) : {total_count:,} enregistrement(s) "
                f"au-delà de la limite de {EXPORT_MAX_THRESHOLD:,}.".replace(",", " "),
                user=request.user,
            )
            return redirect(redirect_url)

        clause = where_sql[len("WHERE "):] if where_sql else "1=1"

        horodatage = timezone.localtime().strftime("%Y%m%d_%H%M%S")
        filename = f"donnees_prod_{table}_{horodatage}.csv"
        dest_dir = settings.EXPORT_CSV_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename

        try:
            export_to_file(con, clause, params, str(dest_path), "csv", table=table)
        except Exception as exc:
            messages.error(request, f"Échec de l'export : {exc}")
            log_action("export", f"Échec export (Données PROD, table {table}) « {filename} » : {exc}", user=request.user)
        else:
            messages.success(
                request,
                f"Export réussi : {total_count:,} ligne(s) écrite(s) dans {dest_path}".replace(",", " "),
            )
            log_action(
                "export",
                f"Export (Données PROD, table {table}) réussi : « {filename} » — "
                f"{total_count:,} ligne(s).".replace(",", " "),
                user=request.user,
            )

    return redirect(redirect_url)


@login_required(login_url="login")
def donnees_prod_purge(request):
    if request.method != "POST":
        return redirect("donnees_prod:list")

    table = request.POST.get("table", "")
    fichier = request.POST.get("fichier", "").strip()
    redirect_url = f"{reverse('donnees_prod:list')}?table={table}"

    try:
        with duckdb_utils.write_connection(
            path=settings.DUCKDB_FINALE_PATH, lock_path=settings.DUCKDB_FINALE_WRITE_LOCK_PATH
        ) as con:
            tables = duckdb_utils.list_tables(con)
            if table not in tables:
                messages.error(request, "Table invalide.")
                return redirect(redirect_url)

            if fichier:
                columns = duckdb_utils.get_columns(con, table_name=table)
                if "FICHIER" not in columns:
                    messages.error(request, f'La table "{table}" n\'a pas de colonne "FICHIER".')
                    return redirect(redirect_url)

                before = con.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE FICHIER = ?", [fichier]
                ).fetchone()[0]
                con.execute(f"DELETE FROM {table} WHERE FICHIER = ?", [fichier])
                messages.success(
                    request,
                    f"{before:,} ligne(s) supprimée(s) pour l'année « {fichier} » "
                    f"(table {table}).".replace(",", " "),
                )
                log_action(
                    "import",
                    f"Purge (Données PROD, table {table}) : année {fichier}, "
                    f"{before:,} ligne(s).".replace(",", " "),
                    user=request.user,
                )
            else:
                before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                con.execute(f"DELETE FROM {table}")
                messages.success(
                    request,
                    f"Table {table} purgée : {before:,} ligne(s) supprimée(s).".replace(",", " "),
                )
                log_action(
                    "import",
                    f"Purge (Données PROD, table {table}) : intégrale, {before:,} ligne(s).".replace(",", " "),
                    user=request.user,
                )
    except TimeoutError as exc:
        messages.error(request, str(exc))

    return redirect(redirect_url)
