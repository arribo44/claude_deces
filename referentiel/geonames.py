"""Schéma et opérations sur la table "geonames" (base DuckDB dédiée
settings.DUCKDB_GEONAMES_PATH, distincte de la base de préparation des décès).

Format des fichiers sources attendu : export CSV GeoNames standard, un fichier par pays,
avec l'en-tête habituel (geonameid, name, asciiname, alternatenames, latitude, longitude,
feature class, feature code, country code, cc2, admin1 code, admin2 code, admin3 code,
admin4 code, population, elevation, dem, timezone, modification date). Voir
DATA/REFERENTIEL/*_geonames.csv pour des exemples déjà présents (France, Portugal).

Les noms de colonnes sources contiennent des espaces ; on les fait correspondre à des noms
de colonnes SQL sans espace dans la table cible (ex. "feature class" -> feature_class).
"""

from django.conf import settings

from core.duckdb_utils import table_exists as _table_exists

# (en-tête CSV source, colonne SQL cible, type DuckDB)
CSV_COLUMNS = [
    ("geonameid", "geonameid", "BIGINT"),
    ("name", "name", "VARCHAR"),
    ("asciiname", "asciiname", "VARCHAR"),
    ("alternatenames", "alternatenames", "VARCHAR"),
    ("latitude", "latitude", "DOUBLE"),
    ("longitude", "longitude", "DOUBLE"),
    ("feature class", "feature_class", "VARCHAR"),
    ("feature code", "feature_code", "VARCHAR"),
    ("country code", "country_code", "VARCHAR"),
    ("cc2", "cc2", "VARCHAR"),
    ("admin1 code", "admin1_code", "VARCHAR"),
    ("admin2 code", "admin2_code", "VARCHAR"),
    ("admin3 code", "admin3_code", "VARCHAR"),
    ("admin4 code", "admin4_code", "VARCHAR"),
    ("population", "population", "BIGINT"),
    ("elevation", "elevation", "INTEGER"),
    ("dem", "dem", "INTEGER"),
    ("timezone", "timezone", "VARCHAR"),
    ("modification date", "modification_date", "DATE"),
]


def _select_from_csv_sql() -> str:
    """SELECT ... AS ... FROM read_csv(?, ...) : lit un fichier CSV GeoNames et projette
    vers les colonnes SQL cibles. Le chemin du fichier est un paramètre positionnel unique."""
    columns_literal = ", ".join(f"'{src}': '{typ}'" for src, _, typ in CSV_COLUMNS)
    select_list = ", ".join(f'"{src}" AS {alias}' for src, alias, _ in CSV_COLUMNS)
    return f"SELECT {select_list} FROM read_csv(?, header=true, columns={{{columns_literal}}})"


def table_exists(con) -> bool:
    return _table_exists(con, settings.GEONAMES_TABLE_NAME)


def create_table_if_missing(con):
    table = settings.GEONAMES_TABLE_NAME
    columns_sql = ", ".join(f"{alias} {typ}" for _, alias, typ in CSV_COLUMNS)
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns_sql})")


def import_csv(con, csv_path: str) -> int:
    """Importe un fichier CSV GeoNames dans la table (créée si besoin). Retourne le nombre
    de lignes ajoutées."""
    table = settings.GEONAMES_TABLE_NAME
    create_table_if_missing(con)
    before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    con.execute(f"INSERT INTO {table} {_select_from_csv_sql()}", [csv_path])
    after = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return after - before


def total_count(con) -> int:
    if not table_exists(con):
        return 0
    return con.execute(f"SELECT COUNT(*) FROM {settings.GEONAMES_TABLE_NAME}").fetchone()[0]


def country_counts(con) -> list:
    if not table_exists(con):
        return []
    return con.execute(
        f"SELECT country_code, COUNT(*) FROM {settings.GEONAMES_TABLE_NAME} "
        "GROUP BY country_code ORDER BY country_code"
    ).fetchall()


def purge_country(con, country_code: str) -> int:
    table = settings.GEONAMES_TABLE_NAME
    before = con.execute(
        f"SELECT COUNT(*) FROM {table} WHERE country_code = ?", [country_code]
    ).fetchone()[0]
    con.execute(f"DELETE FROM {table} WHERE country_code = ?", [country_code])
    return before


def purge_all(con) -> int:
    table = settings.GEONAMES_TABLE_NAME
    before = total_count(con)
    con.execute(f"DELETE FROM {table}")
    return before


def available_import_files() -> list:
    """Fichiers CSV du référentiel dont le nom suggère un export GeoNames par pays (évite de
    proposer les autres CSV présents dans le même dossier : pays.csv, tables de mortalité...)."""
    return sorted(
        p.name for p in settings.REFERENTIEL_DIR.glob("*.csv") if "geonames" in p.name.lower()
    )
