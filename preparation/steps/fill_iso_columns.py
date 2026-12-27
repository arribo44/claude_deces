from django import forms
from django.conf import settings

from core.duckdb_utils import ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step

REQUIRED_COLUMNS = {
    "iso_commune",
    "iso_pays",
    "iso_continent",
    "code_insee_naissance",
    "code_insee_deces",
    "db_code_actuel",
    "dd_code_actuel",
    "pays_naissance",
    "dd_pays",
    "db_continent",
    "dd_continent",
}

# "pays_naissance" vaut souvent le générique "FRANCE OU ANCIENS TERRITOIRES FRANÇAIS" (y
# compris pour les DOM), alors que "dd_pays" (calculé par add_geo_columns.py) normalise déjà
# tout décès en France/DOM à la valeur unique "FRANCE" : on applique la même normalisation
# côté naissance (via le code INSEE, comme _death_country_sql) pour rendre la comparaison
# valide.
BIRTH_COUNTRY_SQL = """
    CASE
        WHEN "code_insee_naissance" IS NULL OR TRIM("code_insee_naissance") = '' THEN NULL
        WHEN substr("code_insee_naissance", 1, 2) != '99' THEN 'FRANCE'
        ELSE "pays_naissance"
    END
"""

# Comparaison sur la commune actuelle : une même ville peut porter plusieurs codes (Clichy : 75024
# puis 92024), et Paris, Lyon et Marseille ont en plus un code par arrondissement.
ISO_COMMUNE_SQL = """
    CASE
        WHEN "code_insee_naissance" IS NULL OR TRIM("code_insee_naissance") = ''
          OR "code_insee_deces" IS NULL OR TRIM("code_insee_deces") = '' THEN 2
        WHEN coalesce("db_code_actuel", "code_insee_naissance")
           = coalesce("dd_code_actuel", "code_insee_deces") THEN 1
        ELSE 0
    END
"""

ISO_PAYS_SQL = f"""
    CASE
        WHEN ({ISO_COMMUNE_SQL}) = 1 THEN 1
        WHEN ({BIRTH_COUNTRY_SQL}) IS NULL OR "dd_pays" IS NULL THEN 2
        WHEN upper(strip_accents({BIRTH_COUNTRY_SQL})) = upper(strip_accents("dd_pays")) THEN 1
        ELSE 0
    END
"""

# Même code INSEE des deux côtés (iso_commune=1) garantit trivialement le même pays et le
# même continent — court-circuite la comparaison textuelle, plus fragile (ex. libellé pays
# historique différent d'un côté et de l'autre pour un même code, "SERBIE ET MONTENEGRO"
# vs "Serbie" après la scission de 2006 : même code, même pays, mais textes différents).
ISO_CONTINENT_SQL = f"""
    CASE
        WHEN ({ISO_COMMUNE_SQL}) = 1 THEN 1
        WHEN "db_continent" IS NULL OR "dd_continent" IS NULL THEN 2
        WHEN "db_continent" = "dd_continent" THEN 1
        ELSE 0
    END
"""


@register_step
class FillIsoColumnsStepHandler(BaseStepHandler):
    slug = "fill_iso_columns"
    category = "administration"
    label = "Valoriser iso_commune / iso_pays / iso_continent"
    description = (
        "Remplit \"iso_commune\" (naissance et décès dans la même commune actuelle, "
        "tous arrondissements confondus), \"iso_pays\" "
        "(même pays) et \"iso_continent\" (même continent) : 0 = différent, 1 = "
        "identique, 2 = inconnu (code ou libellé manquant). Nécessite les colonnes "
        "cibles déjà créées (étape \"Ajouter les colonnes iso_commune / iso_pays / "
        "iso_continent / Distance\")."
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
                "les étapes qui les ajoutent (colonnes iso_*/Distance, colonnes "
                "géographiques, communes actuelles)."
            )

        condition = f"""
            "iso_commune" IS DISTINCT FROM ({ISO_COMMUNE_SQL})
            OR "iso_pays" IS DISTINCT FROM ({ISO_PAYS_SQL})
            OR "iso_continent" IS DISTINCT FROM ({ISO_CONTINENT_SQL})
        """

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return "Rien à valoriser : iso_commune/iso_pays/iso_continent déjà à jour."

        ensure_updated_column(con, table)

        # Colonne(s) entièrement recalculable(s) : pas d'audit ligne à ligne (voir registry.py).
        con.execute(
            f"""
            UPDATE {table}
            SET iso_commune = ({ISO_COMMUNE_SQL}),
                iso_pays = ({ISO_PAYS_SQL}),
                iso_continent = ({ISO_CONTINENT_SQL}),
                "Updated" = TRUE
            WHERE {condition}
            """
        )

        count_str = f"{count:,}".replace(",", " ")
        return f"{count_str} enregistrement(s) valorisé(s) pour iso_commune/iso_pays/iso_continent."

    @staticmethod
    def _table_name() -> str:
        return settings.DUCKDB_TABLE_NAME
