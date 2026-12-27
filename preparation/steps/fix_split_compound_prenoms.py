from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Champ contenant un tiret collé à une virgule ou en bout de champ : prénom composé coupé par
# la virgule de séparation ("JEAN, -YVES", "MARIE-, LOUISE", "JEAN, -, CLAUDE") ou tiret
# orphelin ("BERNARD-", "-JOSEPH").
SPLIT_CONDITION = "regexp_matches(\"prenoms\", '(^|,)\\s*-|-\\s*(,|$)')"

# "DIT"/"DITE" introduit un surnom ("HENAINE, -DITE, JEANNE-") : recoller donnerait
# "HENAINE-DITE", faux. Ces champs sont laissés en l'état.
EXCLUDED = "regexp_matches(\"prenoms\", '\\bDITE?\\b')"


def _fixed_sql() -> str:
    s = '"prenoms"'
    # 1. tiret isolé entre deux prénoms : "JEAN, -, CLAUDE" -> "JEAN-CLAUDE"
    s = f"regexp_replace({s}, '\\s*,\\s*-\\s*,\\s*', '-', 'g')"
    # 2. fragment commençant par un tiret : "JEAN, -YVES" -> "JEAN-YVES"
    s = f"regexp_replace({s}, '\\s*,\\s*-', '-', 'g')"
    # 3. fragment finissant par un tiret : "MARIE-, LOUISE" -> "MARIE-LOUISE"
    s = f"regexp_replace({s}, '-\\s*,\\s*', '-', 'g')"
    # 4. tirets multiples devenus contigus
    s = f"regexp_replace({s}, '-{{2,}}', '-', 'g')"
    # 5. tirets/virgules orphelins en début ou fin : "BERNARD-" -> "BERNARD", "-, -" -> ""
    s = f"regexp_replace({s}, '^[\\s,-]+|[\\s,-]+$', '', 'g')"
    return s


@register_step
class FixSplitCompoundPrenomsStepHandler(BaseStepHandler):
    slug = "fix_split_compound_prenoms"
    category = "nom_prenom"
    label = "Recoller les prénoms composés coupés par la virgule (JEAN, -YVES → JEAN-YVES)"
    description = (
        "Recolle dans \"prenoms\" les prénoms composés coupés par la virgule de séparation : "
        "\"JEAN, -YVES\" → \"JEAN-YVES\", \"MARIE-, LOUISE\" → \"MARIE-LOUISE\", "
        "\"JEAN, -, CLAUDE\" → \"JEAN-CLAUDE\", et retire les tirets orphelins en début ou "
        "fin de champ (\"MARIE, MADELEINE-\" → \"MARIE, MADELEINE\"). Les champs contenant "
        "\"DIT\"/\"DITE\" (surnom) ne sont pas modifiés. Rejouer ensuite \"Recalculer les "
        "colonnes dérivées\" (nbre_prenom)."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        condition = f"{SPLIT_CONDITION} AND NOT {EXCLUDED}"

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]
        excluded = con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {SPLIT_CONDITION} AND {EXCLUDED}"
        ).fetchone()[0]
        if not count:
            return "Aucun prénom composé coupé à recoller."

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, [], self.label, run_id, ["prenoms"]):
            con.execute(
                f'UPDATE {table} SET "prenoms" = {_fixed_sql()}, "Updated" = TRUE WHERE {condition}'
            )

        return (
            f"{count} champ(s) prénoms recollé(s)"
            + (f", {excluded} laissé(s) en l'état (surnom DIT/DITE)." if excluded else ".")
        )
