from django import forms
from django.conf import settings

from core.duckdb_utils import attach_finale, get_columns

from ..qualite import verifier_qualite
from ..registry import BaseStepHandler, register_step

# Colonnes propres au suivi du nettoyage en PREP, sans intérêt en PROD.
EXCLUDED_COLUMNS = {"Updated"}


@register_step
class CopyDecesToProdStepHandler(BaseStepHandler):
    slug = "copy_deces_to_prod"
    category = "administration"
    label = "Copier la table deces nettoyée en PROD (base 1_FINALE)"
    description = (
        "Copie la table \"deces\" de la base de préparation (prep_deces.db) dans la base "
        "finale (DATA/DUCKDB/1_FINALE/deces.db), sous le nom \"DECES\", en remplaçant la "
        "version précédente. Toutes les colonnes sont copiées sauf \"Updated\" (suivi du "
        "nettoyage). Les lignes sont triées par date de décès pour accélérer les requêtes "
        "par période. À jouer en dernier, une fois le nettoyage terminé."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        source = settings.DUCKDB_TABLE_NAME
        target = settings.PROD_DECES_TABLE_NAME
        columns = [c for c in get_columns(con, source) if c not in EXCLUDED_COLUMNS]
        select_list = ", ".join(f'"{c}"' for c in columns)


        verifier_qualite(con)
        attach_finale(con)
        try:
            con.execute(
                f"""
                CREATE OR REPLACE TABLE finale."{target}" AS
                SELECT {select_list} FROM {source} ORDER BY "date_deces"
                """
            )
            src_count = con.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0]
            dst_count = con.execute(f'SELECT COUNT(*) FROM finale."{target}"').fetchone()[0]
        finally:
            con.execute("DETACH finale")

        if src_count != dst_count:
            raise RuntimeError(
                f"Copie incomplète : {src_count} lignes en PREP, {dst_count} en PROD."
            )

        count_str = f"{dst_count:,}".replace(",", " ")
        return f'{count_str} ligne(s) copiée(s) dans "{target}" (PROD), {len(columns)} colonnes.'
