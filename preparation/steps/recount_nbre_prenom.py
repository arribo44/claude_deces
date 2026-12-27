from django import forms
from django.conf import settings

from core.duckdb_utils import ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step

# Même formule que add_computed_columns.py (NEW_COLUMNS), pour rester cohérent.
NBRE_PRENOM_SQL = (
    "CASE WHEN \"prenoms\" IS NULL OR TRIM(\"prenoms\") = '' "
    "THEN 0 ELSE len(str_split(\"prenoms\", ',')) END"
)


@register_step
class RecountNbrePrenomStepHandler(BaseStepHandler):
    slug = "recount_nbre_prenom"
    category = "nom_prenom"
    label = "Recompter le nombre de prénoms (nbre_prenom)"
    description = (
        "Recalcule \"nbre_prenom\" (nombre de prénoms séparés par une virgule dans "
        "\"prenoms\") pour les seuls enregistrements où la valeur stockée ne correspond "
        "plus à \"prenoms\" actuel — utile après une étape qui modifie \"prenoms\" (ex. "
        "\"Déplacer le 2e prénom vers le nom\"), sans reconstruire toute la table comme le "
        "fait \"Ajouter les colonnes calculées âge / jour / long_nom / nbre_prenom\". "
        "Nécessite que la colonne \"nbre_prenom\" existe déjà."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()

        if "nbre_prenom" not in get_columns(con, table):
            raise ValueError(
                'La colonne "nbre_prenom" n\'existe pas. Exécutez d\'abord l\'étape '
                '"Ajouter les colonnes calculées âge / jour / long_nom / nbre_prenom".'
            )

        condition = f'"nbre_prenom" IS DISTINCT FROM ({NBRE_PRENOM_SQL})'

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return 'Aucun enregistrement à recompter : "nbre_prenom" déjà à jour.'

        ensure_updated_column(con, table)

        # Colonne(s) entièrement recalculable(s) : pas d'audit ligne à ligne (voir registry.py).
        con.execute(
            f"""
            UPDATE {table}
            SET "nbre_prenom" = ({NBRE_PRENOM_SQL}),
                "Updated" = TRUE
            WHERE {condition}
            """
        )

        return f'{count} enregistrement(s) recompté(s) pour "nbre_prenom".'

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
