from django import forms

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from ._common import require_id_hash, stable_random_sql


@register_step
class MortalityBasedBirthYearStepHandler(BaseStepHandler):
    slug = "random_birth_year_mortality"
    category = "jour"
    label = "Compléter les années de naissance inconnues (table de mortalité par génération v2)"
    description = (
        "Pour les naissances dont \"date_naissance0\" est au format \"0000MMJJ\" (année "
        "inconnue, mois et jour connus), utilise la table de mortalité par génération v2 "
        "(DATA/REFERENTIEL/mortalite_par_generation_v2.csv, qui ajoute l'effectif réel des "
        "naissances par génération) pour estimer une année de naissance probable à partir du "
        "sexe et de l'année de décès (connue) : par le théorème de Bayes, la probabilité "
        "qu'une personne décédée telle année soit née une année donnée est proportionnelle à "
        "la taille de sa génération de naissance multipliée par la probabilité de décéder à "
        "l'âge correspondant dans cette génération. Seules les années compatibles avec le "
        "jour et le mois déjà connus (calendrier valide, bissextile si 29 février) et avec "
        "la chronologie (naissance avant décès) sont retenues. Met à jour \"date_naissance0\" "
        "et \"date_naissance\"."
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

        if not settings.MORTALITY_TABLE_V2_PATH.exists():
            raise FileNotFoundError(
                f"Table de mortalité v2 introuvable : {settings.MORTALITY_TABLE_V2_PATH}"
            )
        mortality_path = str(settings.MORTALITY_TABLE_V2_PATH).replace("'", "''")

        condition = (
            "substr(\"date_naissance0\", 1, 4) = '0000' "
            "AND substr(\"date_naissance0\", 5, 4) != '0000'"
        )
        params = []

        count = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}").fetchone()[0]

        if not count:
            return (
                'Aucune naissance à compléter (aucun enregistrement "date_naissance0" au '
                'format "0000MMJJ").'
            )

        require_id_hash(con, table)
        ensure_updated_column(con, table)

        with audit_step(con, table, condition, params, self.label, run_id, ["date_naissance0", "date_naissance"]):
            con.execute(
                f"""
                WITH to_fix AS (
                SELECT rowid AS rid,
                       CAST(substr("date_deces0", 1, 4) AS INTEGER) AS dyear,
                       CAST(substr("date_naissance0", 5, 2) AS INTEGER) AS bmonth,
                       CAST(substr("date_naissance0", 7, 2) AS INTEGER) AS bday,
                       CASE WHEN "sexe" = 'M' THEN 'H' ELSE 'F' END AS msexe,
                       "date_deces" AS death_date
                FROM {table}
                WHERE {condition}
            ),
            mortalite AS (
                SELECT sexe, annee_naissance, age_revolu,
                       proba_deces_cette_annee_pour_100000 AS proba,
                       effectif_naissances_reel AS effectif
                FROM read_csv_auto('{mortality_path}')
            ),
            -- Inversion bayésienne : poids proportionnel à la taille réelle de la génération
            -- (effectif) et à sa probabilité de décéder à l'âge observé (dyear - annee de
            -- naissance). Années filtrées sur la validité calendaire du jour/mois déjà connus
            -- (gère notamment le 29 février) et sur la chronologie naissance <= décès.
            eligible AS (
                SELECT f.rid, f.bmonth, f.bday, f.death_date,
                       m.annee_naissance AS byear,
                       m.proba * m.effectif AS weight
                FROM to_fix f
                JOIN mortalite m
                  ON m.sexe = f.msexe
                 AND m.annee_naissance + m.age_revolu = f.dyear
                WHERE try_strptime(
                        printf('%04d%02d%02d', m.annee_naissance, f.bmonth, f.bday), '%Y%m%d'
                      ) IS NOT NULL
                  AND (
                        m.age_revolu > 0
                        OR make_date(m.annee_naissance, f.bmonth, f.bday) <= f.death_date
                      )
            ),
            cohort_totals AS (
                SELECT rid, SUM(weight) AS total
                FROM eligible
                GROUP BY rid
            ),
            with_threshold AS (
                SELECT e.rid, {stable_random_sql(self.slug + ':annee', 't."Id_HASH"')} * ct.total AS threshold
                FROM (SELECT DISTINCT rid FROM eligible) e
                JOIN cohort_totals ct ON ct.rid = e.rid
                JOIN {table} t ON t.rowid = e.rid
            ),
            joined AS (
                SELECT w.rid, e.byear, e.bmonth, e.bday,
                    SUM(e.weight) OVER (
                        PARTITION BY w.rid ORDER BY e.byear
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS cum_weight,
                    w.threshold
                FROM with_threshold w
                JOIN eligible e ON e.rid = w.rid
            ),
            picked AS (
                SELECT rid, MIN(byear) AS byear, ANY_VALUE(bmonth) AS bmonth, ANY_VALUE(bday) AS bday
                FROM joined
                WHERE cum_weight >= threshold
                GROUP BY rid
            )
            UPDATE {table}
            SET "date_naissance0" = printf('%04d%02d%02d', picked.byear, picked.bmonth, picked.bday),
                "date_naissance" = make_date(picked.byear, picked.bmonth, picked.bday),
                "Updated" = TRUE
            FROM picked
            WHERE {table}.rowid = picked.rid
            """
            )

        return (
            f'{count} année(s) de naissance inconnue(s) ("date_naissance0" au format '
            '"0000MMJJ") complétée(s) par une année estimée selon le sexe, la date de décès '
            "et la table de mortalité par génération (approche bayésienne)."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
