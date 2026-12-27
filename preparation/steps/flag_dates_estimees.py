from django import forms
from django.conf import settings

from core.duckdb_utils import get_columns, rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step

NEW_COLUMNS = {"db_precision": "date_naissance0", "dd_precision": "date_deces0"}


def precision_sql(column: str) -> str:
    """Ce que la date brute AAAAMMJJ permet réellement de savoir."""
    return f"""
        CASE
            WHEN "{column}" IS NULL OR TRIM("{column}") IN ('', '0000', '00000000', '10000000')
                THEN 'inconnue'
            WHEN regexp_full_match("{column}", '[0-9]{{8}}')
                 AND substr("{column}", 1, 4) BETWEEN '1800' AND '2100' THEN
                CASE
                    WHEN try_strptime("{column}", '%Y%m%d') IS NOT NULL THEN 'exacte'
                    WHEN substr("{column}", 5, 4) = '0000' THEN 'annee'
                    WHEN substr("{column}", 7, 2) = '00'
                         AND substr("{column}", 5, 2) BETWEEN '01' AND '12' THEN 'mois'
                    ELSE 'estimee'
                END
            ELSE 'estimee'
        END
    """


@register_step
class FlagDatesEstimeesStepHandler(BaseStepHandler):
    slug = "flag_dates_estimees"
    category = "jour"
    label = "Marquer la précision des dates (exactes ou estimées)"
    description = (
        "Ajoute \"db_precision\" (naissance) et \"dd_precision\" (décès) d'après les dates "
        "brutes du fichier : \"exacte\", \"mois\" (jour inconnu), \"annee\" (jour et mois "
        "inconnus), \"estimee\" (autre partie manquante ou date impossible, corrigée ensuite) "
        "ou \"inconnue\". À jouer juste après l'import, avant toute étape qui complète les "
        "dates : ensuite, une date tirée au sort ne se distingue plus d'une vraie."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        existing = get_columns(con, table)
        # "jour" est ajoutée par la première étape de calcul : la chaîne a déjà avancé.
        if "jour" in existing:
            if all(c in existing for c in NEW_COLUMNS):
                return "Précision des dates déjà marquée : rien à faire."
            raise ValueError(
                "Les dates de cette base ont déjà été complétées : leur précision d'origine "
                "n'est plus connue. Réimportez le fichier source, puis relancez \"Exécuter tout\"."
            )

        rebuild_table_with_columns(
            con, table, [(raw, [(name, precision_sql(raw))]) for name, raw in NEW_COLUMNS.items()]
        )
        parts = []
        for name, label in (("db_precision", "naissance"), ("dd_precision", "décès")):
            rows = con.execute(
                f'SELECT "{name}", COUNT(*) FROM {table} GROUP BY 1 ORDER BY 2 DESC'
            ).fetchall()
            parts.append(f"{label} : " + ", ".join(f"{value} {n}" for value, n in rows))
        return "Précision des dates marquée (" + " ; ".join(parts) + ")."
