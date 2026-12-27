from collections import defaultdict

from django import forms
from django.conf import settings

from ..registry import BaseStepHandler, register_step

# Table (base de préparation) où sont rangés les prénoms suspects et leur suggestion ; lue
# par le diagnostic "Faute de frappe probable dans les prénoms" (diagnostics/checks.py).
SUSPECTS_TABLE = "prenoms_suspects"
# Champs "prenoms" complets (par sexe) contenant au moins un prénom suspect, avec la ou les
# suggestions : permet au diagnostic une simple jointure sur 29 M de lignes au lieu de
# comparer chaque ligne à la liste des suspects.
SUSPECT_LINES_TABLE = "prenoms_suspects_lignes"

# Un prénom est "rare" s'il apparaît au plus RARE_MAX fois pour ce sexe, "fréquent" à partir
# de FREQUENT_MIN fois. Un prénom rare à une seule opération près (insertion, suppression,
# substitution ou inversion de deux lettres voisines) d'un prénom fréquent du même sexe est
# suspect. Les prénoms de moins de MIN_LENGTH lettres sont ignorés : trop de vrais prénoms
# courts sont à une lettre d'un prénom fréquent (EVAN/EVA, ANAS/ANAIS).
RARE_MAX = 3
FREQUENT_MIN = 1000
MIN_LENGTH = 5


@register_step
class AnalyzePrenomsTyposStepHandler(BaseStepHandler):
    slug = "analyze_prenoms_typos"
    category = "nom_prenom"
    label = "Analyser les fautes de frappe probables dans les prénoms (rapidfuzz)"
    description = (
        "Analyse sans modifier les données : repère, pour chaque sexe, les prénoms rares "
        f"(au plus {RARE_MAX} occurrences, au moins {MIN_LENGTH} lettres) situés à une seule "
        "faute de frappe (lettre ajoutée, manquante, remplacée ou deux lettres inversées) "
        f"d'un prénom fréquent (au moins {FREQUENT_MIN} occurrences), ex. \"MATHURNIN\" → "
        "\"MATHURIN\". Le résultat est rangé dans la table \"prenoms_suspects\", affichée "
        "par le diagnostic \"Faute de frappe probable dans les prénoms\" et la page "
        "\"Prénoms à valider\", avec un indice de confiance (0-100) qui décide si la "
        "correction est appliquée d'office, soumise à validation ou ignorée. À rejouer après "
        "une modification des prénoms."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from rapidfuzz import process
        from rapidfuzz.distance import OSA

        from prenoms.scoring import confidence

        table = settings.DUCKDB_TABLE_NAME
        rows = con.execute(
            f"""
            WITH t AS (
                SELECT "sexe" AS sexe, TRIM(unnest(string_split("prenoms", ','))) AS p
                FROM {table}
                WHERE "prenoms" IS NOT NULL AND "prenoms" != ''
            )
            SELECT sexe, p, COUNT(*) FROM t WHERE p != '' GROUP BY ALL
            """
        ).fetchall()

        counts = defaultdict(dict)
        for sexe, prenom, n in rows:
            counts[sexe][prenom] = n

        suspects = []
        for sexe, by_name in counts.items():
            frequent = [p for p, n in by_name.items() if n >= FREQUENT_MIN]
            for prenom, n in by_name.items():
                if n > RARE_MAX or len(prenom) < MIN_LENGTH:
                    continue
                # Fragment de prénom composé coupé par la virgule ("JEAN, -ANTOINE") : ce
                # n'est pas une faute de frappe, la suggestion serait fausse.
                if prenom.startswith("-") or prenom.endswith("-"):
                    continue
                # OSA : distance de Levenshtein + inversion de deux lettres voisines
                # (MAIRE/MARIE) comptée comme une seule faute.
                match = process.extractOne(prenom, frequent, scorer=OSA.distance, score_cutoff=1)
                if match:
                    suggestion = match[0]
                    other_sex = counts["F" if sexe == "M" else "M"].get(prenom, 0)
                    score, kind = confidence(prenom, suggestion, n, by_name[suggestion], other_sex)
                    suspects.append(
                        (sexe, prenom, suggestion, n, by_name[suggestion], kind, score, other_sex)
                    )

        # Insertion en bloc (listes passées en paramètres puis dépliées) : executemany ligne à
        # ligne est très lent sous DuckDB.
        columns = list(zip(*suspects)) if suspects else [[] for _ in range(8)]
        con.execute(
            f"""
            CREATE OR REPLACE TABLE {SUSPECTS_TABLE} AS
            SELECT CAST(unnest(?) AS VARCHAR) AS sexe, CAST(unnest(?) AS VARCHAR) AS prenom,
                   CAST(unnest(?) AS VARCHAR) AS suggestion,
                   CAST(unnest(?) AS BIGINT) AS n_prenom, CAST(unnest(?) AS BIGINT) AS n_suggestion,
                   CAST(unnest(?) AS VARCHAR) AS type_faute, CAST(unnest(?) AS INTEGER) AS confiance,
                   CAST(unnest(?) AS BIGINT) AS n_autre_sexe
            """,
            [list(c) for c in columns],
        )
        con.execute(
            f"""
            CREATE OR REPLACE TABLE {SUSPECT_LINES_TABLE} AS
            WITH tok AS (
                SELECT sexe, prenoms, TRIM(unnest(string_split(prenoms, ','))) AS p
                FROM (SELECT DISTINCT "sexe" AS sexe, "prenoms" AS prenoms FROM {table}
                      WHERE "prenoms" IS NOT NULL AND "prenoms" != '')
            )
            SELECT tok.sexe, tok.prenoms,
                   string_agg(s.prenom || ' → ' || s.suggestion, ', ') AS suggestion
            FROM tok JOIN {SUSPECTS_TABLE} s ON s.sexe = tok.sexe AND s.prenom = tok.p
            GROUP BY tok.sexe, tok.prenoms
            """
        )

        rows_hit = con.execute(
            f"""
            SELECT COALESCE(SUM(n_prenom), 0) FROM {SUSPECTS_TABLE}
            """
        ).fetchone()[0]
        n_auto = sum(1 for x in suspects if x[6] >= settings.PRENOMS_CONFIANCE_AUTO)
        n_review = sum(
            1 for x in suspects
            if settings.PRENOMS_CONFIANCE_MIN <= x[6] < settings.PRENOMS_CONFIANCE_AUTO
        )
        return (
            f'{len(suspects)} prénom(s) suspect(s) rangé(s) dans "{SUSPECTS_TABLE}" '
            f"({rows_hit} occurrence(s)) : {n_auto} à corriger d'office (confiance ≥ "
            f"{settings.PRENOMS_CONFIANCE_AUTO}), {n_review} à valider, "
            f"{len(suspects) - n_auto - n_review} non proposé(s). Aucune donnée modifiée."
        )
