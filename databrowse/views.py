from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from core import duckdb_utils
from export.queries import export_to_file
from logs.services import log_action

from . import queries

PAGE_SIZE_CHOICES = [25, 50, 100, 200, 500]
DEFAULT_PAGE_SIZE = 50

EXPORT_WARN_THRESHOLD = 5000
EXPORT_MAX_THRESHOLD = 10000


@login_required(login_url="login")
def deces_list(request):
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
            # Colonnes lues dynamiquement depuis le schéma DuckDB courant : ceci s'adapte
            # automatiquement aux colonnes ajoutées ou retirées par la partie Préparation
            # (ex. Id_HASH), sans aucune modification de code.
            columns = duckdb_utils.get_columns(con)
            filters = {col: request.GET.get(col, "").strip() for col in columns}

            sort_col = request.GET.get("sort", "")
            if sort_col not in columns:
                sort_col = columns[0] if columns else ""
            sort_dir = request.GET.get("dir", "asc")
            if sort_dir not in ("asc", "desc"):
                sort_dir = "asc"

            where_sql, params = queries.build_where(con, filters)
            total_count = queries.get_total_count(con, where_sql, params)
            total_pages = max(1, (total_count + page_size - 1) // page_size)
            page = min(page, total_pages)
            rows = queries.get_page(con, columns, where_sql, params, page, page_size, sort_col, sort_dir)

            # Querystring courante sans sort/dir/page : base commune pour les liens de tri
            # des en-têtes (chaque clic sur une colonne repart de la page 1).
            base_qs = request.GET.copy()
            for key in ("sort", "dir", "page"):
                base_qs.pop(key, None)
            base_qs_encoded = base_qs.urlencode()

            # Querystring courante sans page (mais avec page_size/tri/filtres) : base pour
            # les liens de navigation (première/précédente/suivante/dernière page).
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
                    "export_warn_threshold": EXPORT_WARN_THRESHOLD,
                    "export_max_threshold": EXPORT_MAX_THRESHOLD,
                }
            )

    return render(request, "databrowse/deces_list.html", context)


@login_required(login_url="login")
def deces_export(request):
    if request.method != "POST":
        return redirect("databrowse:deces_list")

    redirect_qs = request.POST.copy()
    redirect_qs.pop("csrfmiddlewaretoken", None)
    redirect_url = reverse("databrowse:deces_list")
    if redirect_qs:
        redirect_url = f"{redirect_url}?{redirect_qs.urlencode()}"

    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect(redirect_url)

        columns = duckdb_utils.get_columns(con)
        filters = {col: request.POST.get(col, "").strip() for col in columns}
        where_sql, params = queries.build_where(con, filters)
        total_count = queries.get_total_count(con, where_sql, params)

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
                f"Export refusé (Données) : {total_count:,} enregistrement(s) au-delà de la limite de "
                f"{EXPORT_MAX_THRESHOLD:,}.".replace(",", " "),
                user=request.user,
            )
            return redirect(redirect_url)

        # build_where préfixe la clause par "WHERE " (ou renvoie "" sans filtre actif) ;
        # export_to_file attend la clause seule, sans ce préfixe.
        clause = where_sql[len("WHERE "):] if where_sql else "1=1"

        horodatage = timezone.localtime().strftime("%Y%m%d_%H%M%S")
        filename = f"donnees_filtrees_{horodatage}.csv"
        dest_dir = settings.EXPORT_CSV_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename

        try:
            export_to_file(con, clause, params, str(dest_path), "csv")
        except Exception as exc:
            messages.error(request, f"Échec de l'export : {exc}")
            log_action("export", f"Échec export (Données) « {filename} » : {exc}", user=request.user)
        else:
            messages.success(
                request,
                f"Export réussi : {total_count:,} ligne(s) écrite(s) dans {dest_path}".replace(",", " "),
            )
            log_action(
                "export",
                f"Export (Données) réussi : « {filename} » — {total_count:,} ligne(s).".replace(",", " "),
                user=request.user,
            )

    return redirect(redirect_url)
