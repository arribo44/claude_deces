from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
import time

from django.db.models import Max
from django.shortcuts import redirect, render
from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone
from django.views.decorators.http import require_POST

from core import duckdb_utils
from databrowse import queries as databrowse_queries
from export.queries import export_to_file
from logs.services import log_action

from .checks import CHECKS, CHECKS_BY_SLUG, GROUP_ORDER, check_source_sql
from .models import CheckResult, HiddenCheck

PAGE_SIZE_CHOICES = [25, 50, 100, 200, 500]
DEFAULT_PAGE_SIZE = 50


def _table_name():
    from django.conf import settings

    return settings.DUCKDB_TABLE_NAME


def _compute_and_store(con, check) -> CheckResult:
    """Exécute le diagnostic et enregistre son compteur dans le cache (CheckResult). Une
    requête en échec est mémorisée avec son message plutôt que de bloquer le recalcul."""
    count, error = None, ""
    start = time.monotonic()
    try:
        count = con.execute(
            f'SELECT COUNT(*) FROM {_table_name()} WHERE {check["where_sql"]}'
        ).fetchone()[0]
    except Exception as exc:
        error = str(exc)
    result, _ = CheckResult.objects.update_or_create(
        slug=check["slug"],
        defaults={
            "count": count,
            "error": error,
            "computed_at": timezone.now(),
            "duration_seconds": time.monotonic() - start,
        },
    )
    return result


def _last_preparation_run():
    """Date de la dernière étape de préparation réussie : un compteur calculé avant est
    signalé comme périmé (les données ont pu changer depuis)."""
    from preparation.models import PreparationStepRun

    return PreparationStepRun.objects.filter(status="success").aggregate(m=Max("finished_at"))["m"]


@login_required(login_url="login")
def check_list(request):
    hidden_slugs = set(HiddenCheck.objects.values_list("slug", flat=True))
    visible = [c for c in CHECKS if c["slug"] not in hidden_slugs]
    hidden = [c for c in CHECKS if c["slug"] in hidden_slugs]
    results = {r.slug: r for r in CheckResult.objects.all()}
    last_run = _last_preparation_run()

    checks = []
    for check in visible:
        result = results.get(check["slug"])
        checks.append(
            {
                **check,
                "result": result,
                "stale": bool(result and last_run and result.computed_at < last_run),
            }
        )

    computed = [c["result"] for c in checks if c["result"]]
    groups = [
        {"name": name, "checks": [c for c in checks if c["group"] == name]}
        for name in GROUP_ORDER
    ]
    context = {
        "db_exists": duckdb_utils.db_exists(),
        "groups": [g for g in groups if g["checks"]],
        "hidden_checks": hidden,
        "last_run": last_run,
        "oldest_computed": min((r.computed_at for r in computed), default=None),
        "missing_count": sum(1 for c in checks if not c["result"]),
        "stale_count": sum(1 for c in checks if c["stale"]),
    }
    return render(request, "diagnostics/check_list.html", context)


@login_required(login_url="login")
@require_POST
def check_recompute_all(request):
    hidden_slugs = set(HiddenCheck.objects.values_list("slug", flat=True))
    visible = [c for c in CHECKS if c["slug"] not in hidden_slugs]
    start = time.monotonic()
    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune base de préparation : rien à calculer.")
            return redirect("diagnostics:check_list")
        results = [_compute_and_store(con, check) for check in visible]
    duration = time.monotonic() - start
    errors = sum(1 for r in results if r.error)
    log_action(
        "diagnostic",
        f"{len(results)} diagnostic(s) recalculé(s) en {duration:.0f} s"
        + (f", {errors} en erreur" if errors else "") + ".",
        user=request.user,
    )
    (messages.warning if errors else messages.success)(
        request,
        f"{len(results)} diagnostic(s) recalculé(s) en {duration:.0f} s"
        + (f" — {errors} en erreur." if errors else "."),
    )
    return redirect("diagnostics:check_list")


