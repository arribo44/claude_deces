from django import forms

from core.duckdb_utils import table_exists

from ..registry import BaseStepHandler, register_step
from ._communes_common import REF_TABLE, load_communes, load_coordinates, rows_source


@register_step
class CompleterCoordonneesStepHandler(BaseStepHandler):
    slug = "completer_coordonnees"
    category = "administration"
    label = "Compléter les coordonnées des communes et arrondissements"
    description = (
        "Renseigne latitude et longitude dans \"ref_communes\" (GeoNames), y compris pour les "
        "arrondissements de Paris, Lyon et Marseille et pour les anciens codes, situés à "
        "défaut au point de leur commune actuelle (colonne \"source_coordonnees\"). À jouer "
        "avant \"Calculer la distance naissance/décès\", qui utilise ces coordonnées."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        if not table_exists(con, REF_TABLE):
            raise ValueError(
                "Table \"ref_communes\" absente : exécutez d'abord l'étape \"Rattacher les lieux "
                "à la commune et au département actuels\"."
            )
        coordinates = load_coordinates(load_communes())
        source, data = rows_source(
            {"code": "VARCHAR", "latitude": "DOUBLE", "longitude": "DOUBLE", "source": "VARCHAR"},
            [(code, *position) for code, position in coordinates.items()],
        )
        con.execute(
            f"""
            UPDATE {REF_TABLE}
            SET latitude = c.latitude, longitude = c.longitude, source_coordonnees = c.source
            FROM {source} c
            WHERE {REF_TABLE}.code = c.code
            """,
            [data],
        )
        rows = con.execute(
            f"SELECT coalesce(source_coordonnees, 'sans coordonnées'), COUNT(*) FROM {REF_TABLE} "
            "GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
        return "Coordonnées des codes communes : " + ", ".join(f"{label} {n}" for label, n in rows) + "."
