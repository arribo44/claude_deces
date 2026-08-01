from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step


@register_step
class FillCommuneDecesStepHandler(BaseStepHandler):
    slug = "fill_commune_deces"
    category = "commune_deces"
    label = "Compléter les communes de décès françaises (référentiel INSEE)"
    description = (
        "Pour les décès dont \"code_insee_deces\" existe dans le référentiel des communes "
        "françaises (COG INSEE, DATA/REFERENTIEL/france_communes_2025_geonames.csv), "
        "remplit ou met à jour \"commune_deces\" avec le libellé officiel de ce code "
        "(accents supprimés, majuscules). Nécessite que la colonne \"commune_deces\" "
        "existe déjà (étape \"Ajouter la colonne commune_deces\", catégorie "
        "Administration)."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()

        if "commune_deces" not in get_columns(con, table):
            raise ValueError(
                'La colonne "commune_deces" n\'existe pas. Exécutez d\'abord l\'étape '
                '"Ajouter la colonne commune_deces" (catégorie Administration).'
            )

        csv_path = str(settings.COMMUNES_GEONAMES_TABLE_PATH)

        condition = (
            '"code_insee_deces" IS NOT NULL AND "code_insee_deces" != \'\' '
            "AND EXISTS ("
            "SELECT 1 FROM read_csv(?, header=true) c "
            'WHERE c.COM = "code_insee_deces" '
            'AND upper(strip_accents(c.LIBELLE)) IS DISTINCT FROM "commune_deces"'
            ")"
        )
        params = [csv_path]

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}", params).fetchone()[0]

        if not count:
            return (
                "Aucune commune de décès à compléter (déjà à jour, ou code INSEE absent "
                "du référentiel)."
            )

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["commune_deces"]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT d.rowid AS rid, upper(strip_accents(c.LIBELLE)) AS new_name
                    FROM {table} d
                    JOIN read_csv(?, header=true) c ON c.COM = d."code_insee_deces"
                    WHERE d."code_insee_deces" IS NOT NULL AND d."code_insee_deces" != ''
                      AND upper(strip_accents(c.LIBELLE)) IS DISTINCT FROM d."commune_deces"
                )
                UPDATE {table}
                SET "commune_deces" = to_fix.new_name,
                    "Updated" = TRUE
                FROM to_fix
                WHERE {table}.rowid = to_fix.rid
                """,
                [csv_path],
            )

        return (
            f'{count} commune(s) de décès complétée(s)/mise(s) à jour selon le référentiel '
            'INSEE (code "code_insee_deces").'
        )

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
