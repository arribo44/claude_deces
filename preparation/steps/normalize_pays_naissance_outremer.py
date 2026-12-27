from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step
from .add_geo_columns import COUNTRY_TO_CONTINENT

GENERIC_FRANCE = "FRANCE OU ANCIENS TERRITOIRES FRANÇAIS"

# Préfixe de "code_insee_naissance" -> libellé "pays_naissance" de référence (le libellé
# majoritaire déjà présent dans les données, connu de COUNTRY_TO_CONTINENT).
TERRITORIES = {
    "971": "GUADELOUPE",
    "972": "MARTINIQUE",
    "973": "GUYANE",
    "974": "REUNION",
    "975": "SAINT PIERRE ET MIQUELON",
    "976": "MAYOTTE",
    "977": "SAINT-BARTHELEMY",
    "978": "SAINT-MARTIN",
    "985": "MAYOTTE",  # anciens codes de Mayotte (avant 2011)
    "986": "WALLIS ET FUTUNA",
    "987": "POLYNESIE FRANCAISE",
    "988": "NOUVELLE CALEDONIE",
}

# Libellés conservés tels quels en plus du libellé de référence : le générique France, et
# "GUADELOUPE" pour Saint-Barthélemy / Saint-Martin, rattachés à la Guadeloupe avant 2007.
ALSO_ACCEPTED = {"977": {"GUADELOUPE"}, "978": {"GUADELOUPE"}}

CONTINENT_FALLBACK = {"SAINT-BARTHELEMY": "Amérique", "SAINT-MARTIN": "Amérique"}


@register_step
class NormalizePaysNaissanceOutremerStepHandler(BaseStepHandler):
    slug = "normalize_pays_naissance_outremer"
    category = "commune_naissance"
    label = "Normaliser le pays de naissance des naissances en DOM / COM (d'après le code)"
    description = (
        "Pour les naissances en outre-mer (\"code_insee_naissance\" 971 à 978, 985 à 988), "
        "remplace les variantes de \"pays_naissance\" (\"REUNION(LA)\", \"97 REUNION\", "
        "\"98\", \"98MAYOTTE\", \"98735\", \"ST PIERRE ET MIQUELON\", libellé d'un autre "
        "territoire...) par le libellé de référence du territoire désigné par le code. "
        "Conserve le générique \"FRANCE OU ANCIENS TERRITOIRES FRANÇAIS\", ainsi que "
        "\"GUADELOUPE\" pour Saint-Barthélemy et Saint-Martin (rattachés à la Guadeloupe "
        "avant 2007). Met à jour \"db_continent\" pour les lignes modifiées."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        has_continent = "db_continent" in get_columns(con, table)

        rows = []
        for prefix, label in TERRITORIES.items():
            continent = COUNTRY_TO_CONTINENT.get(label) or CONTINENT_FALLBACK.get(label)
            rows.append((prefix, label, continent, label))
            rows.append((prefix, label, continent, GENERIC_FRANCE))
            for accepted in ALSO_ACCEPTED.get(prefix, ()):
                rows.append((prefix, label, continent, accepted))

        con.execute(
            "CREATE OR REPLACE TEMP TABLE _om_ref "
            "(prefix VARCHAR, pays VARCHAR, continent VARCHAR, accepted VARCHAR)"
        )
        con.executemany("INSERT INTO _om_ref VALUES (?, ?, ?, ?)", rows)
        con.execute(
            "CREATE OR REPLACE TEMP TABLE _om AS "
            "SELECT DISTINCT prefix, pays, continent FROM _om_ref"
        )

        condition = (
            "EXISTS (SELECT 1 FROM _om o WHERE o.prefix = substr(\"code_insee_naissance\", 1, 3)) "
            "AND NOT EXISTS (SELECT 1 FROM _om_ref r "
            "WHERE r.prefix = substr(\"code_insee_naissance\", 1, 3) "
            "AND r.accepted = \"pays_naissance\")"
        )

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        if not count:
            con.execute("DROP TABLE IF EXISTS _om; DROP TABLE IF EXISTS _om_ref")
            return "Aucun pays de naissance outre-mer à normaliser."

        ensure_updated_column(con, table)
        columns = ["pays_naissance"] + (["db_continent"] if has_continent else [])
        continent_set = (
            ', "db_continent" = COALESCE(o.continent, "db_continent")' if has_continent else ""
        )

        with audit_step(con, table, condition, [], self.label, run_id, columns):
            con.execute(
                f"""
                UPDATE {table}
                SET "pays_naissance" = o.pays{continent_set},
                    "Updated" = TRUE
                FROM _om o
                WHERE o.prefix = substr({table}."code_insee_naissance", 1, 3)
                  AND NOT EXISTS (
                      SELECT 1 FROM _om_ref r
                      WHERE r.prefix = o.prefix AND r.accepted = {table}."pays_naissance"
                  )
                """
            )

        con.execute("DROP TABLE IF EXISTS _om; DROP TABLE IF EXISTS _om_ref")
        return f"{count} pays de naissance outre-mer normalisé(s) d'après le code."
