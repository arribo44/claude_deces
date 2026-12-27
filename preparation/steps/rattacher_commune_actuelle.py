from django import forms
from django.conf import settings

from core.duckdb_utils import rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step
from ._communes_common import REF_TABLE, load_communes, rows_source


@register_step
class RattacherCommuneActuelleStepHandler(BaseStepHandler):
    slug = "rattacher_commune_actuelle"
    category = "commune_naissance"
    label = "Rattacher les lieux à la commune et au département actuels"
    description = (
        "Ajoute, pour la naissance (préfixe \"db_\") et le décès (\"dd_\"), les colonnes "
        "\"code_actuel\", \"commune_actuelle\" et \"dept_actuel\" : la commune de 2025 qui "
        "correspond au code du fichier, en suivant les fusions et changements de département "
        "(COG INSEE). Ex. Clichy, codée 75024 avant 1968, est rattachée à 92024 (Hauts-de-"
        "Seine). Les arrondissements de Paris, Lyon et Marseille sont rattachés à leur ville. "
        "Les codes et communes d'origine ne sont pas modifiés. Vide à l'étranger, pour "
        "l'Algérie et pour les codes inconnus. Crée aussi la table \"ref_communes\"."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        communes = load_communes()

        con.execute(
            f"""
            CREATE OR REPLACE TABLE {REF_TABLE} (
                code VARCHAR, code_actuel VARCHAR, commune_actuelle VARCHAR, dept_actuel VARCHAR,
                latitude DOUBLE, longitude DOUBLE, source_coordonnees VARCHAR
            )
            """
        )
        source, data = rows_source(
            {"code": "VARCHAR", "code_actuel": "VARCHAR", "commune_actuelle": "VARCHAR", "dept_actuel": "VARCHAR"},
            [(code, *communes[code]) for code in sorted(communes)],
        )
        con.execute(
            f"""
            INSERT INTO {REF_TABLE} (code, code_actuel, commune_actuelle, dept_actuel)
            SELECT code, code_actuel, upper(strip_accents(commune_actuelle)), dept_actuel FROM {source}
            """,
            [data],
        )

        def columns(prefix):
            return [
                (f"{prefix}_{name}", f"ref_{prefix}.{name}")
                for name in ("code_actuel", "commune_actuelle", "dept_actuel")
            ]

        rebuild_table_with_columns(
            con,
            table,
            [
                ("db_dept_isocode_3166", columns("db")),
                ("dd_dept_isocode_3166", columns("dd")),
            ],
            joins=(
                f'LEFT JOIN {REF_TABLE} ref_db ON ref_db.code = {table}."code_insee_naissance" '
                f'LEFT JOIN {REF_TABLE} ref_dd ON ref_dd.code = {table}."code_insee_deces"'
            ),
        )

        parts = []
        for prefix, code_column, label in (
            ("db", "code_insee_naissance", "naissance"),
            ("dd", "code_insee_deces", "décès"),
        ):
            moved, unknown = con.execute(
                f"""
                SELECT COUNT(*) FILTER ("{prefix}_code_actuel" != "{code_column}"),
                       COUNT(*) FILTER ("{prefix}_code_actuel" IS NULL
                                        AND TRIM("{code_column}") != '' AND "{code_column}" NOT LIKE '99%')
                FROM {table}
                """
            ).fetchone()
            parts.append(f"{label} : {moved} code(s) rattaché(s) à une autre commune, {unknown} sans correspondance")
        return f"{len(communes)} codes de communes connus. " + " ; ".join(parts) + "."
