from django import forms

from core.duckdb_utils import get_columns

from ..registry import BaseStepHandler, register_step

# "date_naissance" et "date_deces" (les colonnes TIMESTAMP, dérivées de date_naissance0/
# date_deces0) sont volontairement exclues : elles sont utilisées directement par une
# douzaine d'autres étapes de préparation et par les diagnostics "Date de naissance/décès au
# format incorrect". Les supprimer casserait leur ré-exécution jusqu'au prochain import.
COLUMNS_TO_DROP = ["numero_acte_deces", "flou_date_naissance"]


@register_step
class DropUnusedColumnsStepHandler(BaseStepHandler):
    slug = "drop_unused_columns"
    category = "administration"
    label = "Supprimer les colonnes inutilisées (numero_acte_deces, flou_date_naissance)"
    description = (
        "Supprime les colonnes \"numero_acte_deces\" et \"flou_date_naissance\", non "
        "utilisées ailleurs dans l'application. \"date_naissance\" et \"date_deces\" "
        "(colonnes TIMESTAMP) sont volontairement conservées : une douzaine d'autres étapes "
        "de préparation ainsi que les diagnostics de dates s'appuient dessus, et leur "
        "suppression casserait leur ré-exécution jusqu'au prochain import. Ré-exécutable "
        "sans risque (ignore les colonnes déjà absentes)."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        existing = set(get_columns(con, table))
        to_drop = [c for c in COLUMNS_TO_DROP if c in existing]

        if not to_drop:
            return "Aucune colonne à supprimer (déjà absentes)."

        for column in to_drop:
            con.execute(f'ALTER TABLE {table} DROP COLUMN "{column}"')

        return f'Colonne(s) supprimée(s) : {", ".join(to_drop)}.'

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
