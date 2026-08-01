"""Schéma partagé de la table PRENOMS (base 1_FINALE), utilisé par create_prenoms_table.py
et fill_prenoms.py pour éviter de dupliquer la logique de création/migration."""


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
            code_dpt VARCHAR,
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
