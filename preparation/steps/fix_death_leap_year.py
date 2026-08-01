from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import FEB_MAX_DAY_SQL


class FixLeapYearErrorStepHandler(BaseStepHandler):
    """Base commune : corrige tout jour de février excédant le dernier jour valide pour
    l'année concernée (29 sur une année non bissextile, 30, ou toute autre valeur
    aberrante), en le remplaçant par ce dernier jour valide (28, ou 29 une année
    bissextile). Un 29 février sur une année bissextile n'est jamais modifié."""

    category = "jour"
    date_column: str = ""
    datetime_column: str = ""

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        column = self.date_column
        datetime_column = self.datetime_column

        condition = f"""
            substr("{column}", 5, 2) = '02'
            AND substr("{column}", 7, 2) != '00'
            AND CAST(substr("{column}", 7, 2) AS INTEGER) > CASE
                WHEN (CAST(substr("{column}", 1, 4) AS INTEGER) % 4 = 0
                      AND CAST(substr("{column}", 1, 4) AS INTEGER) % 100 != 0)
                     OR CAST(substr("{column}", 1, 4) AS INTEGER) % 400 = 0
                THEN 29 ELSE 28
            END
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return f'Aucun jour de février erroné trouvé dans "{column}".'

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [column, datetime_column]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid, CAST(substr("{column}", 1, 4) AS INTEGER) AS yr
                    FROM {table}
                    WHERE {condition}
                ),
                with_day AS (
                    SELECT rid, yr, ({FEB_MAX_DAY_SQL}) AS da
                    FROM to_fix
                )
                UPDATE {table}
                SET "{column}" = printf('%04d02%02d', with_day.yr, with_day.da),
                    "{datetime_column}" = make_date(with_day.yr, 2, with_day.da),
                    "Updated" = TRUE
                FROM with_day
                WHERE {table}.rowid = with_day.rid
                """
            )

        return (
            f'{count} jour de février erroné(s) dans "{column}" corrigé(s) par le dernier '
            "jour valide de février pour l'année concernée (28, ou 29 une année bissextile)."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class FixDeathLeapYearErrorStepHandler(FixLeapYearErrorStepHandler):
    slug = "fix_death_leap_year_error"
    label = "Corriger les jours de février erronés (date de décès)"
    description = (
        "Pour les décès dont \"date_deces0\" indique un jour de février invalide pour "
        "l'année concernée (29 sur une année non bissextile, 30, ou toute autre valeur "
        "aberrante), corrige le jour au dernier jour valide de février (28, ou 29 une année "
        "bissextile). Met à jour \"date_deces0\" et \"date_deces\" en conséquence."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"


@register_step
class FixBirthLeapYearErrorStepHandler(FixLeapYearErrorStepHandler):
    slug = "fix_birth_leap_year_error"
    label = "Corriger les jours de février erronés (date de naissance)"
    description = (
        "Pour les naissances dont \"date_naissance0\" indique un jour de février invalide "
        "pour l'année concernée (29 sur une année non bissextile, 30, ou toute autre valeur "
        "aberrante), corrige le jour au dernier jour valide de février (28, ou 29 une année "
        "bissextile). Met à jour \"date_naissance0\" et \"date_naissance\" en conséquence."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"
