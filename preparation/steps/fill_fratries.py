from django import forms
from django.conf import settings

from core.duckdb_utils import attach_finale, get_columns

from ..qualite import verifier_qualite
from ..registry import BaseStepHandler, register_step
from ._fratries_common import (
    EFFECTIF_MAX_FRATRIE,
    ETENDUE_MAX_ANS,
    create_personnes,
    tranche_ecart_sql,
)

REQUIRED_COLUMNS = {"db_precision", "db_code_actuel", "est_doublon", "commune_deces"}

# Indice de confiance en % : (né à l'étranger, tranche d'effectif) -> [même jour, puis une
# valeur par tranche d'écart entre deux naissances]. Mesuré sur le fichier complet par la
# commande "calibrer_fratries" (décembre 2026) ; tranches définies dans _fratries_common.py.
CONFIANCE = {
    (False, 0): [99, 90, 86, 73, 48],
    (False, 1): [99, 83, 81, 69, 49],
    (False, 2): [99, 75, 73, 62, 44],
    (False, 3): [98, 62, 60, 48, 32],
    (False, 4): [96, 43, 41, 29, 14],
    (False, 5): [92],
    (False, 6): [85],
    (False, 7): [62],
    (True, 0): [99, 74, 72, 52, 24],
    (True, 1): [99, 61, 63, 47, 22],
    (True, 2): [97, 45, 49, 34, 14],
    (True, 3): [95, 28, 30, 17, 0],
    (True, 4): [90, 15, 17, 6, 0],
    (True, 5): [78],
    (True, 6): [70],
    (True, 7): [21],
}


def _confiance_sql() -> str:
    values = ", ".join(
        f"({etranger}, {tranche}, {ecart}, {confiance})"
        for (etranger, tranche), confiances in CONFIANCE.items()
        for ecart, confiance in enumerate(confiances)
    )
    return f"(VALUES {values}) AS c(etranger, tranche, e, confiance)"


