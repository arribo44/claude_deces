from django import forms
from django.conf import settings

from core.duckdb_utils import attach_finale

from ..qualite import verifier_qualite
from ..registry import BaseStepHandler, register_step
from ._prenoms_common import ensure_prenoms_table, fill_prenoms_from_deces


TOUTES = "toutes"


@register_step
class FillPrenomsByDecadeStepHandler(BaseStepHandler):
    slug = "fill_prenoms_by_decade"
    category = "nom_prenom"
    label = "Table PROD des PRENOMS (décennie)"
    description = (
        "Identique à \"Table PROD des PRENOMS\", mais pour toute une décennie de "
        "\"fichier_origine\" en une seule exécution : parcourt \"deces\" (prep_deces.db) et "
        "remplit la table \"PRENOMS\" (DATA/DUCKDB/1_FINALE/deces.db) pour les 10 années de la "
        "décennie choisie. Nécessite que la table \"PRENOMS\" existe déjà (étape \"Créer la "
        "table PRENOMS\", catégorie Administration). Ré-exécutable pour une décennie donnée : "
        "les lignes déjà générées pour les \"FICHIER\" de cette décennie sont purgées puis "
        "régénérées. Le choix \"Toutes les années\" reconstruit la table entière à côté de "
        "l'ancienne, puis la remplace : à utiliser quand la chaîne est rejouée sur un nouveau "
        "fichier."
    )

    def build_form(self, con, data=None, initial=None):
        years = [
            int(r[0])
            for r in con.execute(
                "SELECT DISTINCT fichier_origine FROM deces "
                "WHERE fichier_origine IS NOT NULL AND TRIM(fichier_origine) != ''"
            ).fetchall()
        ]
        decades = sorted({(y // 10) * 10 for y in years})
        choices = [(TOUTES, "Toutes les années")] + [(str(d), f"{d}-{d + 9}") for d in decades]

        class DecadeForm(forms.Form):
            decade = forms.ChoiceField(
                choices=choices,
                label="Décennie (fichier_origine)",
                widget=forms.Select(attrs={"class": "form-control"}),
            )

        return DecadeForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {"decade": form.cleaned_data["decade"]}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        decade = config.get("decade")
        if not decade:
            raise ValueError("Aucune décennie sélectionnée.")
        if decade == TOUTES:
            return self._rebuild_all(con)
        decade = int(decade)
        decade_end = decade + 9

        table = settings.PRENOMS_TABLE_NAME

        verifier_qualite(con)
        attach_finale(con)
        try:
            ensure_prenoms_table(con, "finale", table)

            fill_prenoms_from_deces(
                con,
                "finale",
                table,
                deces_where=(
                    "TRY_CAST(fichier_origine AS INTEGER) BETWEEN ? AND ?"
                ),
                deces_params=[decade, decade_end],
                delete_where=(
                    "TRY_CAST(FICHIER AS INTEGER) BETWEEN ? AND ?"
                ),
                delete_params=[decade, decade_end],
            )

            count = con.execute(
                f"""
                SELECT COUNT(*) FROM finale.{table}
                WHERE TRY_CAST(FICHIER AS INTEGER) BETWEEN ? AND ?
                """,
                [decade, decade_end],
            ).fetchone()[0]
        finally:
            con.execute("DETACH finale")

        count_str = f"{count:,}".replace(",", " ")
        return (
            f'{count_str} ligne(s) générée(s) dans "{table}" pour la décennie '
            f"{decade}-{decade_end}."
        )

    @staticmethod
    def _rebuild_all(con) -> str:
        table = settings.PRENOMS_TABLE_NAME
        new_table = f"{table}_NOUVELLE"

        verifier_qualite(con)
        attach_finale(con)
        try:
            con.execute(f"DROP TABLE IF EXISTS finale.{new_table}")
            ensure_prenoms_table(con, "finale", new_table)
            years = [
                r[0]
                for r in con.execute(
                    "SELECT DISTINCT fichier_origine FROM deces ORDER BY 1 NULLS LAST"
                ).fetchall()
            ]
            # Par paquets d'années, pour limiter la mémoire nécessaire à chaque insertion.
            for i in range(0, len(years), 10):
                fill_prenoms_from_deces(
                    con,
                    "finale",
                    new_table,
                    deces_where="list_contains(?, coalesce(fichier_origine, ''))",
                    deces_params=[[y or "" for y in years[i : i + 10]]],
                    delete_where="FALSE",
                    delete_params=[],
                )
            count = con.execute(f"SELECT COUNT(*) FROM finale.{new_table}").fetchone()[0]
            # L'ancienne table reste en service jusqu'ici ; l'échange est atomique.
            con.execute("BEGIN")
            try:
                con.execute(f"DROP TABLE IF EXISTS finale.{table}")
                con.execute(f"ALTER TABLE finale.{new_table} RENAME TO {table}")
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        finally:
            con.execute("DETACH finale")

        count_str = f"{count:,}".replace(",", " ")
        return f'Table "{table}" entièrement reconstruite : {count_str} ligne(s), {len(years)} année(s).'
