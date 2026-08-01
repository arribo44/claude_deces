import datetime
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core import duckdb_utils

from .models import ActionLog

SORT_FIELDS = {
    "date": "created_at",
    "heure": "created_at",
    "libelle": "label",
}


@login_required(login_url="login")
def log_list(request):
    date_filter = request.GET.get("date", "").strip()
    heure_filter = request.GET.get("heure", "").strip()
    label_filter = request.GET.get("libelle", "").strip()

    sort = request.GET.get("sort", "date")
    if sort not in SORT_FIELDS:
        sort = "date"
    direction = request.GET.get("dir", "desc")
    if direction not in ("asc", "desc"):
        direction = "desc"

    qs = ActionLog.objects.all()

    if date_filter:
        try:
            parsed_date = datetime.datetime.strptime(date_filter, "%Y-%m-%d").date()
        except ValueError:
            parsed_date = None
        if parsed_date:
            qs = qs.filter(created_at__date=parsed_date)

    order_field = SORT_FIELDS[sort]
    if direction == "desc":
        order_field = f"-{order_field}"
    qs = qs.order_by(order_field)

    # "Heure" n'est pas un champ propre (dérivé de created_at) : filtré côté Python après
    # extraction de l'heure locale. Volume attendu modeste (journal purgeable), donc pas
    # besoin d'un filtrage SQL dédié.
    entries = []
    for entry in qs:
        local_dt = timezone.localtime(entry.created_at)
        heure_str = local_dt.strftime("%H:%M:%S")
        if heure_filter and heure_filter not in heure_str:
            continue
        if label_filter and label_filter.lower() not in entry.label.lower():
            continue
        entries.append(
            {
                "pk": entry.pk,
                "date": local_dt.strftime("%d/%m/%Y"),
                "heure": heure_str,
                "label": entry.label,
                "category": entry.get_category_display(),
                "run_id": entry.run_id,
            }
        )

    base_qs = request.GET.copy()
    for key in ("sort", "dir"):
        base_qs.pop(key, None)
    base_qs_encoded = base_qs.urlencode()

    columns = [
        {"key": "date", "label": "Date"},
        {"key": "heure", "label": "Heure"},
        {"key": "libelle", "label": "Libellé"},
    ]
    column_headers = []
    for col in columns:
        is_active = col["key"] == sort
        if is_active:
            next_dir = "desc" if direction == "asc" else "asc"
            icon = "fa-sort-up" if direction == "asc" else "fa-sort-down"
        else:
            next_dir = "asc"
            icon = "fa-sort"
        sep = "&" if base_qs_encoded else ""
        url = f"?{base_qs_encoded}{sep}sort={col['key']}&dir={next_dir}"
        column_headers.append(
            {"key": col["key"], "label": col["label"], "icon": icon, "active": is_active, "url": url}
        )

    context = {
        "entries": entries,
        "total_count": len(entries),
        "column_headers": column_headers,
        "date_filter": date_filter,
        "heure_filter": heure_filter,
        "label_filter": label_filter,
        "sort": sort,
        "dir": direction,
    }
    return render(request, "logs/log_list.html", context)


@login_required(login_url="login")
def log_detail(request, pk):
    entry = get_object_or_404(ActionLog, pk=pk)

    context = {
        "entry": entry,
        "modifications": [],
        "total_count": 0,
    }

    if not entry.run_id:
        messages.info(request, "Cette action n'a pas de détail ligne par ligne.")
        return render(request, "logs/log_detail.html", context)

    with duckdb_utils.read_connection() as con:
        if con is not None and duckdb_utils.table_exists(con, duckdb_utils.AUDIT_TABLE_NAME):
            rows = con.execute(
                f"""
                SELECT id_hash, data_before, data_after, modified_at
                FROM {duckdb_utils.AUDIT_TABLE_NAME}
                WHERE run_id = ?
                ORDER BY id
                """,
                [entry.run_id],
            ).fetchall()

            modifications = []
            for id_hash, data_before, data_after, modified_at in rows:
                before = json.loads(data_before) if data_before else {}
                after = json.loads(data_after) if data_after else {}
                changed_fields = [
                    {"field": field, "before": before.get(field), "after": after.get(field)}
                    for field in before.keys() | after.keys()
                    if before.get(field) != after.get(field)
                ]
                modifications.append(
                    {
                        # modified_at vient de current_timestamp() côté DuckDB (heure locale
                        # naïve du serveur, comme created_at le serait sans USE_TZ) : pas de
                        # conversion de fuseau horaire à appliquer ici.
                        "id_hash": id_hash,
                        "changed_fields": changed_fields,
                        "modified_at": modified_at,
                    }
                )

            context["modifications"] = modifications
            context["total_count"] = len(modifications)

    return render(request, "logs/log_detail.html", context)


@login_required(login_url="login")
def log_purge(request):
    if request.method != "POST":
        return redirect("logs:log_list")

    count = ActionLog.objects.count()
    ActionLog.objects.all().delete()
    messages.success(request, f"{count} entrée(s) de log purgée(s).")
    return redirect("logs:log_list")
