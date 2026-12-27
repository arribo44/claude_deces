import shutil
import sqlite3

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core.duckdb_utils import write_connection
from preparation.runner import create_batch, reset_steps, run_batch


class Command(BaseCommand):
    help = (
        "Crée une petite base de travail (2 % des noms de famille, familles entières) en jouant "
        "toute la chaîne d'étapes. À lancer avec DECES_ECHANTILLON=1 ; ne touche ni à la "
        "pré-PROD, ni à la PROD, ni à db.sqlite3."
    )

    def add_arguments(self, parser):
        parser.add_argument("--fichier", default="base-deces.parquet", help="Fichier de DATA/PARQUET.")
        parser.add_argument("--pourcent", type=int, default=2, choices=range(1, 21), metavar="1-20")

    def handle(self, *args, **options):
        if not settings.MODE_ECHANTILLON:
            raise CommandError("À lancer en mode échantillon : DECES_ECHANTILLON=1 python manage.py creer_echantillon")
        source = settings.PARQUET_DIR / options["fichier"]
        if not source.is_file():
            raise CommandError(f"Fichier introuvable : {source}")

        connection.close()
        shutil.rmtree(settings.ECHANTILLON_DIR, ignore_errors=True)
        settings.ECHANTILLON_DIR.mkdir(parents=True)
        # Copie des comptes, de la liste d'étapes et des décisions sur les prénoms.
        origine = sqlite3.connect(f"file:{settings.BASE_DIR / 'db.sqlite3'}?mode=ro", uri=True)
        copie = sqlite3.connect(settings.DATABASES["default"]["NAME"])
        origine.backup(copie)
        origine.close()
        copie.close()
        call_command("migrate", verbosity=0)

        with write_connection() as con:
            con.execute(
                f"CREATE OR REPLACE TABLE {settings.DUCKDB_TABLE_NAME} AS SELECT * FROM read_parquet(?) "
                "WHERE ('0x' || substr(md5(coalesce(nom, '')), 1, 8))::BIGINT % 100 < ?",
                [str(source), options["pourcent"]],
            )
        reset_steps()
        batch = create_batch(None)
        ok = run_batch(batch)
        self.stdout.write(batch.message)
        if not ok:
            raise CommandError("La chaîne s'est arrêtée sur une étape en échec.")
