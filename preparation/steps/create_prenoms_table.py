from django import forms
from django.conf import settings

from ..registry import BaseStepHandler, register_step
from ._prenoms_common import ensure_prenoms_table


@register_step
class CreatePrenomsTableStepHandler(BaseStepHandler):
    slug = "create_prenoms_table"
    category = "administration"
    label = "Créer la table PRENOMS (base 1_FINALE)"
    description = (
        "Crée, si elle n'existe pas déjà, la table \"PRENOMS\" dans la base DuckDB "
        "DATA/DUCKDB/1_FINALE/deces.db : une ligne par prénom (premier ou suivant) et par "
        "événement (naissance ou décès). Colonnes : EVT (\"DB\" naissance / \"DD\" décès), "
        "LEVEL (\"P\" premier prénom / \"S\" prénom suivant), SEXE (\"M\"/\"F\"), DATE (type "
        "DATE, format AAAA-MM-JJ, sans heure), code_dpt, PAYS, PRENOM, FICHIER (année "
        "source, ex. \"1970\"). Une étape distincte (catégorie \"Nom / Prénom\") la remplit "
        "ensuite depuis prep_deces.db. Si la table existe déjà avec une colonne \"DATE\" "
        "encore au format TIMESTAMP (ancienne version), la convertit en DATE sans perte de "
        "données (l'heure était toujours à 00:00:00). Ne touche pas aux autres données déjà "
        "présentes."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        settings.DUCKDB_FINALE_DIR.mkdir(parents=True, exist_ok=True)
        finale_path = str(settings.DUCKDB_FINALE_PATH).replace("'", "''")
        table = settings.PRENOMS_TABLE_NAME

        con.execute(f"ATTACH '{finale_path}' AS finale")
        try:
            ensure_prenoms_table(con, "finale", table)
        finally:
            con.execute("DETACH finale")

        return f'Table "{table}" prête dans {settings.DUCKDB_FINALE_PATH} (colonne "DATE" au format AAAA-MM-JJ).'
