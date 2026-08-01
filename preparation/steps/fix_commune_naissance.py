from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step


@register_step
class FixCommuneNaissanceStepHandler(BaseStepHandler):
    slug = "fix_commune_naissance"
    category = "commune_naissance"
    label = "Corriger les communes de naissance incorrectes (référentiel INSEE)"
    description = (
        "Pour les naissances dont \"code_insee_naissance\" existe dans le référentiel des "
        "communes françaises (COG INSEE, DATA/REFERENTIEL/france_communes_2025_geonames.csv), "
        "remplace \"commune_naissance\" par le libellé officiel de ce code (accents "
        "supprimés, majuscules, comme le reste de la colonne). Le référentiel fait foi y "
        "compris pour les communes renommées ou fusionnées depuis la naissance."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        csv_path = str(settings.COMMUNES_GEONAMES_TABLE_PATH)

        condition = (
            '"code_insee_naissance" IS NOT NULL AND "code_insee_naissance" != \'\' '
            "AND EXISTS ("
            "SELECT 1 FROM read_csv(?, header=true) c "
            'WHERE c.COM = "code_insee_naissance" '
            'AND upper(strip_accents(c.LIBELLE)) != "commune_naissance"'
            ")"
        )
        params = [csv_path]

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}", params).fetchone()[0]

        if not count:
            return (
                "Aucune commune de naissance à corriger (toutes conformes au référentiel, "
                "ou code INSEE absent du référentiel)."
            )

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["commune_naissance"]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT d.rowid AS rid, upper(strip_accents(c.LIBELLE)) AS new_name
                    FROM {table} d
                    JOIN read_csv(?, header=true) c ON c.COM = d."code_insee_naissance"
                    WHERE d."code_insee_naissance" IS NOT NULL AND d."code_insee_naissance" != ''
                      AND upper(strip_accents(c.LIBELLE)) != d."commune_naissance"
                )
                UPDATE {table}
                SET "commune_naissance" = to_fix.new_name,
                    "Updated" = TRUE
                FROM to_fix
                WHERE {table}.rowid = to_fix.rid
                """,
                [csv_path],
            )

        return (
            f'{count} commune(s) de naissance corrigée(s) selon le référentiel INSEE '
            '(code "code_insee_naissance").'
        )

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
