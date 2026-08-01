import json

from django.shortcuts import render

from core import duckdb_utils

from . import queries


def stats_home(request):
    kpis = {"total": 0, "hommes": 0, "femmes": 0, "naissance_erronee": 0, "deces_errone": 0}
    counts_by_year = []
    with duckdb_utils.read_connection() as con:
        if con is not None:
            kpis = queries.get_kpis(con)
            counts_by_year = queries.get_counts_by_year(con)

    context = {
        "kpis": kpis,
        "db_exists": duckdb_utils.db_exists(),
        "chart_years": json.dumps([annee for annee, _ in counts_by_year]),
        "chart_counts": json.dumps([nb for _, nb in counts_by_year]),
    }
    return render(request, "stats/stats_home.html", context)
