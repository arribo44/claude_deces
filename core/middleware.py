import duckdb
from django.shortcuts import render

from .duckdb_utils import is_lock_conflict


class BaseOccupeeMiddleware:
    """Affiche une page d'attente quand une base DuckDB est verrouillée par une étape en
    cours d'exécution, au lieu d'une erreur 500."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, duckdb.Error) and is_lock_conflict(exception):
            return render(request, "core/base_occupee.html", status=503)
        return None