@register_step
class FillFratriesStepHandler(BaseStepHandler):
    slug = "fill_fratries"
    category = "nom_prenom"
    label = "Table PROD des FRATRIES (jumeaux, frères et sœurs probables)"
    description = (
        "Reconstruit en PROD la table \"FRATRIES\" : une ligne par personne et par groupe, avec "
        "\"type\" (jumeaux = 2 personnes ou plus nées le même jour ; fratrie = frères et sœurs), "
        "\"nb_membres\" et \"confiance\" (en %). Le fichier ne donne pas les parents : les "
        "groupes sont PROBABLES, d'après le nom, le lieu et la date de naissance. Les groupes "
        "sous le seuil FRATRIES_CONFIANCE_MIN ne sont pas retenus. Ne voit que les personnes "
        "décédées, et pas les fratries nées dans des communes différentes. Dates estimées et "
        "doublons exclus."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        source = settings.DUCKDB_TABLE_NAME
        table = settings.FRATRIES_TABLE_NAME
        new_table = f"{table}_NOUVELLE"
        seuil = settings.FRATRIES_CONFIANCE_MIN

        missing = REQUIRED_COLUMNS - set(get_columns(con, source))
        if missing:
            raise ValueError(
                f"Colonne(s) manquante(s) : {', '.join(sorted(missing))}. Exécutez d'abord les étapes "
                "qui marquent la précision des dates, les communes actuelles, les communes de décès et les doublons."
            )
        verifier_qualite(con)
        create_personnes(con)

        # Un membre par ligne : (rid, clé de groupe, type, confiance).
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _membres AS
            WITH conf AS (SELECT * FROM {_confiance_sql()}),
            jumeaux AS (
                SELECT p.rid, p.g, date_diff('day', DATE '1800-01-01', p.d) AS sous_groupe, p.d, 'jumeaux' AS type, c.confiance
                FROM _personnes p
                JOIN (SELECT g, d FROM _personnes GROUP BY g, d HAVING COUNT(*) > 1) j ON j.g = p.g AND j.d = p.d
                JOIN conf c ON c.etranger = p.etranger AND c.tranche = p.tranche AND c.e = 0
                WHERE c.confiance >= {seuil}
            ),
            -- Naissances du groupe dans l'ordre : on passe à une autre famille dès que le lien
            -- avec la précédente est impossible ou trop peu sûr.
            suite AS (
                SELECT *, date_diff('day', lag(d) OVER w, d) AS ecart
                FROM _personnes WHERE n <= {EFFECTIF_MAX_FRATRIE}
                WINDOW w AS (PARTITION BY g ORDER BY d, rid)
            ),
            liens AS (
                SELECT s.rid, s.g, s.d, CASE WHEN c.confiance >= {seuil} THEN c.confiance END AS lien
                FROM suite s
                LEFT JOIN conf c ON c.etranger = s.etranger AND c.tranche = s.tranche
                                AND c.e = {tranche_ecart_sql('s.ecart')}
            ),
            familles AS (
                SELECT *, SUM(CASE WHEN lien IS NULL THEN 1 ELSE 0 END)
                          OVER (PARTITION BY g ORDER BY d, rid ROWS UNBOUNDED PRECEDING) AS sous_groupe
                FROM liens
            ),
            retenues AS (
                SELECT g, sous_groupe, min(lien) AS confiance
                FROM familles GROUP BY g, sous_groupe
                HAVING COUNT(DISTINCT d) > 1
                   AND date_diff('day', min(d), max(d)) <= {ETENDUE_MAX_ANS} * 365.25
            )
            SELECT rid, g, sous_groupe, d, type, confiance FROM jumeaux
            UNION ALL
            SELECT f.rid, f.g, f.sous_groupe, f.d, 'fratrie', r.confiance
            FROM familles f JOIN retenues r USING (g, sous_groupe)
            """
        )

        attach_finale(con)
        try:
            con.execute(
                f"""
                CREATE OR REPLACE TABLE finale.{new_table} AS
                WITH detail AS (
                    SELECT m.type, m.confiance, m.g, m.sous_groupe, m.d, m.rid,
                           t."nom", t."prenoms", t."sexe", CAST(t."date_naissance" AS DATE) AS date_naissance,
                           t."code_insee_naissance", t."commune_naissance", t."pays_naissance",
                           CAST(t."date_deces" AS DATE) AS date_deces, t."dd_precision",
                           t."code_insee_deces", t."commune_deces", t."age", t."Id_HASH"
                    FROM _membres m JOIN {source} t ON t.rowid = m.rid
                ),
                numerote AS (
                    SELECT *,
                           COUNT(*) OVER w AS nb_membres,
                           row_number() OVER (w ORDER BY d, "prenoms", "Id_HASH", rid) AS rang
                    FROM detail
                    WINDOW w AS (PARTITION BY type, g, sous_groupe)
                )
                SELECT md5(concat_ws('|', type, first("Id_HASH") OVER g1, first("code_insee_naissance") OVER g1,
                                     nb_membres)) AS id_fratrie,
                       type, nb_membres, rang, confiance,
                       * EXCLUDE (type, nb_membres, rang, confiance, g, sous_groupe, d, rid)
                FROM numerote
                WINDOW g1 AS (PARTITION BY type, g, sous_groupe ORDER BY rang)
                ORDER BY "nom", type, id_fratrie, rang
                """
            )
            stats = con.execute(
                f"""
                SELECT type, COUNT(DISTINCT id_fratrie), COUNT(*), COUNT(*) FILTER (rang = 1 AND nb_membres > 2)
                FROM finale.{new_table} GROUP BY type ORDER BY type DESC
                """
            ).fetchall()
            con.execute("BEGIN")
            try:
                con.execute(f"DROP TABLE IF EXISTS finale.{table}")
                con.execute(f"ALTER TABLE finale.{new_table} RENAME TO {table}")
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        finally:
            con.execute("DETACH finale")
            con.execute("DROP TABLE IF EXISTS _membres")
            con.execute("DROP TABLE IF EXISTS _personnes")

        parts = [
            f"{type_} : {groupes} groupe(s), {personnes} personne(s), dont {grands} groupe(s) de 3 ou plus"
            for type_, groupes, personnes, grands in stats
        ]
        return f"Table \"{table}\" reconstruite (confiance ≥ {seuil} %). " + " ; ".join(parts) + "."
