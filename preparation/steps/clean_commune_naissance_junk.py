from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Un libellé de commune contient au moins une lettre : sans lettre ("70", "99352", "...",
# "-", "?"), c'est un code ou du bruit de saisie, pas une commune.
HAS_LETTER = "regexp_matches(\"commune_naissance\", '[A-Za-zÀ-ÿŒœ]')"

# Ponctuation parasite en tête suivie d'une lettre (ex. ",LONDRES", "...COMMUNE FICTIVE",
# "(ORAN"). Les libellés commençant par un chiffre suivi de lettres ("0RAN") ne sont pas
# traités : correction incertaine.
LEADING_JUNK = "^[.,;:*?()\\-''\"_/ ]+"
LEADING_JUNK_BEFORE_LETTER = "^[.,;:*?()\\-''\"_/ ]+[A-Za-zÀ-ÿŒœ]"

# Après retrait de la ponctuation de tête, une ")" finale sans "(" correspondante est
# retirée aussi ("(ORAN)" → "ORAN").
STRIPPED_SQL = f"regexp_replace(\"commune_naissance\", '{LEADING_JUNK}', '')"
CLEANED_SQL = (
    f"CASE WHEN {STRIPPED_SQL} LIKE '%)' AND {STRIPPED_SQL} NOT LIKE '%(%' "
    f"THEN TRIM(rtrim({STRIPPED_SQL}, ')')) ELSE {STRIPPED_SQL} END"
)


@register_step
class CleanCommuneNaissanceJunkStepHandler(BaseStepHandler):
    slug = "clean_commune_naissance_junk"
    category = "commune_naissance"
    label = "Nettoyer les communes de naissance parasites (sans lettre, ponctuation en tête)"
    description = (
        "Vide \"commune_naissance\" quand elle ne contient aucune lettre (code ou bruit "
        "de saisie : \"70\", \"99352\", \"...\", \"-\") et retire la ponctuation "
        "parasite en tête quand elle précède une lettre (\",LONDRES\" → \"LONDRES\", "
        "\"...COMMUNE FICTIVE\" → \"COMMUNE FICTIVE\", \"(ORAN)\" → \"ORAN\"). Les "
        "libellés commençant par un chiffre suivi de lettres (ex. \"0RAN\") ne sont pas "
        "modifiés."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME

        no_letter = f"(\"commune_naissance\" != '' AND NOT {HAS_LETTER})"
        leading = f"regexp_matches(\"commune_naissance\", '{LEADING_JUNK_BEFORE_LETTER}')"
        condition = f"\"commune_naissance\" IS NOT NULL AND ({no_letter} OR {leading})"

        n_empty = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {no_letter}").fetchone()[0]
        n_lead = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {leading}").fetchone()[0]

        if not (n_empty or n_lead):
            return "Aucune commune de naissance parasite trouvée."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, ["commune_naissance"]):
            con.execute(
                f"""
                UPDATE {table}
                SET "commune_naissance" = CASE WHEN {no_letter} THEN '' ELSE {CLEANED_SQL} END,
                    "Updated" = TRUE
                WHERE {condition}
                """
            )

        return (
            f"{n_empty} commune(s) de naissance sans lettre vidée(s), {n_lead} débarrassée(s) "
            "de la ponctuation en tête."
        )
