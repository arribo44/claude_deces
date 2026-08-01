import json

from django.conf import settings
from django.shortcuts import render

from core import duckdb_utils

from . import prenoms_queries, queries


def stats_home(request):
    kpis = {"total": 0, "hommes": 0, "femmes": 0}
    chart_data = {"annees": [], "total": [], "hommes": [], "femmes": []}
    with duckdb_utils.read_connection() as con:
        if con is not None:
            kpis = queries.get_kpis(con)
            chart_data = queries.get_counts_by_year_by_sexe(con)

    context = {
        "kpis": kpis,
        "db_exists": duckdb_utils.db_exists(),
        "chart_years": json.dumps(chart_data["annees"]),
        "chart_counts_total": json.dumps(chart_data["total"]),
        "chart_counts_hommes": json.dumps(chart_data["hommes"]),
        "chart_counts_femmes": json.dumps(chart_data["femmes"]),
    }
    return render(request, "stats/stats_home.html", context)


def prenoms_dashboard(request):
    context = {
        "db_exists": False,
        "years": [],
        "annee": None,
        "kpis": {"naissances": 0, "prenoms_distincts": 0, "prenoms_composes": 0},
        "top_masculins": [],
        "top_feminins": [],
        "chart_labels_m": "[]",
        "chart_counts_m": "[]",
        "chart_labels_f": "[]",
        "chart_counts_f": "[]",
    }

    if duckdb_utils.db_exists(settings.DUCKDB_FINALE_PATH):
        with duckdb_utils.read_connection(path=settings.DUCKDB_FINALE_PATH) as con:
            if con is not None and prenoms_queries.table_exists(con):
                years = prenoms_queries.get_years(con)
                if years:
                    annee = request.GET.get("annee")
                    if annee not in years:
                        annee = years[-1]

                    top_m = prenoms_queries.get_top_prenoms(con, annee, "M")
                    top_f = prenoms_queries.get_top_prenoms(con, annee, "F")

                    context.update(
                        {
                            "db_exists": True,
                            "years": years,
                            "annee": annee,
                            "kpis": prenoms_queries.get_kpis(con, annee),
                            "top_masculins": top_m,
                            "top_feminins": top_f,
                            "chart_labels_m": json.dumps([p for p, _ in top_m]),
                            "chart_counts_m": json.dumps([n for _, n in top_m]),
                            "chart_labels_f": json.dumps([p for p, _ in top_f]),
                            "chart_counts_f": json.dumps([n for _, n in top_f]),
                        }
                    )

    return render(request, "stats/prenoms_dashboard.html", context)
