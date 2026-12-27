from django.conf import settings

from core.duckdb_utils import get_columns


def _personnes_sql(con) -> str:
    """Condition écartant les personnes publiées deux fois. Sans effet tant que l'étape qui
    marque les doublons n'a pas été exécutée sur cette base."""
    return "NOT est_doublon" if "est_doublon" in get_columns(con) else "TRUE"


def get_kpis(con) -> dict:
    table = settings.DUCKDB_TABLE_NAME
    row = con.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE sexe = 'M') AS hommes,
            COUNT(*) FILTER (WHERE sexe = 'F') AS femmes
        FROM {table}
        WHERE {_personnes_sql(con)}
        """
    ).fetchone()
    keys = ["total", "hommes", "femmes"]
    return dict(zip(keys, row))


def get_counts_by_year_by_sexe(con) -> dict:
    """Nombre d'enregistrements par année (colonne fichier_origine), de 1970 à la dernière
    année, décomposé par sexe. Les trois séries partagent le même axe d'années (0 si aucun
    enregistrement pour ce sexe cette année-là) pour permettre de switcher Tout/Hommes/
    Femmes sur le même graphique sans recharger la page."""
    table = settings.DUCKDB_TABLE_NAME
    rows = con.execute(
        f"""
        SELECT
            TRY_CAST(fichier_origine AS INTEGER) AS annee,
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE sexe = 'M') AS hommes,
            COUNT(*) FILTER (WHERE sexe = 'F') AS femmes
        FROM {table}
        WHERE TRY_CAST(fichier_origine AS INTEGER) >= 1970 AND {_personnes_sql(con)}
        GROUP BY annee
        ORDER BY annee
        """
    ).fetchall()
    return {
        "annees": [int(r[0]) for r in rows],
        "total": [r[1] for r in rows],
        "hommes": [r[2] for r in rows],
        "femmes": [r[3] for r in rows],
    }
