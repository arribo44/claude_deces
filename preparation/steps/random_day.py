from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import DAYS_IN_MONTH_SQL, require_id_hash, stable_random_sql

DAY_ONLY_UNKNOWN_PATTERN = r"[0-9]{4}(0[1-9]|1[0-2])00"


class RandomDayStepHandler(BaseStepHandler):
    """Base commune : complète un jour de mois inconnu ("00") quand l'année et le mois sont
    valides (colonne au format AAAAMM00), par un jour aléatoire cohérent avec ce mois et
    cette année (mois de 28/29/30/31 jours, années bissextiles prises en compte)."""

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
        condition = f'"{self.date_column}" SIMILAR TO ?'
        params = [DAY_ONLY_UNKNOWN_PATTERN]

        count = con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {condition}", params
        ).fetchone()[0]

        if not count:
            return (
                f'Aucun jour à compléter dans "{self.date_column}" '
                "(aucun enregistrement au format AAAAMM00)."
            )

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [self.date_column, self.datetime_column]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid, "Id_HASH" AS h,
                           CAST(substr("{self.date_column}", 1, 4) AS INTEGER) AS yr,
                           CAST(substr("{self.date_column}", 5, 2) AS INTEGER) AS mo
                    FROM {table}
                    WHERE {condition}
                ),
                with_day AS (
                    SELECT rid, yr, mo,
                        CAST(floor({stable_random_sql(self.slug + ':jour', 'h')} * ({DAYS_IN_MONTH_SQL})) + 1 AS INTEGER) AS da
                    FROM to_fix
                )
                UPDATE {table}
                SET "{self.date_column}" = printf('%04d%02d%02d', with_day.yr, with_day.mo, with_day.da),
                    "{self.datetime_column}" = make_date(with_day.yr, with_day.mo, with_day.da),
                    "Updated" = TRUE
                FROM with_day
                WHERE {table}.rowid = with_day.rid
                """,
                params,
            )

        return (
            f'{count} jour(s) inconnu(s) dans "{self.date_column}" (format AAAAMM00) '
            "complété(s) par un jour aléatoire cohérent avec le mois et l'année."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class RandomDeathDayStepHandler(RandomDayStepHandler):
    slug = "random_death_day"
    label = "Compléter les jours de décès inconnus (jour aléatoire)"
    description = (
        "Pour les décès dont seul le jour est inconnu (\"date_deces0\" au format AAAAMM00, "
        "année et mois valides), tire aléatoirement un jour valide pour ce mois et cette "
        "année (mois de 28/29/30/31 jours et années bissextiles pris en compte). Met à jour "
        "\"date_deces0\" et \"date_deces\" en conséquence."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"


@register_step
class RandomBirthDayStepHandler(RandomDayStepHandler):
    slug = "random_birth_day"
    label = "Compléter les jours de naissance inconnus (jour aléatoire)"
    description = (
        "Pour les naissances dont seul le jour est inconnu (\"date_naissance0\" au format "
        "AAAAMM00, année et mois valides), tire aléatoirement un jour valide pour ce mois et "
        "cette année (mois de 28/29/30/31 jours et années bissextiles pris en compte). Met à "
        "jour \"date_naissance0\" et \"date_naissance\" en conséquence."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"
