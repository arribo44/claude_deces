from django.db import models

# Aucun modèle : les données consultées ici vivent dans la base DuckDB "finale"
# (settings.DUCKDB_FINALE_PATH, ex. table "PRENOMS"), pas dans l'ORM Django.
