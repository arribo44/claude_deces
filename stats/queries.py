from django.conf import settings


def get_kpis(con) -> dict:
    table = settings.DUCKDB_TABLE_NAME
    row = con.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE sexe = 'M') AS hommes,
            COUNT(*) FILTER (WHERE sexe = 'F') AS femmes
        FROM {table}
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
        WHERE TRY_CAST(fichier_origine AS INTEGER) >= 1970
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
