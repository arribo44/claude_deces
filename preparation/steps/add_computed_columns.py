from django import forms

from core.duckdb_utils import rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step

# (nom_colonne, expression_sql) insérées juste après "sexe", dans cet ordre :
#  - age        : reprend la colonne "age" existante (DOUBLE), convertie en âge révolu entier
#                 (floor, pas round : on est majeur à 62 ans jusqu'à la veille de ses 63 ans).
#  - jour       : durée de vie en jours (date_deces - date_naissance).
#  - long_nom   : longueur du champ "nom".
#  - nbre_prenom : nombre de prénoms (tokens séparés par virgule dans "prenoms").
NEW_COLUMNS = [
    ("age", 'CAST(FLOOR("age") AS INTEGER)'),
    ("jour", "date_diff('day', \"date_naissance\", \"date_deces\")"),
    ("long_nom", 'LENGTH("nom")'),
    (
        "nbre_prenom",
        "CASE WHEN \"prenoms\" IS NULL OR TRIM(\"prenoms\") = '' "
        "THEN 0 ELSE len(str_split(\"prenoms\", ',')) END",
    ),
]


@register_step
class AddComputedColumnsStepHandler(BaseStepHandler):
    slug = "add_computed_columns"
    category = "administration"
    label = "Ajouter les colonnes calculées âge / jour / long_nom / nbre_prenom"
    description = (
        "Reconstruit la table pour placer, juste après \"sexe\" : \"age\" (INTEGER, âge "
        "révolu recalculé à partir de la colonne \"age\" existante), \"jour\" (INTEGER, "
        "nombre de jours vécus = date_deces - date_naissance), \"long_nom\" (INTEGER, "
        "longueur de \"nom\") et \"nbre_prenom\" (INTEGER, nombre de prénoms dans "
        "\"prenoms\"). Ré-exécutable sans risque : les colonnes sont recalculées à leur "
        "place, pas dupliquées."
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

        rebuild_table_with_columns(con, table, [("sexe", NEW_COLUMNS)])

        count_str = f"{row_count:,}".replace(",", " ")
        return (
            f'Colonnes "age" (INTEGER), "jour", "long_nom" et "nbre_prenom" calculées sur '
            f'{count_str} ligne(s), positionnées juste après "sexe".'
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
