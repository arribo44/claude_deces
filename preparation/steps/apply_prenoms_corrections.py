from django import forms
from django.conf import settings

from core.duckdb_utils import audit_step, ensure_updated_column

from ..registry import BaseStepHandler, register_step
from .analyze_prenoms_typos import SUSPECT_LINES_TABLE, SUSPECTS_TABLE


@register_step
class ApplyPrenomsCorrectionsStepHandler(BaseStepHandler):
    slug = "apply_prenoms_corrections"
    category = "nom_prenom"
    label = "Appliquer les corrections de prénoms (validées + confiance élevée)"
    description = (
        "Remplace dans \"prenoms\" les prénoms suspects repérés par l'étape \"Analyser les "
        "fautes de frappe probables dans les prénoms\", selon cet ordre de priorité : "
        "1) décision prise pour la ligne précise (Id_HASH) sur la page \"Prénoms à "
        "valider\" ; 2) décision prise pour le prénom ; 3) à défaut, suggestion appliquée "
        "d'office si l'indice de confiance atteint le seuil PRENOMS_CONFIANCE_AUTO. Un "
        "prénom refusé n'est jamais corrigé, et une décision s'applique même si l'analyse ne "
        "signale plus le prénom. Seul le prénom fautif change, les autres "
        "prénoms du champ restent intacts. Rejouer ensuite \"Recalculer les colonnes "
        "dérivées\" et l'analyse des fautes de frappe."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from prenoms.models import PrenomDecision, PrenomDecisionLigne

        table = settings.DUCKDB_TABLE_NAME
        tables = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
        if SUSPECTS_TABLE not in tables or SUSPECT_LINES_TABLE not in tables:
            raise ValueError(
                'Tables d\'analyse absentes : exécutez d\'abord l\'étape "Analyser les fautes '
                'de frappe probables dans les prénoms".'
            )

        def correction_of(d):
            return d.correction if d.decision == "accepte" else None

        con.execute(
            "CREATE OR REPLACE TEMP TABLE _dec_prenom "
            "(sexe VARCHAR, prenom VARCHAR, decision VARCHAR, correction VARCHAR)"
        )
        prenom_rows = [
            (d.sexe, d.prenom, d.decision, correction_of(d)) for d in PrenomDecision.objects.all()
        ]
        if prenom_rows:
            con.executemany("INSERT INTO _dec_prenom VALUES (?, ?, ?, ?)", prenom_rows)

        con.execute(
            "CREATE OR REPLACE TEMP TABLE _dec_ligne "
            "(id_hash VARCHAR, sexe VARCHAR, prenom VARCHAR, decision VARCHAR, correction VARCHAR)"
        )
        line_rows = [
            (d.id_hash, d.sexe, d.prenom, d.decision, correction_of(d))
            for d in PrenomDecisionLigne.objects.all()
        ]
        if line_rows:
            con.executemany("INSERT INTO _dec_ligne VALUES (?, ?, ?, ?, ?)", line_rows)

        # Champs à examiner : ceux de l'analyse, et ceux qu'elle ne signale pas (prénom devenu
        # plus courant dans un autre fichier) mais pour lesquels une correction a été décidée.
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _champs AS
            SELECT sexe, prenoms FROM {SUSPECT_LINES_TABLE}
            UNION
            SELECT sexe, prenoms FROM (
                SELECT sexe, prenoms, TRIM(unnest(string_split(prenoms, ','))) AS p
                FROM (SELECT DISTINCT "sexe" AS sexe, "prenoms" AS prenoms FROM {table}
                      WHERE "prenoms" IS NOT NULL AND "prenoms" != '')
            )
            WHERE (sexe, p) IN (
                SELECT (sexe, prenom) FROM _dec_prenom WHERE decision = 'accepte'
                UNION SELECT (sexe, prenom) FROM _dec_ligne WHERE decision = 'accepte'
            )
            """
        )

        # Une ligne par prénom (position conservée) des champs contenant un suspect, avec le
        # prénom retenu ; on ne garde que les champs où au moins un prénom change.
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _prenoms_todo AS
            WITH cand AS (
                SELECT d.rowid AS rid, d."Id_HASH" AS h, d."sexe" AS sexe, d."prenoms" AS prenoms
                FROM {table} d
                JOIN _champs l ON l.sexe = d."sexe" AND l.prenoms = d."prenoms"
            ),
            tok AS (
                SELECT rid, h, sexe, prenoms,
                       generate_subscripts(string_split(prenoms, ','), 1) AS idx,
                       TRIM(unnest(string_split(prenoms, ','))) AS p
                FROM cand
            ),
            eff AS (
                SELECT tok.rid, tok.idx, tok.p,
                       CASE
                           WHEN dl.decision = 'accepte' THEN COALESCE(NULLIF(dl.correction, ''), s.suggestion, tok.p)
                           WHEN dl.decision = 'refuse' THEN tok.p
                           WHEN dp.decision = 'accepte' THEN COALESCE(NULLIF(dp.correction, ''), s.suggestion, tok.p)
                           WHEN dp.decision = 'refuse' THEN tok.p
                           WHEN s.confiance >= ? THEN s.suggestion
                           ELSE tok.p
                       END AS newp,
                       CASE
                           WHEN dl.decision IS NOT NULL THEN 'ligne'
                           WHEN dp.decision IS NOT NULL THEN 'prenom'
                           WHEN s.confiance >= ? THEN 'auto'
                       END AS source
                FROM tok
                LEFT JOIN _dec_ligne dl
                       ON dl.id_hash = tok.h AND dl.sexe = tok.sexe AND dl.prenom = tok.p
                LEFT JOIN _dec_prenom dp ON dp.sexe = tok.sexe AND dp.prenom = tok.p
                LEFT JOIN {SUSPECTS_TABLE} s ON s.sexe = tok.sexe AND s.prenom = tok.p
            )
            SELECT rid,
                   string_agg(newp, ', ' ORDER BY idx) AS new_prenoms,
                   count(*) FILTER (WHERE newp != p AND source = 'auto') AS n_auto,
                   count(*) FILTER (WHERE newp != p AND source IN ('prenom', 'ligne')) AS n_valide
            FROM eff
            GROUP BY rid
            HAVING bool_or(newp != p)
            """,
            [settings.PRENOMS_CONFIANCE_AUTO, settings.PRENOMS_CONFIANCE_AUTO],
        )

        count, n_auto, n_valide = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(n_auto), 0), COALESCE(SUM(n_valide), 0) FROM _prenoms_todo"
        ).fetchone()
        if not count:
            con.execute("DROP TABLE IF EXISTS _prenoms_todo")
            return "Aucune correction de prénom à appliquer."

        ensure_updated_column(con, table)
        condition = "rowid IN (SELECT rid FROM _prenoms_todo)"
        with audit_step(con, table, condition, [], self.label, run_id, ["prenoms"]):
            con.execute(
                f"""
                UPDATE {table}
                SET "prenoms" = t.new_prenoms, "Updated" = TRUE
                FROM _prenoms_todo t
                WHERE {table}.rowid = t.rid
                """
            )

        con.execute("DROP TABLE IF EXISTS _prenoms_todo")
        return (
            f"{count} champ(s) prénoms corrigé(s) : {n_valide} prénom(s) selon vos décisions, "
            f"{n_auto} d'office (confiance ≥ {settings.PRENOMS_CONFIANCE_AUTO}). Rejouer "
            '"Recalculer les colonnes dérivées" et l\'analyse des fautes de frappe.'
        )
