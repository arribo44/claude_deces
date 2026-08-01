"""Lecture filtrable/triable du référentiel des communes françaises (CSV fusionné COG +
GeoNames, voir DATA/REFERENTIEL/merge_communes_geonames.py). Fichier statique, pas de base
DuckDB dédiée : lu directement via read_csv() dans une connexion DuckDB en mémoire, à la
manière de databrowse/queries.py mais sans notion de "table" persistante."""

import duckdb
from django.conf import settings


def connect():
    return duckdb.connect(":memory:")


def csv_exists() -> bool:
    return settings.COMMUNES_GEONAMES_TABLE_PATH.exists()


def _source_sql() -> str:
    path = str(settings.COMMUNES_GEONAMES_TABLE_PATH).replace("'", "''")
    return f"read_csv('{path}', header=true)"


def get_columns(con) -> list:
    result = con.execute(f"SELECT * FROM {_source_sql()} LIMIT 0")
    return [d[0] for d in result.description]


def build_where(con, filters: dict):
    """Même sémantique que databrowse.queries.build_where : jokers '%'/'?' si présents dans
    la valeur saisie, sinon recherche "contient" classique."""
    valid_columns = set(get_columns(con))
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


def get_total_count(con, where_sql: str, params: list) -> int:
    return con.execute(f"SELECT COUNT(*) FROM {_source_sql()} {where_sql}", params).fetchone()[0]


def get_page(con, columns, where_sql, params, page, page_size, sort_col, sort_dir):
    offset = (page - 1) * page_size
    columns_sql = ", ".join(f'"{c}"' for c in columns)
    order_sql = f'"{sort_col}" {sort_dir.upper()}' if sort_col in columns else "1"
    sql = f"""
        SELECT {columns_sql}
        FROM {_source_sql()}
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
    """
    rows = con.execute(sql, [*params, page_size, offset]).fetchall()
    return [dict(zip(columns, row)) for row in rows]
