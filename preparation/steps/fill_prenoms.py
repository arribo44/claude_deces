from django import forms
from django.conf import settings

from core.duckdb_utils import attach_finale

from ..qualite import verifier_qualite
from ..registry import BaseStepHandler, register_step
from ._prenoms_common import ensure_prenoms_table, fill_prenoms_from_deces


@register_step
class FillPrenomsStepHandler(BaseStepHandler):
    slug = "fill_prenoms"
    category = "nom_prenom"
    label = "Table PROD des PRENOMS"
    description = (
        "Pour l'année sélectionnée (\"fichier_origine\"), parcourt \"deces\" "
        "(prep_deces.db) et remplit la table \"PRENOMS\" (DATA/DUCKDB/1_FINALE/deces.db) : "
        "chaque prénom du champ \"prenoms\" (séparé par des virgules) donne une ligne pour "
        "l'événement naissance (EVT=\"DB\") et une pour le décès (EVT=\"DD\"), le premier "
        "prénom marqué LEVEL=\"P\", les suivants LEVEL=\"S\". Nécessite que la table "
        "\"PRENOMS\" existe déjà (étape \"Créer la table PRENOMS\", catégorie "
        "Administration). Ré-exécutable pour une année donnée : les lignes déjà générées "
        "pour ce \"FICHIER\" sont purgées puis régénérées."
    )

    def build_form(self, con, data=None, initial=None):
        years = [
            r[0]
            for r in con.execute(
                "SELECT DISTINCT fichier_origine FROM deces "
                "WHERE fichier_origine IS NOT NULL AND TRIM(fichier_origine) != '' "
                "ORDER BY 1"
            ).fetchall()
        ]
        choices = [(y, y) for y in years]

        class YearForm(forms.Form):
            annee = forms.ChoiceField(
                choices=choices,
                label="Année (fichier_origine)",
                widget=forms.Select(attrs={"class": "form-control"}),
            )

        return YearForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {"annee": form.cleaned_data["annee"]}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        annee = config.get("annee")
        if not annee:
            raise ValueError("Aucune année sélectionnée.")

        table = settings.PRENOMS_TABLE_NAME

        verifier_qualite(con)
        attach_finale(con)
        try:
            ensure_prenoms_table(con, "finale", table)

            fill_prenoms_from_deces(
                con,
                "finale",
                table,
                deces_where="fichier_origine = ?",
                deces_params=[annee],
                delete_where="FICHIER = ?",
                delete_params=[annee],
            )

            count = con.execute(
                f"SELECT COUNT(*) FROM finale.{table} WHERE FICHIER = ?", [annee]
            ).fetchone()[0]
        finally:
            con.execute("DETACH finale")

        count_str = f"{count:,}".replace(",", " ")
        return f'{count_str} ligne(s) générée(s) dans "{table}" pour l\'année {annee}.'
