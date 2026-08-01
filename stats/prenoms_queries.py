from django.conf import settings

from core.duckdb_utils import table_exists as _table_exists


def table_exists(con) -> bool:
    return _table_exists(con, settings.PRENOMS_TABLE_NAME)


def get_years(con) -> list:
    if not table_exists(con):
        return []
    return [
        r[0]
        for r in con.execute(
            f"SELECT DISTINCT FICHIER FROM {settings.PRENOMS_TABLE_NAME} ORDER BY 1"
        ).fetchall()
    ]


def get_top_prenoms(con, annee: str, sexe: str, limit: int = 15) -> list:
    """Prénoms de naissance (EVT="DB", LEVEL="P" — premier prénom donné) les plus fréquents
    pour l'année et le sexe demandés."""
    return con.execute(
        f"""
        SELECT PRENOM, COUNT(*) AS nb
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE FICHIER = ? AND EVT = 'DB' AND LEVEL = 'P' AND SEXE = ?
        GROUP BY PRENOM
        ORDER BY nb DESC, PRENOM
        LIMIT ?
        """,
        [annee, sexe, limit],
    ).fetchall()


def get_kpis(con, annee: str) -> dict:
    row = con.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE EVT = 'DB' AND LEVEL = 'P') AS naissances,
            COUNT(DISTINCT PRENOM) FILTER (WHERE EVT = 'DB' AND LEVEL = 'P') AS prenoms_distincts,
            COUNT(*) FILTER (WHERE EVT = 'DB' AND LEVEL = 'S') AS prenoms_composes
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE FICHIER = ?
        """,
        [annee],
    ).fetchone()
    keys = ["naissances", "prenoms_distincts", "prenoms_composes"]
    return dict(zip(keys, row))