@login_required(login_url="login")
@require_POST
def check_recompute(request, slug):
    check = CHECKS_BY_SLUG.get(slug)
    if check is None:
        raise Http404("Diagnostic inconnu.")
    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune base de préparation : rien à calculer.")
            return redirect("diagnostics:check_list")
        result = _compute_and_store(con, check)
    if result.error:
        messages.error(request, f"Diagnostic « {check['label']} » en erreur : {result.error}")
    else:
        messages.success(
            request,
            f"Diagnostic « {check['label']} » recalculé : {result.count} ligne(s) "
            f"({result.duration_seconds:.1f} s).",
        )
    return redirect("diagnostics:check_list")


@login_required(login_url="login")
@require_POST
def check_hide(request, slug):
    check = CHECKS_BY_SLUG.get(slug)
    if check is None:
        raise Http404("Diagnostic inconnu.")
    HiddenCheck.objects.get_or_create(slug=slug, defaults={"hidden_by": request.user})
    log_action("diagnostic", f"Diagnostic « {check['label']} » masqué.", user=request.user)
    messages.success(
        request,
        f"Diagnostic « {check['label']} » supprimé de la liste. Il reste réaffichable "
        "depuis « Diagnostics masqués » en bas de page.",
    )
    return redirect("diagnostics:check_list")


@login_required(login_url="login")
@require_POST
def check_restore(request, slug):
    check = CHECKS_BY_SLUG.get(slug)
    if check is None:
        raise Http404("Diagnostic inconnu.")
    HiddenCheck.objects.filter(slug=slug).delete()
    log_action("diagnostic", f"Diagnostic « {check['label']} » réaffiché.", user=request.user)
    messages.success(request, f"Diagnostic « {check['label']} » réaffiché.")
    return redirect("diagnostics:check_list")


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
            base_columns = duckdb_utils.get_columns(con)
            filters = {col: request.GET.get(col, "").strip() for col in base_columns}
            # Colonnes calculées propres au diagnostic (ex. "suggestion"), affichées en tête.
            extra_names = [name for name, _expr in check.get("extra_columns") or []]
            columns = extra_names + base_columns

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
                con, columns, where_sql, params, page, page_size, sort_col, sort_dir,
                table=check_source_sql(check),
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

        # Slug (et non libellé) : un libellé peut contenir "/" (ex. "Distance
        # naissance/décès manquante"), qui ferait écrire dans un sous-dossier inexistant.
        filename = f'anomalies_{check["slug"]}.csv'
        dest_dir = settings.EXPORT_CSV_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename

        try:
            export_to_file(
                con, check["where_sql"], [], str(dest_path), "csv", table=check_source_sql(check)
            )
        except Exception as exc:
            messages.error(request, f"Échec de l'export : {exc}")
            log_action("export", f"Échec export diagnostic « {check['label']} » : {exc}", user=request.user)
        else:
            open_url = reverse("export:csv_open", args=[filename])
            view_url = reverse("export:csv_view", args=[filename])
            back_url = reverse("diagnostics:check_detail", args=[slug])
            messages.success(
                request,
                format_html(
                    'Export réussi : {} ligne(s) écrite(s) dans {} '
                    '<form method="post" action="{}" class="d-inline ml-2">'
                    '<input type="hidden" name="csrfmiddlewaretoken" value="{}">'
                    '<input type="hidden" name="next" value="{}">'
                    '<button type="submit" class="btn btn-sm btn-light" title="Ouvrir dans le logiciel associé (LibreOffice Calc…)">'
                    '<i class="fas fa-external-link-alt"></i> Ouvrir</button></form>'
                    '<a href="{}?back={}" class="btn btn-sm btn-light ml-1" title="Aperçu dans le navigateur">'
                    '<i class="fas fa-eye"></i> Aperçu</a>',
                    f"{row_count:,}".replace(",", " "),
                    dest_path,
                    open_url,
                    get_token(request),
                    back_url,
                    view_url,
                    back_url,
                ),
            )
            log_action(
                "export",
                f"Export diagnostic réussi : « {check['label']} » — {row_count:,} ligne(s).".replace(",", " "),
                user=request.user,
            )

    return redirect("diagnostics:check_detail", slug=slug)
