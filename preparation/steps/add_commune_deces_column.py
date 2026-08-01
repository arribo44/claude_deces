from django import forms

from core.duckdb_utils import get_columns, rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step


@register_step
class AddCommuneDecesColumnStepHandler(BaseStepHandler):
    slug = "add_commune_deces_column"
    category = "administration"
    label = "Ajouter la colonne commune_deces"
    description = (
        "Reconstruit la table pour ajouter, juste après \"code_insee_deces\", la colonne "
        "\"commune_deces\" (VARCHAR, vide). Une étape distincte (catégorie \"Commune "
        "décès\") la remplit ensuite à partir du référentiel des communes françaises. "
        "Si la colonne existe déjà, ne fait rien : la reconstruire de nouveau écraserait "
        "les valeurs déjà renseignées par l'étape de remplissage."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()

        if "commune_deces" in get_columns(con, table):
            return 'La colonne "commune_deces" existe déjà : aucune reconstruction nécessaire.'

        row_count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        rebuild_table_with_columns(
            con,
            table,
            [
                ("code_insee_deces", [("commune_deces", "CAST(NULL AS VARCHAR)")]),
            ],
        )

        count_str = f"{row_count:,}".replace(",", " ")
        return f'Colonne "commune_deces" ajoutée après "code_insee_deces" ({count_str} ligne(s)).'

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
