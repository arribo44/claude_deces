from django import forms

from core.duckdb_utils import get_columns, rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step

NEW_COLUMNS = ["iso_commune", "iso_pays", "iso_continent", "Distance"]


@register_step
class AddIsoDistanceColumnsStepHandler(BaseStepHandler):
    slug = "add_iso_distance_columns"
    category = "administration"
    label = "Ajouter les colonnes iso_commune / iso_pays / iso_continent / Distance"
    description = (
        "Reconstruit la table pour ajouter, juste après \"Id_HASH\", quatre colonnes "
        "INTEGER vides : \"iso_commune\", \"iso_pays\" et \"iso_continent\" (0 = "
        "différent, 1 = identique entre naissance et décès, 2 = inconnu — valorisées par "
        "une étape distincte) et \"Distance\" (distance à vol d'oiseau en km entre les "
        "communes de naissance et de décès, calculée par une autre étape distincte). Si "
        "les colonnes existent déjà, ne fait rien : les reconstruire de nouveau "
        "écraserait les valeurs déjà calculées."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        existing = get_columns(con, table)

        if all(c in existing for c in NEW_COLUMNS):
            return "Les colonnes existent déjà : aucune reconstruction nécessaire."

        row_count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        rebuild_table_with_columns(
            con,
            table,
            [
                (
                    "Id_HASH",
                    [
                        ("iso_commune", "CAST(NULL AS INTEGER)"),
                        ("iso_pays", "CAST(NULL AS INTEGER)"),
                        ("iso_continent", "CAST(NULL AS INTEGER)"),
                        ("Distance", "CAST(NULL AS INTEGER)"),
                    ],
                ),
            ],
        )

        count_str = f"{row_count:,}".replace(",", " ")
        return (
            f'Colonnes "iso_commune", "iso_pays", "iso_continent" et "Distance" ajoutées '
            f'après "Id_HASH" ({count_str} ligne(s)).'
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
