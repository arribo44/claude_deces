from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Longueur à partir de laquelle un libellé est considéré comme possiblement tronqué par le
# fichier source (champ limité à 30 caractères).
MIN_TRUNCATED_LENGTH = 25


@register_step
class AlignCommuneNaissanceCogStepHandler(BaseStepHandler):
    slug = "align_commune_naissance_cog"
    category = "commune_naissance"
    label = "Aligner les communes de naissance sur le libellé COG (apostrophes, tirets, troncatures)"
    description = (
        "Pour les naissances en France dont \"commune_naissance\" ne correspond à aucun "
        "libellé COG INSEE (historique depuis 1943 + COM) de son code, remplace le libellé "
        "par celui du COG quand seule la forme diffère : mêmes lettres une fois "
        "apostrophes, tirets et espaces ignorés (\"LISLE-ADAM\" → \"L'ISLE-ADAM\", \"LE "
        "PERREUX SUR MARNE\" → \"LE PERREUX-SUR-MARNE\"), ou libellé tronqué par le "
        f"fichier source (au moins {MIN_TRUNCATED_LENGTH} caractères, début exact du "
        "libellé COG). Si plusieurs libellés COG du code conviennent, rien n'est modifié."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME

        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE _cog_lib AS
            SELECT DISTINCT COM AS code, upper(strip_accents(LIBELLE)) AS lib, NCC AS ncc
            FROM read_csv(?, header=true, all_varchar=true)
            UNION
            SELECT DISTINCT COM_COMER, upper(strip_accents(LIBELLE)), NCC
            FROM read_csv(?, header=true, all_varchar=true)
            """,
            [str(settings.COG_COMMUNES_HISTORY_PATH), str(settings.COG_COMMUNES_COMER_PATH)],
        )
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _align AS
            WITH mismatched AS (
                SELECT DISTINCT "code_insee_naissance" AS code, "commune_naissance" AS c
                FROM {table} d
                WHERE "code_insee_naissance" NOT LIKE '99%'
                  AND "commune_naissance" IS NOT NULL AND "commune_naissance" != ''
                  AND NOT EXISTS (
                      SELECT 1 FROM _cog_lib l
                      WHERE l.code = d."code_insee_naissance"
                        AND (l.lib = d."commune_naissance" OR l.ncc = d."commune_naissance")
                  )
            ),
            candidates AS (
                SELECT m.code, m.c, l.lib
                FROM mismatched m
                JOIN _cog_lib l ON l.code = m.code
                WHERE regexp_replace(l.lib, '[^A-Z]', '', 'g') = regexp_replace(m.c, '[^A-Z]', '', 'g')
                   OR (length(m.c) >= {MIN_TRUNCATED_LENGTH}
                       AND length(regexp_replace(m.c, '[^A-Z]', '', 'g')) > 0
                       AND starts_with(regexp_replace(l.lib, '[^A-Z]', '', 'g'),
                                       regexp_replace(m.c, '[^A-Z]', '', 'g')))
            )
            SELECT code, c, min(lib) AS new_lib
            FROM candidates
            GROUP BY code, c
            HAVING count(DISTINCT lib) = 1
            """
        )

        condition = (
            "EXISTS (SELECT 1 FROM _align a WHERE a.code = \"code_insee_naissance\" "
            "AND a.c = \"commune_naissance\")"
        )
        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        if not count:
            con.execute("DROP TABLE IF EXISTS _align; DROP TABLE IF EXISTS _cog_lib")
            return "Aucune commune de naissance à aligner sur le COG."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, ["commune_naissance"]):
            con.execute(
                f"""
                UPDATE {table}
                SET "commune_naissance" = a.new_lib,
                    "Updated" = TRUE
                FROM _align a
                WHERE a.code = {table}."code_insee_naissance"
                  AND a.c = {table}."commune_naissance"
                """
            )

        con.execute("DROP TABLE IF EXISTS _align; DROP TABLE IF EXISTS _cog_lib")
        return f"{count} commune(s) de naissance alignée(s) sur le libellé COG INSEE."
