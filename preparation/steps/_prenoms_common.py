"""Schéma partagé de la table PRENOMS (base 1_FINALE), utilisé par create_prenoms_table.py
et fill_prenoms.py pour éviter de dupliquer la logique de création/migration."""

from core.duckdb_utils import get_columns


def ancien_schema(con, finale_alias: str, table: str) -> bool:
    """Table encore au format "code_dpt" (avant l'ajout de "code_commune")."""
    colonnes = con.execute(
        "SELECT list(column_name) FROM information_schema.columns WHERE table_catalog = ? AND table_name = ?",
        [finale_alias, table],
    ).fetchone()[0]
    return bool(colonnes) and "code_commune" not in colonnes


def ensure_prenoms_table(con, finale_alias: str, table: str):
    """Crée la table si absente (colonne "DATE" au format DATE, sans heure). Si la table
    existe déjà avec "DATE" encore en TIMESTAMP (ancienne version), la convertit en DATE
    (l'heure était toujours à 00:00:00, aucune perte d'information)."""
    con.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {finale_alias}.{table} (
            EVT VARCHAR,
            LEVEL VARCHAR,
            SEXE VARCHAR,
            "DATE" DATE,
            code_commune VARCHAR,
            PAYS VARCHAR,
            PRENOM VARCHAR,
            FICHIER VARCHAR
        )
        """
    )

    date_type = con.execute(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_catalog = ? AND table_name = ? AND column_name = 'DATE'",
        [finale_alias, table],
    ).fetchone()
    if date_type and date_type[0] != "DATE":
        con.execute(f'ALTER TABLE {finale_alias}.{table} ALTER COLUMN "DATE" TYPE DATE')


def fill_prenoms_from_deces(
    con,
    finale_alias: str,
    table: str,
    deces_where: str,
    deces_params: list,
    delete_where: str,
    delete_params: list,
) -> None:
    """Purge les lignes de {table} correspondant à `delete_where`, puis les régénère à partir
    de "deces" (table `deces_where`) : chaque prénom du champ "prenoms" (séparé par des
    virgules) donne une ligne pour l'événement naissance (EVT="DB") et une pour le décès
    (EVT="DD"), le premier prénom marqué LEVEL="P", les suivants LEVEL="S". Utilisé par
    fill_prenoms.py (année) et fill_prenoms_by_decade.py (décennie) pour éviter de dupliquer
    cette logique."""
    # Une personne publiée deux fois ne doit compter qu'une fois (voir flag_doublons.py).
    colonnes = get_columns(con, "deces")
    if "est_doublon" not in colonnes:
        raise ValueError(
            'Colonne "est_doublon" absente : exécutez d\'abord l\'étape "Marquer les doublons".'
        )
    if not {"db_code_actuel", "dd_code_actuel"} <= set(colonnes):
        raise ValueError(
            'Communes actuelles absentes : exécutez d\'abord l\'étape "Rattacher les lieux à la '
            'commune et au département actuels".'
        )
    # Les lignes déjà présentes n'ont pas de commune : on ne peut pas les compléter une par une.
    if ancien_schema(con, finale_alias, table):
        raise ValueError(
            f'La table "{table}" est à l\'ancien format (département sans commune) : reconstruisez-la '
            'avec l\'étape "Table PROD des PRENOMS (décennie)", choix "Toutes les années".'
        )

    con.execute(f"DELETE FROM {finale_alias}.{table} WHERE {delete_where}", delete_params)

    con.execute(
        f"""
        INSERT INTO {finale_alias}.{table} (EVT, LEVEL, SEXE, "DATE", code_commune, PAYS, PRENOM, FICHIER)
        WITH split AS (
            SELECT
                sexe, date_naissance, date_deces, db_code_actuel, dd_code_actuel,
                pays_naissance, dd_pays, fichier_origine,
                TRIM(unnest(string_split(prenoms, ','))) AS prenom,
                generate_subscripts(string_split(prenoms, ','), 1) AS idx
            FROM deces
            WHERE {deces_where}
              AND prenoms IS NOT NULL AND TRIM(prenoms) != ''
              AND NOT est_doublon
        )
        SELECT 'DB', CASE WHEN idx = 1 THEN 'P' ELSE 'S' END, sexe, CAST(date_naissance AS DATE),
               db_code_actuel, pays_naissance, prenom, fichier_origine
        FROM split
        UNION ALL
        SELECT 'DD', CASE WHEN idx = 1 THEN 'P' ELSE 'S' END, sexe, CAST(date_deces AS DATE),
               dd_code_actuel, dd_pays, prenom, fichier_origine
        FROM split
        """,
        deces_params,
    )
