from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import VALID_MONTHS_FOR_DAY_SQL, require_id_hash, stable_random_sql


class FixUnknownMonthStepHandler(BaseStepHandler):
    """Base commune : complète un mois inconnu ("00") quand le jour est déjà connu (colonne
    au format AAAA00JJ), par un mois aléatoire compatible avec ce jour (mois de 31/30/29/28
    jours, années bissextiles prises en compte pour le 29). Les jours hors plage 1-31 (déjà
    invalides en eux-mêmes) sont ignorés — ce n'est pas leur mois qui pose problème."""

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
            substr("{column}", 5, 2) = '00'
            AND substr("{column}", 7, 2) != '00'
            AND CAST(substr("{column}", 7, 2) AS INTEGER) BETWEEN 1 AND 31
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return f'Aucun mois à compléter dans "{column}" (aucun enregistrement au format AAAA00JJ).'

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [column, datetime_column]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid, "Id_HASH" AS h,
                           CAST(substr("{column}", 1, 4) AS INTEGER) AS yr,
                           CAST(substr("{column}", 7, 2) AS INTEGER) AS da
                    FROM {table}
                    WHERE {condition}
                ),
                with_month AS (
                    SELECT rid, h, yr, da, ({VALID_MONTHS_FOR_DAY_SQL}) AS valid_months
                    FROM to_fix
                ),
                with_pick AS (
                    SELECT rid, yr, da,
                        valid_months[CAST(floor({stable_random_sql(self.slug + ':mois', 'h')} * len(valid_months)) + 1 AS INTEGER)] AS mo
                    FROM with_month
                )
                UPDATE {table}
                SET "{column}" = printf('%04d%02d%02d', with_pick.yr, with_pick.mo, with_pick.da),
                    "{datetime_column}" = make_date(with_pick.yr, with_pick.mo, with_pick.da),
                    "Updated" = TRUE
                FROM with_pick
                WHERE {table}.rowid = with_pick.rid
                """
            )

        return (
            f'{count} mois inconnu(s) dans "{column}" (format AAAA00JJ) complété(s) par un '
            "mois aléatoire compatible avec le jour déjà connu."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class FixDeathUnknownMonthStepHandler(FixUnknownMonthStepHandler):
    slug = "fix_death_unknown_month"
    label = "Compléter les mois de décès inconnus (mois aléatoire)"
    description = (
        "Pour les décès dont le mois est inconnu mais le jour déjà connu (\"date_deces0\" au "
        "format AAAA00JJ), tire aléatoirement un mois compatible avec ce jour (jour 31 : "
        "mois de 31 jours uniquement, jour 30 : tous sauf février, jour 29 : tous sauf "
        "février une année non bissextile). Met à jour \"date_deces0\" et \"date_deces\"."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"


@register_step
class FixBirthUnknownMonthStepHandler(FixUnknownMonthStepHandler):
    slug = "fix_birth_unknown_month"
    label = "Compléter les mois de naissance inconnus (mois aléatoire)"
    description = (
        "Pour les naissances dont le mois est inconnu mais le jour déjà connu "
        "(\"date_naissance0\" au format AAAA00JJ), tire aléatoirement un mois compatible avec "
        "ce jour (jour 31 : mois de 31 jours uniquement, jour 30 : tous sauf février, jour "
        "29 : tous sauf février une année non bissextile). Met à jour \"date_naissance0\" et "
        "\"date_naissance\"."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"
