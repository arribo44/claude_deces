from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render

from core import duckdb_utils
from databrowse import queries as databrowse_queries
from export.queries import export_to_file
from logs.services import log_action

from .checks import CHECKS, CHECKS_BY_SLUG

PAGE_SIZE_CHOICES = [25, 50, 100, 200, 500]
DEFAULT_PAGE_SIZE = 50


def _table_name():
    from django.conf import settings

    return settings.DUCKDB_TABLE_NAME


@login_required(login_url="login")
def check_list(request):
    checks = []
    with duckdb_utils.read_connection() as con:
        for check in CHECKS:
            count = None
            if con is not None:
                count = con.execute(
                    f'SELECT COUNT(*) FROM {_table_name()} WHERE {check["where_sql"]}'
                ).fetchone()[0]
            checks.append({**check, "count": count})

    context = {"db_exists": duckdb_utils.db_exists(), "checks": checks}
    return render(request, "diagnostics/check_list.html", context)


@login_required(login_url="login")
def check_detail(request, slug):
    check = CHECKS_BY_SLUG.get(slug)
    if check is None:
        raise Http404("Diagnostic inconnu.")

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
        "db_exists": duckdb_utils.db_exists(),
        "check": check,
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

    with duckdb_utils.read_connection() as con:
        if con is not None:
            columns = duckdb_utils.get_columns(con)
            filters = {col: request.GET.get(col, "").strip() for col in columns}

            # Le diagnostic fixe une condition de base ; les filtres saisis par l'utilisateur
            # (même moteur que la page "Données", jokers % et ? compris) s'y ajoutent en ET.
            filter_where_sql, filter_params = databrowse_queries.build_where(con, filters)
            filter_condition = filter_where_sql[len("WHERE ") :] if filter_where_sql else ""
            if filter_condition:
                where_sql = f'WHERE ({check["where_sql"]}) AND ({filter_condition})'
                params = filter_params
            else:
                where_sql = f'WHERE {check["where_sql"]}'
                params = []

            sort_col = request.GET.get("sort", "")
            if sort_col not in columns:
                sort_col = columns[0] if columns else ""
            sort_dir = request.GET.get("dir", "asc")
            if sort_dir not in ("asc", "desc"):
                sort_dir = "asc"

            total_count = databrowse_queries.get_total_count(con, where_sql, params)
            total_pages = max(1, (total_count + page_size - 1) // page_size)
            page = min(page, total_pages)
            rows = databrowse_queries.get_page(
                con, columns, where_sql, params, page, page_size, sort_col, sort_dir
            )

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

    return render(request, "diagnostics/check_detail.html", context)


@login_required(login_url="login")
def check_export(request, slug):
    if request.method != "POST":
        return redirect("diagnostics:check_detail", slug=slug)

    check = CHECKS_BY_SLUG.get(slug)
    if check is None:
        raise Http404("Diagnostic inconnu.")

    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect("diagnostics:check_detail", slug=slug)

        row_count = con.execute(
            f'SELECT COUNT(*) FROM {_table_name()} WHERE {check["where_sql"]}'
        ).fetchone()[0]

        if row_count == 0:
            messages.warning(request, "Aucun enregistrement à exporter pour ce diagnostic.")
            return redirect("diagnostics:check_detail", slug=slug)

        filename = f'anomalies_{check["label"].replace(" ", "_")}.csv'
        dest_dir = settings.EXPORT_CSV_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename

        try:
            export_to_file(con, check["where_sql"], [], str(dest_path), "csv")
        except Exception as exc:
            messages.error(request, f"Échec de l'export : {exc}")
            log_action("export", f"Échec export diagnostic « {check['label']} » : {exc}", user=request.user)
        else:
            messages.success(
                request,
                f"Export réussi : {row_count:,} ligne(s) écrite(s) dans {dest_path}".replace(",", " "),
            )
            log_action(
                "export",
                f"Export diagnostic réussi : « {check['label']} » — {row_count:,} ligne(s).".replace(",", " "),
                user=request.user,
            )

    return redirect("diagnostics:check_detail", slug=slug)
