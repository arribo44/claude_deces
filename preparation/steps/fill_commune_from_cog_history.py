from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step

TARGETS = {
    # cible : (colonne commune, colonne code INSEE, colonne date de référence)
    "naissance": ("commune_naissance", "code_insee_naissance", "date_naissance"),
    "deces": ("commune_deces", "code_insee_deces", "date_deces"),
}


@register_step
class FillCommuneFromCogHistoryStepHandler(BaseStepHandler):
    slug = "fill_commune_from_cog_history"
    category = "commune_deces"
    label = "Compléter les communes vides (historique COG INSEE depuis 1943 + COM)"
    description = (
        "Pour les enregistrements dont la commune (naissance ou décès, au choix) est vide "
        "alors que le code INSEE est renseigné, remplit la commune avec le libellé "
        "officiel du code (accents supprimés, majuscules), pris dans l'historique COG "
        "INSEE des communes depuis 1943 (communes fusionnées, renommées, anciens codes "
        "corses \"20xxx\"...) complété des communes des collectivités d'outre-mer (975, "
        "977, 978, 986, 987, 988). Le libellé retenu est celui en vigueur à la date de "
        "l'événement ; à défaut (événement hors période de validité du code), le libellé "
        "le plus récent du code. Les codes pays étrangers (\"99xxx\") ne sont pas "
        "concernés. Ne modifie jamais une commune déjà renseignée."
    )

    def build_form(self, con, data=None, initial=None):
        class TargetForm(forms.Form):
            cible = forms.ChoiceField(
                choices=[("deces", "Commune de décès"), ("naissance", "Commune de naissance")],
                label="Commune à compléter",
                widget=forms.Select(attrs={"class": "form-control"}),
            )

        return TargetForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {"cible": form.cleaned_data["cible"]}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        target = config.get("cible")
        if target not in TARGETS:
            raise ValueError("Cible inconnue (attendu : naissance ou deces).")
        commune_col, code_col, date_col = TARGETS[target]
        table = settings.DUCKDB_TABLE_NAME

        if commune_col not in get_columns(con, table):
            raise ValueError(f'La colonne "{commune_col}" n\'existe pas.')

        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE _cog_hist AS
            SELECT COM AS code,
                   upper(strip_accents(LIBELLE)) AS libelle,
                   CAST(DATE_DEBUT AS DATE) AS debut,
                   CAST(NULLIF(DATE_FIN, '') AS DATE) AS fin
            FROM read_csv(?, header=true, all_varchar=true)
            UNION ALL
            SELECT COM_COMER, upper(strip_accents(LIBELLE)), DATE '1943-01-01', NULL
            FROM read_csv(?, header=true, all_varchar=true)
            WHERE NATURE_ZONAGE = 'COM'
            """,
            [str(settings.COG_COMMUNES_HISTORY_PATH), str(settings.COG_COMMUNES_COMER_PATH)],
        )

        condition = (
            f'("{commune_col}" IS NULL OR TRIM("{commune_col}") = \'\') '
            f'AND "{code_col}" IS NOT NULL AND "{code_col}" NOT LIKE \'99%\' '
            f'AND EXISTS (SELECT 1 FROM _cog_hist h WHERE h.code = "{code_col}")'
        )

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        remaining = con.execute(
            f'SELECT COUNT(*) FROM {table} WHERE ("{commune_col}" IS NULL OR TRIM("{commune_col}") = \'\') '
            f'AND "{code_col}" IS NOT NULL AND TRIM("{code_col}") != \'\' AND "{code_col}" NOT LIKE \'99%\''
        ).fetchone()[0] - count

        if not count:
            con.execute("DROP TABLE IF EXISTS _cog_hist")
            return f"Aucune commune vide complétable ({remaining} code(s) français absent(s) du COG)."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, [commune_col]):
            con.execute(
                f"""
                WITH todo AS (
                    SELECT rowid AS rid, "{code_col}" AS code, CAST("{date_col}" AS DATE) AS d
                    FROM {table}
                    WHERE {condition}
                ),
                ranked AS (
                    SELECT t.rid, h.libelle,
                           row_number() OVER (
                               PARTITION BY t.rid
                               ORDER BY
                                   -- 1. libellé en vigueur à la date de l'événement
                                   CASE WHEN t.d >= h.debut AND (h.fin IS NULL OR t.d < h.fin)
                                        THEN 0 ELSE 1 END,
                                   -- 2. à défaut, le plus récent
                                   h.debut DESC
                           ) AS rn
                    FROM todo t
                    JOIN _cog_hist h ON h.code = t.code
                )
                UPDATE {table}
                SET "{commune_col}" = ranked.libelle,
                    "Updated" = TRUE
                FROM ranked
                WHERE ranked.rn = 1 AND {table}.rowid = ranked.rid
                """
            )

        con.execute("DROP TABLE IF EXISTS _cog_hist")
        return (
            f'{count} "{commune_col}" vide(s) complétée(s) depuis le COG INSEE ; '
            f"{remaining} restent vides (code français absent du COG)."
        )
