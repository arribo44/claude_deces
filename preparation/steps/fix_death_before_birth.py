from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step


@register_step
class FixDeathBeforeBirthStepHandler(BaseStepHandler):
    slug = "fix_death_before_birth_swap"
    category = "jour"
    label = "Corriger les dates naissance/décès inversées (échange)"
    description = (
        "Pour les enregistrements dont \"date_deces0\" est antérieure à \"date_naissance0\" "
        "(incohérence chronologique, vraisemblablement une inversion des deux champs à la "
        "saisie), échange les valeurs de \"date_naissance0\"/\"date_naissance\" avec "
        "\"date_deces0\"/\"date_deces\"."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()

        condition = '"date_deces" < "date_naissance"'
        params = []
        columns = ["date_naissance0", "date_deces0", "date_naissance", "date_deces"]

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return "Aucun enregistrement avec une date de décès antérieure à la naissance."

        ensure_updated_column(con, table)
        # La précision suit sa date (voir flag_dates_estimees.py).
        swap_precision = ""
        if {"db_precision", "dd_precision"} <= set(get_columns(con, table)):
            swap_precision = '"db_precision" = "dd_precision", "dd_precision" = "db_precision",'
            columns += ["db_precision", "dd_precision"]

        with audit_step(con, table, condition, params, self.label, run_id, columns):
            con.execute(
                f"""
                UPDATE {table}
                SET "date_naissance0" = "date_deces0",
                    "date_deces0" = "date_naissance0",
                    "date_naissance" = "date_deces",
                    "date_deces" = "date_naissance",
                    {swap_precision}
                    "Updated" = TRUE
                WHERE {condition}
                """
            )

        return (
            f"{count} enregistrement(s) avec décès antérieur à la naissance corrigé(s) par "
            "échange des deux dates."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
