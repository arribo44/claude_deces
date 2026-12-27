from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step


@register_step
class FixMissingNomFromPrenomsStepHandler(BaseStepHandler):
    slug = "fix_missing_nom_from_prenoms"
    category = "nom_prenom"
    label = "Déplacer le 2e prénom vers le nom (nom vide, 2 prénoms)"
    description = (
        "Pour les enregistrements dont \"nom\" est vide et \"prenoms\" contient exactement "
        "deux prénoms séparés par une virgule, conserve le premier prénom dans "
        "\"prenoms\" et déplace le second dans \"nom\"."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()

        condition = """
            ("nom" IS NULL OR TRIM("nom") = '')
            AND "prenoms" IS NOT NULL AND TRIM("prenoms") != ''
            AND len(string_split("prenoms", ',')) = 2
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return 'Aucun enregistrement à traiter ("nom" vide avec exactement 2 prénoms).'

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["nom", "prenoms"]):
            con.execute(
                f"""
                WITH split AS (
                    SELECT rowid AS rid,
                           TRIM(string_split("prenoms", ',')[1]) AS new_prenom,
                           TRIM(string_split("prenoms", ',')[2]) AS new_nom
                    FROM {table}
                    WHERE {condition}
                )
                UPDATE {table}
                SET "prenoms" = split.new_prenom,
                    "nom" = split.new_nom,
                    "Updated" = TRUE
                FROM split
                WHERE {table}.rowid = split.rid
                """
            )

        return (
            f'{count} enregistrement(s) corrigé(s) : 2e prénom déplacé vers "nom", '
            'premier prénom conservé dans "prenoms".'
        )

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
