from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step

# Préfixes d'année manifestement erronés, avec leur correction : "49", "91", "09" au lieu de
# "19" (erreur de saisie des deux premiers chiffres), "119" au lieu de "191" (chiffres du
# milieu inversés, ex. "1191" pour "1911"). Chaque remplacement conserve la longueur totale
# de la chaîne (AAAAMMJJ).
PREFIX_FIXES = [
    ("119", "191"),
    ("49", "19"),
    ("91", "19"),
    ("09", "19"),
]


def _candidate_sql(column: str) -> str:
    cases = "\n".join(
        f"WHEN substr(\"{column}\", 1, {len(old)}) = '{old}' "
        f"THEN '{new}' || substr(\"{column}\", {len(old) + 1}, {8 - len(old)})"
        for old, new in PREFIX_FIXES
    )
    return f"CASE {cases} ELSE NULL END"


class FixYearPrefixStepHandler(BaseStepHandler):
    """Base commune : corrige un préfixe d'année manifestement erroné (voir PREFIX_FIXES),
    et ne met à jour l'enregistrement que si la date obtenue est calendairement valide."""

    category = "jour"
    date_column: str = ""
    datetime_column: str = ""

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        column = self.date_column
        datetime_column = self.datetime_column
        candidate = _candidate_sql(column)

        condition = f"""
            {candidate} IS NOT NULL
            AND try_strptime({candidate}, '%Y%m%d') IS NOT NULL
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return (
                f'Aucun préfixe d\'année erroné trouvé dans "{column}" donnant une date '
                "valide une fois corrigé."
            )

        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [column, datetime_column]):
            con.execute(
                f"""
                UPDATE {table}
                SET "{column}" = {candidate},
                    "{datetime_column}" = try_strptime({candidate}, '%Y%m%d'),
                    "Updated" = TRUE
                WHERE {condition}
                """
            )

        return (
            f'{count} date(s) avec un préfixe d\'année erroné corrigée(s) dans "{column}".'
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class FixBirthYearPrefixStepHandler(FixYearPrefixStepHandler):
    slug = "fix_birth_year_prefix_typo"
    label = "Corriger les préfixes d'année erronés (naissance)"
    description = (
        "Pour les naissances dont \"date_naissance0\" commence par un préfixe d'année "
        "manifestement erroné — \"49\", \"91\" ou \"09\" à la place de \"19\", ou \"119\" à "
        "la place de \"191\" (ex. \"1191\" pour \"1911\") —, remplace ce préfixe et ne met à "
        "jour l'enregistrement que si la date obtenue est calendairement valide. Met à jour "
        "\"date_naissance0\" et \"date_naissance\"."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"


@register_step
class FixDeathYearPrefixStepHandler(FixYearPrefixStepHandler):
    slug = "fix_death_year_prefix_typo"
    label = "Corriger les préfixes d'année erronés (décès)"
    description = (
        "Pour les décès dont \"date_deces0\" commence par un préfixe d'année manifestement "
        "erroné — \"49\", \"91\" ou \"09\" à la place de \"19\" (ex. \"91171124\" → "
        "\"19171124\", \"49480206\" → \"19480206\"), ou \"119\" à la place de \"191\" —, "
        "remplace ce préfixe et ne met à jour l'enregistrement que si la date obtenue est "
        "calendairement valide. Met à jour \"date_deces0\" et \"date_deces\"."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"
