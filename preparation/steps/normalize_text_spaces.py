from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step

# Colonnes texte saisies à la main dans le fichier source, où l'on trouve des espaces en
# début/fin et des espaces multiples (ex. "SIDI  BEL ABBES", "WENZHOU,  PROVINCE DU
# ZHEJIANG", "A  TUNIS") qui font échouer les comparaisons/regroupements exacts.
TEXT_COLUMNS = ["nom", "prenoms", "commune_naissance", "commune_deces"]


def _normalized_sql(column: str) -> str:
    return f"TRIM(regexp_replace(\"{column}\", '\\s+', ' ', 'g'))"


@register_step
class NormalizeTextSpacesStepHandler(BaseStepHandler):
    slug = "normalize_text_spaces"
    category = "administration"
    label = "Normaliser les espaces (nom, prénoms, communes)"
    description = (
        "Supprime les espaces en début et fin et remplace les espaces multiples par un "
        "seul dans \"nom\", \"prenoms\", \"commune_naissance\" et \"commune_deces\" "
        "(ex. \"SIDI  BEL ABBES\" → \"SIDI BEL ABBES\"). Ne touche que les lignes "
        "concernées. À jouer avant les corrections de communes qui comparent des libellés."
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
        columns = [c for c in TEXT_COLUMNS if c in existing]
        if not columns:
            raise ValueError("Aucune des colonnes nom/prenoms/commune_naissance/commune_deces n'existe.")

        per_column = {
            c: f'("{c}" IS NOT NULL AND "{c}" != {_normalized_sql(c)})' for c in columns
        }
        condition = " OR ".join(per_column.values())

        counts = {
            c: con.execute(f"SELECT COUNT(*) FROM {table} WHERE {cond}").fetchone()[0]
            for c, cond in per_column.items()
        }
        if not any(counts.values()):
            return "Aucun espace superflu trouvé."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, columns):
            set_clause = ", ".join(
                f'"{c}" = CASE WHEN {per_column[c]} THEN {_normalized_sql(c)} ELSE "{c}" END'
                for c in columns
            )
            con.execute(f'UPDATE {table} SET {set_clause}, "Updated" = TRUE WHERE {condition}')

        detail = ", ".join(f'{c} : {n}' for c, n in counts.items() if n)
        return f"Espaces normalisés ({detail})."
