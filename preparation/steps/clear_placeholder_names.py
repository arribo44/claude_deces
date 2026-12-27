from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Valeurs complètes (et non sous-chaînes) qui signalent un nom/prénom inconnu plutôt qu'un
# vrai nom. Volontairement exclus : "NEANT" et "NEE" comme nom (vrais noms de famille
# portés par des hommes et des femmes avec prénoms complets), "SANS, ODETTE" ou
# "INCONNU, SE, DISANT, X" (le reste porte une information).
PRENOMS_PLACEHOLDER_RE = (
    "^(X+|-+|\\?+|SANS|INCONNUE?S?|NC|NR|PRENOMS?|SANSPRENOM"
    "|SANS, PRENOMS?|SANS, PRENON|SANS, PRENOM, CONNU|PAS, DE, PRENOMS?|NON, PRENOMME"
    "|PRENOMS?, INCONNUS?|INCONNU, DU, DECLARANT"
    "|SANS, RENSEIGNEMENTS?|SANS, AUTRE, RENSEIGNEMENT|SANS, NOM)$"
)
NOM_PLACEHOLDER_RE = (
    "^(X+|-+|\\?+|INCONNUE?|L'INCONNUE?|LINCONNUE?|L INCONNUE?|ANONYME|SANS NOM|NOM INCONNU)$"
)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@register_step
class ClearPlaceholderNamesStepHandler(BaseStepHandler):
    slug = "clear_placeholder_names"
    category = "nom_prenom"
    label = "Vider les noms / prénoms bouche-trous (X, INCONNU, SANS PRENOM...)"
    description = (
        "Vide \"prenoms\" quand sa valeur complète est un bouche-trou (\"X\", \"XXX\", "
        "\"-\", \"SANS, PRENOM\", \"PAS, DE, PRENOM\", \"INCONNU\", \"NC\"...) et \"nom\" "
        "quand il vaut \"X\", \"INCONNU\", \"L'INCONNU\", \"ANONYME\", \"SANS NOM\"... "
        "Les vrais noms proches (\"NEANT\", \"NEE\", \"SANSON\") ne sont pas touchés. "
        "Rejouer ensuite \"Recalculer les colonnes dérivées\" (nbre_prenom, long_nom)."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        pre = f'regexp_full_match("prenoms", {_sql_literal(PRENOMS_PLACEHOLDER_RE)})'
        nom = f'regexp_full_match("nom", {_sql_literal(NOM_PLACEHOLDER_RE)})'
        condition = f"(({pre}) OR ({nom}))"

        n_pre = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {pre}").fetchone()[0]
        n_nom = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {nom}").fetchone()[0]
        if not (n_pre or n_nom):
            return "Aucun nom ou prénom bouche-trou trouvé."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, ["nom", "prenoms"]):
            con.execute(
                f"""
                UPDATE {table}
                SET "prenoms" = CASE WHEN {pre} THEN '' ELSE "prenoms" END,
                    "nom" = CASE WHEN {nom} THEN '' ELSE "nom" END,
                    "Updated" = TRUE
                WHERE {condition}
                """
            )

        return f"{n_pre} prénom(s) et {n_nom} nom(s) bouche-trou vidé(s)."
