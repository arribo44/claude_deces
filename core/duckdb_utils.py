"""Connexions DuckDB sûres vers la base de préparation (prep_deces.db).

DuckDB n'autorise qu'un seul processus en écriture à la fois sur un même
fichier. Ce module expose deux context managers :

- read_connection() : connexion read-only de courte durée, adaptée à une
  requête HTTP en lecture. Cède `None` si la base n'existe pas encore (aucun
  import n'a été fait), pour permettre un affichage "état vide" plutôt qu'une
  erreur 500.
- write_connection() : connexion read-write, protégée par un verrou fichier
  (flock) pour empêcher deux écritures concurrentes entre workers/process
  (import, étapes de préparation).
"""

import contextlib
import fcntl
import time

import duckdb
from django.conf import settings

AUDIT_TABLE_NAME = "preparation_audit_log"


def db_exists(path=None) -> bool:
    path = path or settings.DUCKDB_PREP_PATH
    return path.exists()


def is_lock_conflict(exc) -> bool:
    """Vrai si l'erreur DuckDB vient d'une base déjà ouverte ailleurs (autre processus, ou
    même processus dans un autre mode), donc d'une situation passagère."""
    text = str(exc)
    return "Could not set lock" in text or "different configuration" in text


def _retry_while_locked(action):
    """Réessaie `action` tant que la base est occupée, au plus DUCKDB_ATTENTE_VERROU_SECONDES :
    une page consultée au mauvais moment ne doit pas faire échouer une étape."""
    deadline = time.monotonic() + settings.DUCKDB_ATTENTE_VERROU_SECONDES
    while True:
        try:
            return action()
        except duckdb.Error as exc:
            if not is_lock_conflict(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def attach_finale(con):
    """Attache la base de PROD (1_FINALE/deces.db) sous l'alias "finale"."""
    settings.DUCKDB_FINALE_DIR.mkdir(parents=True, exist_ok=True)
    path = str(settings.DUCKDB_FINALE_PATH).replace("'", "''")
    _retry_while_locked(lambda: con.execute(f"ATTACH '{path}' AS finale"))


def _new_connection(path, read_only: bool):
    con = duckdb.connect(path, read_only=read_only)
    con.execute("PRAGMA disable_progress_bar")
    return con


@contextlib.contextmanager
def read_connection(path=None):
    """path : chemin vers un fichier .db DuckDB. Par défaut, la base de préparation des
    décès (settings.DUCKDB_PREP_PATH) — d'autres bases (ex. referentiel/geonames.db)
    passent explicitement leur propre chemin."""
    path = path or settings.DUCKDB_PREP_PATH
    if not db_exists(path):
        yield None
        return
    con = _new_connection(str(path), read_only=True)
    try:
        yield con
    finally:
        con.close()


@contextlib.contextmanager
def write_connection(path=None, lock_path=None):
    """Connexion read-write exclusive. Crée le dossier cible si besoin.

    path/lock_path : par défaut la base de préparation des décès et son verrou associé ;
    une autre base DuckDB (ex. geonames) passe son propre chemin et son propre verrou, pour
    ne pas se bloquer mutuellement avec les écritures sur la base de préparation.

    Lève TimeoutError si une autre écriture est déjà en cours sur ce même verrou.
    """
    path = path or settings.DUCKDB_PREP_PATH
    lock_path = lock_path or settings.DUCKDB_WRITE_LOCK_PATH
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(lock_path, "w")
    try:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TimeoutError(
                "Une opération d'écriture DuckDB est déjà en cours. Réessayez dans quelques instants."
            )
        con = _retry_while_locked(lambda: _new_connection(str(path), read_only=False))
        try:
            yield con
        finally:
            con.close()
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()


def table_exists(con, table_name: str = None) -> bool:
    table_name = table_name or settings.DUCKDB_TABLE_NAME
    row = con.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
        [table_name],
    ).fetchone()
    return bool(row and row[0])


def list_tables(con) -> list[str]:
    """Tables de base (hors vues) présentes dans la connexion courante, par ordre
    alphabétique. Utilisé pour peupler dynamiquement un sélecteur de table (ex. la base
    1_FINALE, qui accueille "PRENOMS" puis d'autres tables au fil des étapes de
    préparation, sans code à modifier pour chacune)."""
    rows = con.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' ORDER BY table_name"
    ).fetchall()
    return [r[0] for r in rows]


def get_columns(con, table_name: str = None) -> list[str]:
    table_name = table_name or settings.DUCKDB_TABLE_NAME
    rows = con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
        [table_name],
    ).fetchall()
    return [r[0] for r in rows]


def ensure_updated_column(con, table_name: str = None):
    """Garantit l'existence de la colonne booléenne "Updated" (défaut FALSE), sans écraser
    les valeurs déjà présentes. À appeler par toute étape de préparation qui modifie des
    enregistrements et doit les marquer comme tels — à l'exception de l'étape de calcul du
    hash (Id_HASH), qui remet au contraire "Updated" à FALSE pour tous les enregistrements.

    Note : on vérifie explicitement l'absence de la colonne plutôt que de s'appuyer sur
    ALTER TABLE ... ADD COLUMN IF NOT EXISTS, qui réinitialise silencieusement la colonne à
    sa valeur par défaut même si elle existe déjà (comportement DuckDB 1.5.4 vérifié), ce qui
    effacerait tout historique de "Updated" à chaque appel."""
    table_name = table_name or settings.DUCKDB_TABLE_NAME
    if "Updated" not in get_columns(con, table_name):
        con.execute(f'ALTER TABLE {table_name} ADD COLUMN "Updated" BOOLEAN DEFAULT FALSE')


