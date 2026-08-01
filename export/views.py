from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from . import queries
from .forms import ExportForm

EXPORT_DIRS = {
    "csv": settings.EXPORT_CSV_DIR,
    "parquet": settings.EXPORT_PARQUET_DIR,
}
FORMAT_SUFFIXES = {
    "csv": ".csv",
    "parquet": ".parquet",
}


@login_required(login_url="login")
def export_home(request):
    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect("imports:import_home")

        year_choices = [(str(y), str(y)) for y in queries.get_available_years(con)]

        if request.method == "POST":
            form = ExportForm(request.POST, year_choices=year_choices)
            if form.is_valid():
                filter_year = form.cleaned_data["filter_year"]
                year = int(form.cleaned_data["year"]) if form.cleaned_data.get("year") else None
                where_sql, params = queries.build_where(
                    filter_year=filter_year,
                    year=year,
                    filter_missing_name=form.cleaned_data["filter_missing_name"],
                )
                fmt = form.cleaned_data["export_format"]
                row_count = queries.get_export_count(con, where_sql, params)

                if row_count == 0:
                    messages.warning(request, "Aucune ligne ne correspond aux filtres sélectionnés.")
                else:
                    annee_label = str(year) if filter_year else "TOUTES"
                    horodatage = timezone.localdate().strftime("%Y%m%d")
                    filename = f"deces_{annee_label}_{horodatage}{FORMAT_SUFFIXES[fmt]}"
                    dest_dir = EXPORT_DIRS[fmt]
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest_path = dest_dir / filename

                    try:
                        queries.export_to_file(con, where_sql, params, str(dest_path), fmt)
                    except Exception as exc:
                        messages.error(request, f"Échec de l'export : {exc}")
                        log_action("export", f"Échec export {fmt} « {filename} » : {exc}", user=request.user)
                    else:
                        messages.success(
                            request,
                            f"Export réussi : {row_count:,} ligne(s) écrite(s) dans {dest_path}".replace(",", " "),
                        )
                        log_action(
                            "export",
                            f"Export {fmt} réussi : « {filename} » — {row_count:,} ligne(s).".replace(",", " "),
                            user=request.user,
                        )
                        return redirect("export:export_home")
        else:
            form = ExportForm(year_choices=year_choices)

    return render(request, "export/export_home.html", {"form": form})
