from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Nombre minimal d'occurrences, pour le même "code_insee_naissance", du libellé sans "A "
# pour le considérer comme validé par les données elles-mêmes.
MIN_OCCURRENCES = 3


@register_step
class FixCommuneNaissancePrefixAStepHandler(BaseStepHandler):
    slug = "fix_commune_naissance_prefix_a"
    category = "commune_naissance"
    label = "Retirer le préfixe \"A \" des communes de naissance (\"A TUNIS\" → \"TUNIS\")"
    description = (
        "Retire le préfixe \"A \" (préposition \"à\" saisie sans accent, ex. \"A TUNIS\", "
        "\"A VARSOVIE\") de \"commune_naissance\", seulement quand le libellé restant est "
        "validé : soit il figure dans l'historique COG INSEE des communes pour ce code "
        "(naissances en France), soit il apparaît sans le préfixe au moins "
        f"{MIN_OCCURRENCES} fois pour le même \"code_insee_naissance\", et plus souvent "
        "qu'avec le préfixe (ce qui épargne les toponymes où \"A\" fait partie du nom, ex. "
        "\"A DOS CUNHADOS\" au Portugal). Les autres cas restent en l'état (diagnostic "
        "\"Commune de naissance préfixée par A\"). À jouer après \"Normaliser les espaces\"."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        history_path = str(settings.COG_COMMUNES_HISTORY_PATH)

        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _prefix_a_valid AS
            WITH prefixed AS (
                SELECT "code_insee_naissance" AS code,
                       TRIM(substr("commune_naissance", 3)) AS rest,
                       COUNT(*) AS n
                FROM {table}
                WHERE "commune_naissance" LIKE 'A %'
                GROUP BY ALL
            ),
            plain AS (
                SELECT "code_insee_naissance" AS code, "commune_naissance" AS rest, COUNT(*) AS m
                FROM {table}
                WHERE "commune_naissance" NOT LIKE 'A %'
                  AND "commune_naissance" IN (SELECT rest FROM prefixed)
                GROUP BY ALL
            ),
            cog AS (
                SELECT DISTINCT COM AS code, upper(strip_accents(LIBELLE)) AS rest
                FROM read_csv(?, header=true, all_varchar=true)
                UNION
                SELECT DISTINCT COM AS code, NCC AS rest
                FROM read_csv(?, header=true, all_varchar=true)
            )
            SELECT p.code, p.rest
            FROM prefixed p
            LEFT JOIN plain USING (code, rest)
            WHERE (plain.m >= {MIN_OCCURRENCES} AND plain.m >= p.n)
               OR EXISTS (SELECT 1 FROM cog WHERE cog.code = p.code AND cog.rest = p.rest)
            """,
            [history_path, history_path],
        )

        condition = (
            "\"commune_naissance\" LIKE 'A %' AND EXISTS ("
            "SELECT 1 FROM _prefix_a_valid v "
            "WHERE v.code = \"code_insee_naissance\" "
            "AND v.rest = TRIM(substr(\"commune_naissance\", 3)))"
        )

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        total = con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE \"commune_naissance\" LIKE 'A %'"
        ).fetchone()[0]

        if not count:
            con.execute("DROP TABLE IF EXISTS _prefix_a_valid")
            return f'Aucune commune "A ..." validée à corriger ({total} restante(s) non validée(s)).'

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, ["commune_naissance"]):
            con.execute(
                f"""
                UPDATE {table}
                SET "commune_naissance" = TRIM(substr("commune_naissance", 3)),
                    "Updated" = TRUE
                WHERE {condition}
                """
            )

        con.execute("DROP TABLE IF EXISTS _prefix_a_valid")
        return (
            f'{count} commune(s) de naissance corrigée(s) (préfixe "A " retiré) ; '
            f"{total - count} cas non validé(s) laissé(s) en l'état."
        )
