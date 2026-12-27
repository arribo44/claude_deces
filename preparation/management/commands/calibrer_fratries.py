from django.core.management.base import BaseCommand

from core.duckdb_utils import read_connection
from preparation.steps._fratries_common import calibrer


class Command(BaseCommand):
    help = (
        "Mesure sur la pré-PROD l'indice de confiance des jumeaux et fratries, au format de la "
        "table CONFIANCE de preparation/steps/fill_fratries.py. Ne modifie rien."
    )

    def handle(self, *args, **options):
        with read_connection() as con:
            rows = calibrer(con)
        table = {}
        for etranger, tranche, ecart, paires, confiance in rows:
            table.setdefault((bool(etranger), tranche), {})[ecart] = (confiance, paires)
        for key, values in table.items():
            confiances = [values.get(e, (0, 0))[0] for e in range(max(values) + 1)]
            self.stdout.write(f"    {key}: {confiances},  # paires : {[int(v[1]) for v in values.values()]}")
