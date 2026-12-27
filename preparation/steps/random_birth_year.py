from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import require_id_hash, stable_random_sql

PLACEHOLDER_VALUE = "10000000"
MIN_YEAR = 1900
MAX_YEAR = 1940


@register_step
class RandomBirthYearStepHandler(BaseStepHandler):
    slug = "random_birth_year"
    category = "jour"
    label = "Compléter les années de naissance inconnues (année aléatoire 1900-1940)"
    description = (
        "Pour les naissances dont la date brute est totalement inconnue "
        "(\"date_naissance0\" = \"10000000\"), tire aléatoirement une année entre 1900 et "
        "1940 et la reporte au format AAAA0000 (mois et jour restant à compléter par une "
        "étape ultérieure). Met à jour \"date_naissance\" avec le 1er juillet de cette année, "
        "en cohérence avec la convention déjà utilisée pour les dates de décès incomplètes."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        condition = '"date_naissance0" = ?'
        params = [PLACEHOLDER_VALUE]

        count = con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {condition}", params
        ).fetchone()[0]

        if not count:
            return f'Aucun enregistrement "date_naissance0" = "{PLACEHOLDER_VALUE}" à compléter.'

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["date_naissance0", "date_naissance"]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid,
                           CAST(floor({stable_random_sql(self.slug + ':annee')} * ({MAX_YEAR} - {MIN_YEAR} + 1)) + {MIN_YEAR} AS INTEGER) AS yr
                    FROM {table}
                    WHERE {condition}
                )
                UPDATE {table}
                SET "date_naissance0" = printf('%04d0000', to_fix.yr),
                    "date_naissance" = make_date(to_fix.yr, 7, 1),
                    "Updated" = TRUE
                FROM to_fix
                WHERE {table}.rowid = to_fix.rid
                """,
                params,
            )

        return (
            f'{count} date(s) de naissance totalement inconnue(s) ("{PLACEHOLDER_VALUE}") '
            f"complétée(s) par une année aléatoire entre {MIN_YEAR} et {MAX_YEAR} "
            '(format "AAAA0000").'
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
