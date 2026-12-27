from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step
from .add_geo_columns import _abroad_code_to_continent, _strip_accents, load_country_names


@register_step
class NormalizePaysNaissanceStepHandler(BaseStepHandler):
    slug = "normalize_pays_naissance"
    category = "commune_naissance"
    label = "Normaliser le pays de naissance d'après le code pays INSEE (99xxx)"
    description = (
        "Pour les naissances à l'étranger (\"code_insee_naissance\" = code pays INSEE "
        "\"99xxx\" connu du référentiel pays.csv), remplace \"pays_naissance\" par le "
        "libellé courant du pays pour ce code, en majuscules sans accents — la même "
        "source que \"dd_pays\" côté décès. Corrige les variantes de saisie (\"(ITALIE)\", "
        "\"99ITALIE\", \"I TALIE\", \"R.F.A.\"), le générique \"AUTRES ÉTRANGER\" et les "
        "libellés en contradiction avec le code. Le libellé d'origine reste dans "
        "\"pays_naissance0\". Recalcule \"db_continent\" pour ces lignes. Rejouer ensuite "
        "\"Valoriser iso_commune / iso_pays / iso_continent\"."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        names = load_country_names(settings.COUNTRY_CODE_TABLE_PATH)
        continents = _abroad_code_to_continent(names)
        has_continent = "db_continent" in get_columns(con, table)

        con.execute(
            "CREATE OR REPLACE TEMP TABLE _pays_ref (code VARCHAR, pays VARCHAR, continent VARCHAR)"
        )
        con.executemany(
            "INSERT INTO _pays_ref VALUES (?, ?, ?)",
            [
                (code, _strip_accents(name).replace("\u2019", "'"), continents.get(code))
                for code, name in names.items()
                if code.startswith("99") and code != "99100"
            ],
        )

        diff = '"pays_naissance" IS DISTINCT FROM r.pays'
        if has_continent:
            diff += ' OR (r.continent IS NOT NULL AND "db_continent" IS DISTINCT FROM r.continent)'
        condition = (
            f'EXISTS (SELECT 1 FROM _pays_ref r WHERE r.code = "code_insee_naissance" AND ({diff}))'
        )

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        if not count:
            con.execute("DROP TABLE IF EXISTS _pays_ref")
            return "Aucun pays de naissance à normaliser."

        ensure_updated_column(con, table)
        columns = ["pays_naissance"] + (["db_continent"] if has_continent else [])

        continent_set = (
            ', "db_continent" = COALESCE(r.continent, "db_continent")' if has_continent else ""
        )
        with audit_step(con, table, condition, [], self.label, run_id, columns):
            con.execute(
                f"""
                UPDATE {table}
                SET "pays_naissance" = r.pays{continent_set},
                    "Updated" = TRUE
                FROM _pays_ref r
                WHERE r.code = {table}."code_insee_naissance" AND ({diff})
                """
            )

        con.execute("DROP TABLE IF EXISTS _pays_ref")
        return f"{count} pays de naissance normalisé(s) d'après le code pays INSEE."
