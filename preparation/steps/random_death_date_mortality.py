from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import DAYS_IN_MONTH_SQL, require_id_hash, stable_random_sql


@register_step
class MortalityBasedDeathDateStepHandler(BaseStepHandler):
    slug = "random_death_date_mortality"
    category = "jour"
    label = "Compléter les décès totalement inconnus (table de mortalité par génération)"
    description = (
        "Pour les décès dont \"date_deces0\" vaut exactement \"0000\" (année, mois et jour "
        "tous inconnus), s'appuie sur la table de mortalité par génération "
        "(DATA/REFERENTIEL/mortalite_par_generation.csv, sexe + année de naissance) pour "
        "tirer aléatoirement un âge au décès selon sa probabilité réelle dans cette "
        "génération, puis en déduit une date de décès plausible (mois/jour aléatoires, "
        "bissextiles pris en compte). La date obtenue ne dépasse jamais la date de décès la "
        "plus récente déjà connue dans la base (jamais dans le futur). Les années de "
        "naissance hors de la plage couverte par la table (1806-2022) sont ramenées à la "
        "borne la plus proche."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from django.conf import settings

        table = self._table_name()
        condition = "\"date_deces0\" = '0000'"
        params = []

        if not settings.MORTALITY_TABLE_PATH.exists():
            raise FileNotFoundError(
                f"Table de mortalité introuvable : {settings.MORTALITY_TABLE_PATH}"
            )
        mortality_path = str(settings.MORTALITY_TABLE_PATH).replace("'", "''")

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return (
                'Aucun décès totalement inconnu à compléter (aucun enregistrement '
                '"date_deces0" = "0000").'
            )

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["date_deces0", "date_deces"]):
            con.execute(
                f"""
                WITH to_fix AS (
                SELECT rowid AS rid,
                       CAST(substr("date_naissance0", 1, 4) AS INTEGER) AS byear,
                       CASE WHEN "sexe" = 'M' THEN 'H' ELSE 'F' END AS msexe
                FROM {table}
                WHERE {condition}
            ),
            mortalite AS (
                SELECT sexe, annee_naissance, age_revolu,
                       proba_deces_cette_annee_pour_100000 AS proba
                FROM read_csv_auto('{mortality_path}')
            ),
            bounds AS (
                SELECT MIN(annee_naissance) AS min_yr, MAX(annee_naissance) AS max_yr
                FROM mortalite
            ),
            -- Plafond absolu : la date de décès générée ne doit jamais dépasser la date de
            -- décès la plus récente déjà connue (réelle) dans la base, ni la date du jour.
            -- On exclut explicitement les décès déjà situés dans le futur (ex. issus d'une
            -- exécution antérieure de cette même étape avant ce correctif) pour ne pas que
            -- le plafond se calibre lui-même sur des valeurs déjà aberrantes.
            max_bound AS (
                SELECT LEAST(
                    CURRENT_DATE,
                    (SELECT MAX("date_deces") FROM {table} WHERE "date_deces" IS NOT NULL AND "date_deces" <= CURRENT_DATE)
                ) AS max_dt
            ),
            to_fix_clamped AS (
                SELECT f.rid, f.byear,
                       LEAST(GREATEST(f.byear, b.min_yr), b.max_yr) AS byear_c,
                       f.msexe,
                       YEAR(mb.max_dt) AS max_yr_allowed,
                       MONTH(mb.max_dt) AS max_mo_allowed,
                       DAY(mb.max_dt) AS max_da_allowed
                FROM to_fix f
                CROSS JOIN bounds b
                CROSS JOIN max_bound mb
            ),
            -- Distribution de mortalité restreinte aux âges qui, une fois ajoutés à l'année
            -- de naissance, ne dépassent pas l'année plafond.
            eligible AS (
                SELECT f.rid, f.byear, f.max_yr_allowed, f.max_mo_allowed, f.max_da_allowed,
                       m.age_revolu, m.proba
                FROM to_fix_clamped f
                JOIN mortalite m ON m.sexe = f.msexe AND m.annee_naissance = f.byear_c
                WHERE f.byear_c + m.age_revolu <= f.max_yr_allowed
            ),
            cohort_totals AS (
                SELECT rid, SUM(proba) AS total
                FROM eligible
                GROUP BY rid
            ),
            -- Un seul tirage aléatoire par enregistrement, borné à la masse de probabilité
            -- totale (déjà restreinte aux âges éligibles) de sa génération.
            with_threshold AS (
                SELECT e.rid, e.byear, e.max_yr_allowed, e.max_mo_allowed, e.max_da_allowed,
                       ct.total, {stable_random_sql(self.slug + ':age', 't."Id_HASH"')} * ct.total AS threshold
                FROM (
                    SELECT DISTINCT rid, byear, max_yr_allowed, max_mo_allowed, max_da_allowed
                    FROM eligible
                ) e
                JOIN cohort_totals ct ON ct.rid = e.rid
                JOIN {table} t ON t.rowid = e.rid
            ),
            -- Fonction de répartition cumulée de l'âge au décès pour la génération, comparée
            -- au tirage : le plus petit âge dont la probabilité cumulée dépasse le seuil est
            -- l'âge au décès retenu (technique classique d'échantillonnage pondéré).
            joined AS (
                SELECT w.rid, w.byear, w.max_yr_allowed, w.max_mo_allowed, w.max_da_allowed,
                    e.age_revolu,
                    SUM(e.proba) OVER (
                        PARTITION BY w.rid ORDER BY e.age_revolu
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS cum_proba,
                    w.threshold
                FROM with_threshold w
                JOIN eligible e ON e.rid = w.rid
            ),
            picked AS (
                SELECT rid, byear, MIN(age_revolu) AS age, max_yr_allowed, max_mo_allowed, max_da_allowed
                FROM joined
                WHERE cum_proba >= threshold
                GROUP BY rid, byear, max_yr_allowed, max_mo_allowed, max_da_allowed
            ),
            -- Âge 0 (décès au cours de l'année de naissance) : cas particulier traité à part
            -- plus bas, car la date de naissance elle-même doit être connue.
            with_birth AS (
                SELECT p.rid, p.byear, p.age, p.max_yr_allowed, p.max_mo_allowed, p.max_da_allowed,
                       t."date_naissance" AS birth_date, t."Id_HASH" AS h,
                       p.byear + p.age AS yr
                FROM picked p
                JOIN {table} t ON t.rowid = p.rid
            ),
            -- Le mois n'est plafonné que pour l'année limite elle-même ; les autres années
            -- restent libres sur les 12 mois. Non pertinent pour l'âge 0 (traité à part).
            with_month AS (
                SELECT rid, h, birth_date, age, yr, max_yr_allowed, max_mo_allowed, max_da_allowed,
                    CASE
                        WHEN age = 0 THEN NULL
                        WHEN yr = max_yr_allowed THEN CAST(floor({stable_random_sql(self.slug + ':mois', 'h')} * max_mo_allowed) + 1 AS INTEGER)
                        ELSE CAST(floor({stable_random_sql(self.slug + ':mois', 'h')} * 12) + 1 AS INTEGER)
                    END AS mo
                FROM with_birth
            ),
            -- Même logique pour le jour, plafonné uniquement si l'on est sur le mois limite
            -- de l'année limite.
            with_day AS (
                SELECT rid, h, birth_date, age, yr, mo, max_yr_allowed, max_mo_allowed, max_da_allowed,
                    CASE
                        WHEN age = 0 THEN NULL
                        WHEN yr = max_yr_allowed AND mo = max_mo_allowed THEN CAST(floor({stable_random_sql(self.slug + ':jour', 'h')} * max_da_allowed) + 1 AS INTEGER)
                        ELSE CAST(floor({stable_random_sql(self.slug + ':jour', 'h')} * ({DAYS_IN_MONTH_SQL})) + 1 AS INTEGER)
                    END AS da
                FROM with_month
            ),
            -- Âge 0 : le décès a eu lieu entre le lendemain de la naissance et son premier
            -- anniversaire (364 jours plus tard au maximum) — jamais avant la naissance,
            -- contrairement à un mois/jour tiré uniformément dans l'année qui pourrait
            -- tomber avant la date de naissance elle-même. Le plafond global reste respecté.
            final_date AS (
                SELECT rid,
                    CASE
                        WHEN age = 0 THEN LEAST(
                            birth_date + (CAST(floor({stable_random_sql(self.slug + ':jour', 'h')} * 364) + 1 AS INTEGER)) * INTERVAL 1 DAY,
                            make_date(max_yr_allowed, max_mo_allowed, max_da_allowed)
                        )
                        ELSE make_date(yr, mo, da)
                    END AS dt
                FROM with_day
            )
            UPDATE {table}
            SET "date_deces0" = strftime(final_date.dt, '%Y%m%d'),
                "date_deces" = final_date.dt,
                "Updated" = TRUE
            FROM final_date
            WHERE {table}.rowid = final_date.rid
            """
            )

        return (
            f'{count} décès totalement inconnu(s) ("date_deces0" = "0000") complété(s) par '
            "un âge au décès tiré selon la table de mortalité par génération (sexe + année "
            "de naissance), puis un mois et un jour aléatoires cohérents avec l'année obtenue."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
