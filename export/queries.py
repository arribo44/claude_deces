from django.conf import settings


def get_available_years(con) -> list[int]:
    table = settings.DUCKDB_TABLE_NAME
    rows = con.execute(
        f"""
        SELECT DISTINCT TRY_CAST(fichier_origine AS INTEGER) AS annee
        FROM {table}
        WHERE TRY_CAST(fichier_origine AS INTEGER) >= 1970
        ORDER BY annee
        """
    ).fetchall()
    return [r[0] for r in rows]


def build_where(filter_year: bool, year: int | None, filter_missing_name: bool):
    """Combine les filtres actifs par OR (union). Retourne (where_sql, params) ou (None, [])
    si aucun filtre n'est actif."""
    clauses, params = [], []
    if filter_year and year is not None:
        clauses.append("TRY_CAST(fichier_origine AS INTEGER) = ?")
        params.append(year)
    if filter_missing_name:
        # nom/prenoms ne contiennent jamais de NULL strict dans ce jeu de données : l'anomalie
        # se manifeste par une chaîne vide (ou uniquement des espaces). On couvre les deux cas.
        clauses.append(
            "(nom IS NULL OR TRIM(nom) = '' OR prenoms IS NULL OR TRIM(prenoms) = '')"
        )
    if not clauses:
        return None, []
    return " OR ".join(clauses), params


def get_export_count(con, where_sql: str, params: list) -> int:
    table = settings.DUCKDB_TABLE_NAME
    return con.execute(f"SELECT COUNT(*) FROM {table} WHERE {where_sql}", params).fetchone()[0]


def export_to_file(con, where_sql: str, params: list, dest_path: str, fmt: str, table: str = None):
    """Écrit le résultat filtré dans dest_path. CSV : séparateur ';', UTF-8 (défaut DuckDB
    en écriture). Parquet : format natif DuckDB.

    table : par défaut settings.DUCKDB_TABLE_NAME ; passé explicitement par les appelants
    ciblant une autre table (ex. donnees_prod)."""
    table = table or settings.DUCKDB_TABLE_NAME
    if fmt == "csv":
        copy_options = "(HEADER, DELIMITER ';')"
    elif fmt == "parquet":
        copy_options = "(FORMAT PARQUET)"
    else:
        raise ValueError(f"Format d'export inconnu : {fmt}")

    # Le chemin de destination doit être un littéral SQL (COPY ne le paramétrise pas) ;
    # dest_path est toujours construit côté serveur à partir de settings.EXPORT_*_DIR,
    # jamais à partir d'une entrée utilisateur brute.
    escaped_path = dest_path.replace("'", "''")
    sql = f"COPY (SELECT * FROM {table} WHERE {where_sql}) TO '{escaped_path}' {copy_options}"
    con.execute(sql, params)
