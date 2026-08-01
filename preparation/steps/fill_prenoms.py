from django import forms
from django.conf import settings

from ..registry import BaseStepHandler, register_step
from ._prenoms_common import ensure_prenoms_table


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

        finale_path = str(settings.DUCKDB_FINALE_PATH).replace("'", "''")
        table = settings.PRENOMS_TABLE_NAME

        con.execute(f"ATTACH '{finale_path}' AS finale")
        try:
            ensure_prenoms_table(con, "finale", table)

            con.execute(f"DELETE FROM finale.{table} WHERE FICHIER = ?", [annee])

            con.execute(
                f"""
                INSERT INTO finale.{table} (EVT, LEVEL, SEXE, "DATE", code_dpt, PAYS, PRENOM, FICHIER)
                WITH split AS (
                    SELECT
                        sexe, date_naissance, date_deces, db_code_dept, dd_code_dept,
                        pays_naissance, dd_pays, fichier_origine,
                        TRIM(unnest(string_split(prenoms, ','))) AS prenom,
                        generate_subscripts(string_split(prenoms, ','), 1) AS idx
                    FROM deces
                    WHERE fichier_origine = ?
                      AND prenoms IS NOT NULL AND TRIM(prenoms) != ''
                )
                SELECT 'DB', CASE WHEN idx = 1 THEN 'P' ELSE 'S' END, sexe, CAST(date_naissance AS DATE),
                       db_code_dept, pays_naissance, prenom, fichier_origine
                FROM split
                UNION ALL
                SELECT 'DD', CASE WHEN idx = 1 THEN 'P' ELSE 'S' END, sexe, CAST(date_deces AS DATE),
                       dd_code_dept, dd_pays, prenom, fichier_origine
                FROM split
                """,
                [annee],
            )

            count = con.execute(
                f"SELECT COUNT(*) FROM finale.{table} WHERE FICHIER = ?", [annee]
            ).fetchone()[0]
        finally:
            con.execute("DETACH finale")

        count_str = f"{count:,}".replace(",", " ")
        return f'{count_str} ligne(s) générée(s) dans "{table}" pour l\'année {annee}.'