def rebuild_table_with_columns(con, table: str, insertions: list, joins: str = "") -> list[str]:
    """Reconstruit `table` en insérant des colonnes calculées à des positions précises du
    schéma (DuckDB ne propose pas d'ALTER TABLE ADD COLUMN ... AFTER : seule une
    reconstruction complète via CREATE OR REPLACE TABLE ... AS SELECT permet de contrôler
    l'ordre des colonnes).

    `insertions` : liste de (colonne_ancre, [(nom_colonne, expression_sql), ...]) — chaque
    groupe de nouvelles colonnes est inséré juste après `colonne_ancre` dans le schéma
    actuel. Si une colonne du même nom existe déjà (ex. "age", qu'on déplace et recalcule),
    elle est d'abord retirée de la base avant d'être réinsérée à la position demandée : la
    fonction est donc idempotente, ré-exécutable sans erreur de colonne dupliquée.

    `joins` : jointures SQL éventuelles, dont les alias sont utilisables dans les expressions.
    Elles doivent être des LEFT JOIN sur une clé unique, pour conserver toutes les lignes.

    Retourne la liste des colonnes dans leur nouvel ordre."""
    existing = get_columns(con, table)
    new_names = {name for _, cols in insertions for name, _ in cols}
    base_columns = [c for c in existing if c not in new_names]

    exprs = {c: f'{table}."{c}"' for c in base_columns}
    order = list(base_columns)
    for anchor, cols in insertions:
        idx = order.index(anchor)
        for offset, (name, expr) in enumerate(cols, start=1):
            order.insert(idx + offset, name)
            exprs[name] = expr

    select_list = ", ".join(f'{exprs[name]} AS "{name}"' for name in order)
    con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT {select_list} FROM {table} {joins}")
    return order


def ensure_audit_table(con):
    """Garantit l'existence de la table d'audit (voir audit_step ci-dessous). Une ligne par
    enregistrement modifié par une étape de préparation : hash, valeurs avant/après (JSON),
    nom de l'étape, horodatage. Consultable dans le back office via Logs (bouton "Détail")."""
    con.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {AUDIT_TABLE_NAME} (
            id BIGINT,
            run_id VARCHAR,
            id_hash VARCHAR,
            row_identifier BIGINT,
            data_before VARCHAR,
            data_after VARCHAR,
            step_name VARCHAR,
            modified_at TIMESTAMP
        )
        """
    )


def _struct_expr(columns: list[str], alias: str = "") -> str:
    prefix = f'{alias}.' if alias else ""
    fields = ", ".join(f'"{c}" := {prefix}"{c}"' for c in columns)
    return f"struct_pack({fields})"


@contextlib.contextmanager
def audit_step(con, table: str, condition: str, params: list, step_name: str, run_id: str, columns: list[str]):
    """Journalise, pour la durée du bloc `with`, les valeurs avant/après des colonnes
    `columns` pour toutes les lignes de `table` correspondant à `condition`/`params` (évaluée
    AVANT toute modification). À utiliser en enveloppant l'UPDATE d'une étape de préparation :

        with audit_step(con, table, condition, params, self.label, run_id, [col1, col2]):
            con.execute(f"UPDATE {table} SET ... WHERE {condition}", params)

    Le hash ("Id_HASH") est capturé s'il existe déjà, NULL sinon (l'étape de hash n'a pas
    forcément encore tourné). L'appariement avant/après se fait par rowid DuckDB, stable le
    temps du bloc (aucune réorganisation de table n'intervient entre les deux captures)."""
    ensure_audit_table(con)
    has_hash = "Id_HASH" in get_columns(con, table)
    hash_expr = '"Id_HASH"' if has_hash else "NULL"

    next_id = con.execute(f"SELECT COALESCE(MAX(id), 0) FROM {AUDIT_TABLE_NAME}").fetchone()[0]
    con.execute(
        f"""
        INSERT INTO {AUDIT_TABLE_NAME}
            (id, run_id, id_hash, row_identifier, data_before, data_after, step_name, modified_at)
        SELECT
            {next_id} + row_number() OVER (),
            ?, {hash_expr}, rowid, to_json({_struct_expr(columns)}), NULL, ?, current_timestamp
        FROM {table}
        WHERE {condition}
        """,
        [run_id, step_name, *params],
    )

    yield

    con.execute(
        f"""
        UPDATE {AUDIT_TABLE_NAME}
        SET data_after = (
            SELECT to_json({_struct_expr(columns, alias="t")})
            FROM {table} t
            WHERE t.rowid = {AUDIT_TABLE_NAME}.row_identifier
        )
        WHERE run_id = ?
        """,
        [run_id],
    )
