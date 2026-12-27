from django import forms
from django.conf import settings

from core.duckdb_utils import ensure_updated_column, get_columns, table_exists

from ..registry import BaseStepHandler, register_step
from ._communes_common import REF_TABLE

REQUIRED_COLUMNS = {"iso_commune", "Distance", "code_insee_naissance", "code_insee_deces"}

# Formule de haversine (distance à vol d'oiseau, rayon terrestre moyen 6371 km). LEAST/
# GREATEST bornent l'argument de acos() à [-1, 1] pour éviter une erreur de domaine due aux
# imprécisions flottantes sur des points identiques ou très proches.
HAVERSINE_SQL = """
    CAST(ROUND(6371 * acos(LEAST(1.0, GREATEST(-1.0,
        cos(radians(b.latitude)) * cos(radians(dd.latitude)) * cos(radians(dd.longitude - b.longitude))
        + sin(radians(b.latitude)) * sin(radians(dd.latitude))
    )))) AS INTEGER)
"""


def _has_coords_condition(code_column: str) -> str:
    return f"""
        "{code_column}" IN (
            SELECT code FROM {REF_TABLE} WHERE latitude IS NOT NULL AND longitude IS NOT NULL
        )
    """


@register_step
class FillDistanceStepHandler(BaseStepHandler):
    slug = "fill_distance"
    category = "administration"
    label = "Calculer la distance naissance/décès (communes françaises différentes)"
    description = (
        "Pour les décès dont \"iso_commune\" = 0 (naissance et décès dans des communes "
        "françaises différentes) et \"Distance\" encore vide, calcule la distance à vol "
        "d'oiseau en kilomètres (formule de haversine) entre les coordonnées des deux "
        "communes issues de la table \"ref_communes\" (étape \"Compléter les coordonnées des "
        "communes et arrondissements\"). Nécessite la colonne "
        "\"Distance\" déjà créée et \"iso_commune\" déjà valorisée."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        missing = REQUIRED_COLUMNS - set(get_columns(con, table))
        if missing:
            raise ValueError(
                f"Colonne(s) manquante(s) : {', '.join(sorted(missing))}. Exécutez d'abord "
                '"Ajouter les colonnes iso_commune / iso_pays / iso_continent / Distance", '
                'puis "Valoriser iso_commune / iso_pays / iso_continent".'
            )

        if not table_exists(con, REF_TABLE):
            raise ValueError(
                'Table "ref_communes" absente : exécutez d\'abord les étapes qui rattachent les '
                "communes actuelles et complètent les coordonnées."
            )

        # Une distance n'a de sens qu'entre deux communes différentes.
        con.execute(f'UPDATE {table} SET "Distance" = NULL WHERE "iso_commune" = 1 AND "Distance" IS NOT NULL')

        condition = (
            '"iso_commune" = 0 AND "Distance" IS NULL '
            f"AND {_has_coords_condition('code_insee_naissance')} "
            f"AND {_has_coords_condition('code_insee_deces')}"
        )

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return (
                "Aucune distance à calculer (aucun enregistrement avec iso_commune=0 et "
                "Distance vide disposant de coordonnées pour les deux communes)."
            )

        ensure_updated_column(con, table)

        # Colonne(s) entièrement recalculable(s) : pas d'audit ligne à ligne (voir registry.py).
        con.execute(
            f"""
            WITH to_fix AS (
                SELECT d.rowid AS rid, {HAVERSINE_SQL} AS dist
                FROM {table} d
                JOIN {REF_TABLE} b ON b.code = d."code_insee_naissance"
                JOIN {REF_TABLE} dd ON dd.code = d."code_insee_deces"
                WHERE d."iso_commune" = 0 AND d."Distance" IS NULL
                  AND b.latitude IS NOT NULL AND b.longitude IS NOT NULL
                  AND dd.latitude IS NOT NULL AND dd.longitude IS NOT NULL
            )
            UPDATE {table}
            SET "Distance" = to_fix.dist,
                "Updated" = TRUE
            FROM to_fix
            WHERE {table}.rowid = to_fix.rid
            """
        )

        count_str = f"{count:,}".replace(",", " ")
        return f"{count_str} distance(s) calculée(s) (en km, à vol d'oiseau)."

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
