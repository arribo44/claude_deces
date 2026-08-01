from django import forms

from core.duckdb_utils import rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step


def _day_name_sql(date_column: str) -> str:
    """Nom du jour de la semaine en français à partir de isodow() (1=lundi ... 7=dimanche)."""
    return (
        f'CASE isodow("{date_column}") '
        "WHEN 1 THEN 'Lundi' WHEN 2 THEN 'Mardi' WHEN 3 THEN 'Mercredi' "
        "WHEN 4 THEN 'Jeudi' WHEN 5 THEN 'Vendredi' WHEN 6 THEN 'Samedi' "
        "WHEN 7 THEN 'Dimanche' END"
    )


def _week_number_sql(date_column: str) -> str:
    return f"CAST(date_part('week', \"{date_column}\") AS INTEGER)"


@register_step
class AddWeekColumnsStepHandler(BaseStepHandler):
    slug = "add_week_columns"
    category = "administration"
    label = "Ajouter les colonnes jour de semaine / numéro de semaine (naissance et décès)"
    description = (
        "Reconstruit la table pour placer, juste après \"date_naissance0\" : "
        "\"db_lib_jour\" (VARCHAR, jour de la semaine de la naissance en toutes lettres, "
        "ex. \"Lundi\") et \"db_week\" (INTEGER, numéro de semaine ISO). Place de même, "
        "juste après \"date_deces0\" : \"dd_lib_jour\" et \"dd_week\", calculés sur la date "
        "de décès. Ré-exécutable sans risque : les colonnes sont recalculées à leur place, "
        "pas dupliquées."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        row_count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        rebuild_table_with_columns(
            con,
            table,
            [
                (
                    "date_naissance0",
                    [
                        ("db_lib_jour", _day_name_sql("date_naissance")),
                        ("db_week", _week_number_sql("date_naissance")),
                    ],
                ),
                (
                    "date_deces0",
                    [
                        ("dd_lib_jour", _day_name_sql("date_deces")),
                        ("dd_week", _week_number_sql("date_deces")),
                    ],
                ),
            ],
        )

        count_str = f"{row_count:,}".replace(",", " ")
        return (
            f'Colonnes "db_lib_jour"/"db_week" (après "date_naissance0") et '
            f'"dd_lib_jour"/"dd_week" (après "date_deces0") calculées sur {count_str} '
            "ligne(s)."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
