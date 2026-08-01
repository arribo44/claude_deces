from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import DAYS_IN_MONTH_SQL

# Mois ne comptant jamais 31 jours : avril, juin, septembre, novembre et février.
INVALID_31_MONTHS = ("02", "04", "06", "09", "11")


class FixInvalidDay31StepHandler(BaseStepHandler):
    """Base commune : corrige un jour 31 indiqué sur un mois qui n'a jamais 31 jours (avril,
    juin, septembre, novembre, février), en remplaçant le jour par le dernier jour valide de
    ce mois (30, ou 28/29 pour février selon l'année bissextile)."""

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
        months_list = ", ".join(f"'{m}'" for m in INVALID_31_MONTHS)

        condition = f"""
            substr("{column}", 7, 2) = '31' AND substr("{column}", 5, 2) IN ({months_list})
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return f'Aucun jour 31 erroné trouvé dans "{column}" (mois de moins de 31 jours).'

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [column, datetime_column]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid,
                           CAST(substr("{column}", 1, 4) AS INTEGER) AS yr,
                           CAST(substr("{column}", 5, 2) AS INTEGER) AS mo
                    FROM {table}
                    WHERE {condition}
                ),
                with_day AS (
                    SELECT rid, yr, mo, ({DAYS_IN_MONTH_SQL}) AS da
                    FROM to_fix
                )
                UPDATE {table}
                SET "{column}" = printf('%04d%02d%02d', with_day.yr, with_day.mo, with_day.da),
                    "{datetime_column}" = make_date(with_day.yr, with_day.mo, with_day.da),
                    "Updated" = TRUE
                FROM with_day
                WHERE {table}.rowid = with_day.rid
                """
            )

        return (
            f'{count} jour 31 erroné(s) dans "{column}" corrigé(s) par le dernier jour '
            "valide du mois concerné (30, ou 28/29 pour février selon l'année bissextile)."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class FixDeathInvalidDay31StepHandler(FixInvalidDay31StepHandler):
    slug = "fix_death_invalid_day31"
    label = "Corriger les jours 31 erronés (date de décès)"
    description = (
        "Pour les décès dont \"date_deces0\" indique le jour 31 sur un mois qui n'a jamais "
        "31 jours (avril, juin, septembre, novembre, février), corrige le jour au dernier "
        "jour valide de ce mois. Met à jour \"date_deces0\" et \"date_deces\"."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"


@register_step
class FixBirthInvalidDay31StepHandler(FixInvalidDay31StepHandler):
    slug = "fix_birth_invalid_day31"
    label = "Corriger les jours 31 erronés (date de naissance)"
    description = (
        "Pour les naissances dont \"date_naissance0\" indique le jour 31 sur un mois qui n'a "
        "jamais 31 jours (avril, juin, septembre, novembre, février), corrige le jour au "
        "dernier jour valide de ce mois. Met à jour \"date_naissance0\" et \"date_naissance\"."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"
