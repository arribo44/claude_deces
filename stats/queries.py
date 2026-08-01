from django.conf import settings


def get_kpis(con) -> dict:
    table = settings.DUCKDB_TABLE_NAME
    row = con.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE sexe = 'M') AS hommes,
            COUNT(*) FILTER (WHERE sexe = 'F') AS femmes,
            COUNT(*) FILTER (WHERE date_naissance0 IS NOT NULL AND date_naissance IS NULL) AS naissance_erronee,
            COUNT(*) FILTER (WHERE date_deces0 IS NOT NULL AND date_deces IS NULL) AS deces_errone
        FROM {table}
        """
    ).fetchone()
    keys = ["total", "hommes", "femmes", "naissance_erronee", "deces_errone"]
    return dict(zip(keys, row))


def get_counts_by_year(con) -> list[tuple[int, int]]:
    """Nombre d'enregistrements par année (colonne fichier_origine), de 1970 à la dernière année."""
    table = settings.DUCKDB_TABLE_NAME
    rows = con.execute(
        f"""
        SELECT TRY_CAST(fichier_origine AS INTEGER) AS annee, COUNT(*) AS nb
        FROM {table}
        WHERE TRY_CAST(fichier_origine AS INTEGER) >= 1970
        GROUP BY annee
        ORDER BY annee
        """
    ).fetchall()
    return [(int(annee), nb) for annee, nb in rows]
