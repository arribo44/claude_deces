from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import DAYS_IN_MONTH_SQL, VALID_MONTHS_FOR_DAY_SQL, require_id_hash, stable_random_sql


class FixOutOfRangeDateStepHandler(BaseStepHandler):
    """Base commune : corrige un mois > 12 ou un jour > 31 (valeurs brutes aberrantes, par
    ex. "19581300" ou "19350060"), cas non couverts par les autres étapes qui ne traitent
    que le marqueur "00" (mois/jour inconnu).

    - Mois > 12 : ramené à 12 (dernière valeur valide).
    - Jour > 31 : les deux chiffres sont inversés (ex. 60 -> 06) ; si le résultat reste hors
      plage 1-31, on retombe sur 28 par sécurité.

    Si l'autre composante de la date valait "00" (inconnue), un mois ou un jour aléatoire
    compatible est ensuite tiré, comme pour les autres étapes de complétion. Un dernier
    ajustement garantit que le jour final ne dépasse jamais le nombre de jours du mois
    retenu."""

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

        condition = f"""
            LENGTH("{column}") = 8
            AND (
                TRY_CAST(substr("{column}", 5, 2) AS INTEGER) > 12
                OR TRY_CAST(substr("{column}", 7, 2) AS INTEGER) > 31
            )
        """
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return f'Aucun mois > 12 ou jour > 31 trouvé dans "{column}".'

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, [column, datetime_column]):
            con.execute(
                f"""
                WITH to_fix AS (
                    SELECT rowid AS rid, "Id_HASH" AS h,
                           CAST(substr("{column}", 1, 4) AS INTEGER) AS yr,
                           CAST(substr("{column}", 5, 2) AS INTEGER) AS mo_raw,
                           CAST(substr("{column}", 7, 2) AS INTEGER) AS da_raw
                    FROM {table}
                    WHERE {condition}
                ),
                -- Résolution déterministe des valeurs hors plage : mois capé à 12, jour aux
                -- chiffres inversés (repli sur 28 si le résultat reste invalide).
                step1 AS (
                    SELECT rid, h, yr,
                        CASE WHEN mo_raw > 12 THEN 12 ELSE mo_raw END AS mo,
                        CASE
                            WHEN da_raw > 31 THEN
                                CASE
                                    WHEN (da_raw % 10) * 10 + (da_raw // 10) BETWEEN 1 AND 31
                                    THEN (da_raw % 10) * 10 + (da_raw // 10)
                                    ELSE 28
                                END
                            ELSE da_raw
                        END AS da
                    FROM to_fix
                ),
                -- Si le mois est resté "0" (inconnu), tirer un mois compatible avec le jour.
                step1_months AS (
                    SELECT rid, h, yr, mo, da, ({VALID_MONTHS_FOR_DAY_SQL}) AS valid_months
                    FROM step1
                ),
                step2 AS (
                    SELECT rid, h, yr, da,
                        CASE WHEN mo = 0
                            THEN valid_months[CAST(floor({stable_random_sql(self.slug + ':mois', 'h')} * len(valid_months)) + 1 AS INTEGER)]
                            ELSE mo
                        END AS mo
                    FROM step1_months
                ),
                -- Si le jour est resté "0" (inconnu), tirer un jour compatible avec le mois retenu.
                step3 AS (
                    SELECT rid, yr, mo,
                        CASE WHEN da = 0 THEN
                            CAST(floor({stable_random_sql(self.slug + ':jour', 'h')} * ({DAYS_IN_MONTH_SQL})) + 1 AS INTEGER)
                        ELSE da END AS da
                    FROM step2
                ),
                -- Garde-fou final : le jour ne doit jamais dépasser le nombre de jours du mois.
                with_final AS (
                    SELECT rid, yr, mo, LEAST(da, ({DAYS_IN_MONTH_SQL})) AS da
                    FROM step3
                )
                UPDATE {table}
                SET "{column}" = printf('%04d%02d%02d', with_final.yr, with_final.mo, with_final.da),
                    "{datetime_column}" = make_date(with_final.yr, with_final.mo, with_final.da),
                    "Updated" = TRUE
                FROM with_final
                WHERE {table}.rowid = with_final.rid
                """
            )

        return (
            f'{count} date(s) avec un mois > 12 ou un jour > 31 corrigée(s) dans "{column}" '
            "(mois ramené à 12, jour aux chiffres inversés, et complément aléatoire si "
            "l'autre composante était inconnue)."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME


@register_step
class FixDeathOutOfRangeDateStepHandler(FixOutOfRangeDateStepHandler):
    slug = "fix_death_out_of_range_date"
    label = "Corriger les mois > 12 et jours > 31 (date de décès)"
    description = (
        "Pour les décès dont \"date_deces0\" indique un mois supérieur à 12 (ramené à 12) "
        "ou un jour supérieur à 31 (chiffres inversés, ex. 60 -> 06). Complète aléatoirement "
        "l'autre composante si elle était inconnue (\"00\"). Met à jour \"date_deces0\" et "
        "\"date_deces\"."
    )
    date_column = "date_deces0"
    datetime_column = "date_deces"


@register_step
class FixBirthOutOfRangeDateStepHandler(FixOutOfRangeDateStepHandler):
    slug = "fix_birth_out_of_range_date"
    label = "Corriger les mois > 12 et jours > 31 (date de naissance)"
    description = (
        "Pour les naissances dont \"date_naissance0\" indique un mois supérieur à 12 (ramené "
        "à 12) ou un jour supérieur à 31 (chiffres inversés, ex. 60 -> 06). Complète "
        "aléatoirement l'autre composante si elle était inconnue (\"00\"). Met à jour "
        "\"date_naissance0\" et \"date_naissance\"."
    )
    date_column = "date_naissance0"
    datetime_column = "date_naissance"
