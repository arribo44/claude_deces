from django.conf import settings

from core.duckdb_utils import get_columns


def build_where(con, filters: dict, table: str = None):
    """filters : dict {nom_colonne: valeur_filtre_brute}. Seules les colonnes non vides et
    existant réellement dans le schéma courant sont prises en compte (défense contre un
    paramètre d'URL périmé pointant vers une colonne supprimée depuis par une étape de
    préparation). Toutes les colonnes sont comparées de façon générique via CAST(...AS
    VARCHAR) ILIKE, ce qui évite tout code spécifique par colonne ou par type et fonctionne
    donc automatiquement avec les colonnes ajoutées plus tard (ex. Id_HASH).

    Si la valeur saisie contient '%' ou '?', elle est utilisée telle quelle comme motif
    ILIKE ('%' = 0..n caractères, '?' traduit en '_' = exactement 1 caractère). Sinon elle
    est enveloppée dans '%valeur%' pour une recherche "contient" classique.

    table : par défaut settings.DUCKDB_TABLE_NAME ; passé explicitement par les appelants
    ciblant une autre table (ex. donnees_prod)."""
    valid_columns = set(get_columns(con, table_name=table))
    clauses, params = [], []
    for col, value in filters.items():
        if not value or col not in valid_columns:
            continue
        clauses.append(f'CAST("{col}" AS VARCHAR) ILIKE ?')
        if "%" in value or "?" in value:
            params.append(value.replace("?", "_"))
        else:
            params.append(f"%{value}%")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def get_total_count(con, where_sql: str, params: list, table: str = None) -> int:
    table = table or settings.DUCKDB_TABLE_NAME
    return con.execute(f"SELECT COUNT(*) FROM {table} {where_sql}", params).fetchone()[0]


def get_page(
    con,
    columns: list,
    where_sql: str,
    params: list,
    page: int,
    page_size: int,
    sort_col: str,
    sort_dir: str,
    table: str = None,
):
    """sort_col doit avoir été validé contre les colonnes réelles et sort_dir contre
    {"asc", "desc"} par l'appelant : les deux sont interpolés directement dans le SQL car
    DuckDB ne paramétrise ni les identifiants de colonne ni le mot-clé ASC/DESC.

    table : par défaut settings.DUCKDB_TABLE_NAME (base de préparation) ; passé
    explicitement par les appelants ciblant une autre base/table (ex. donnees_prod, sur la
    base 1_FINALE)."""
    table = table or settings.DUCKDB_TABLE_NAME
    offset = (page - 1) * page_size
    columns_sql = ", ".join(f'"{c}"' for c in columns)
    order_sql = f'"{sort_col}" {sort_dir.upper()}' if sort_col in columns else "1"
    sql = f"""
        SELECT {columns_sql}
        FROM {table}
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
    """
    rows = con.execute(sql, [*params, page_size, offset]).fetchall()
    return [dict(zip(columns, row)) for row in rows]
