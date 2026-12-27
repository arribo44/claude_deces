from django import forms
from django.conf import settings

from core.duckdb_utils import ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step
from .add_week_columns import _day_name_sql, _week_number_sql
from .recount_nbre_prenom import NBRE_PRENOM_SQL

# Colonnes dérivées des dates / du nom / des prénoms, avec la formule qui les définit.
# "age" : âge révolu exact calculé à partir des dates (et non plus la valeur "age" du
# fichier source, qui s'écarte des dates d'un an pour ~1,2 M de lignes, voire devient
# aberrante, ex. -1912, après les corrections de dates).
DERIVED = {
    "age": "CAST(date_part('year', age(\"date_deces\", \"date_naissance\")) AS INTEGER)",
    "jour": "date_diff('day', \"date_naissance\", \"date_deces\")",
    "long_nom": 'LENGTH("nom")',
    "nbre_prenom": NBRE_PRENOM_SQL,
    "db_lib_jour": _day_name_sql("date_naissance"),
    "db_week": _week_number_sql("date_naissance"),
    "dd_lib_jour": _day_name_sql("date_deces"),
    "dd_week": _week_number_sql("date_deces"),
}


@register_step
class RecomputeDerivedColumnsStepHandler(BaseStepHandler):
    slug = "recompute_derived_columns"
    category = "administration"
    label = "Recalculer les colonnes dérivées (age, jour, long_nom, nbre_prenom, semaines)"
    description = (
        "Recalcule, uniquement là où la valeur stockée ne correspond plus aux données, les "
        "colonnes dérivées : \"age\" (âge révolu exact d'après date_naissance et "
        "date_deces), \"jour\", \"long_nom\", \"nbre_prenom\", \"db_lib_jour\", "
        "\"db_week\", \"dd_lib_jour\" et \"dd_week\". À jouer en fin de nettoyage, après "
        "toute étape qui modifie dates, nom ou prénoms."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        existing = set(get_columns(con, table))
        derived = {c: sql for c, sql in DERIVED.items() if c in existing}
        if not derived:
            raise ValueError("Aucune colonne dérivée n'existe encore.")

        per_column = {c: f'"{c}" IS DISTINCT FROM ({sql})' for c, sql in derived.items()}
        condition = " OR ".join(f"({cond})" for cond in per_column.values())

        counts = {
            c: con.execute(f"SELECT COUNT(*) FROM {table} WHERE {cond}").fetchone()[0]
            for c, cond in per_column.items()
        }
        if not any(counts.values()):
            return "Colonnes dérivées déjà à jour."

        columns = [c for c, n in counts.items() if n]
        ensure_updated_column(con, table)

        # Colonne(s) entièrement recalculable(s) : pas d'audit ligne à ligne (voir registry.py).
        set_clause = ", ".join(f'"{c}" = ({derived[c]})' for c in columns)
        con.execute(f'UPDATE {table} SET {set_clause}, "Updated" = TRUE WHERE {condition}')

        detail = ", ".join(f"{c} : {counts[c]}" for c in columns)
        return f"Colonnes dérivées recalculées ({detail})."
