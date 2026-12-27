"""Repérage des jumeaux et des fratries probables.

Le fichier des décès ne donne pas les parents : on rapproche les personnes de même nom, nées au
même endroit. L'indice de confiance estime la part de vraies familles parmi ces rapprochements.
Deux naissances espacées de 31 à 250 jours ne peuvent pas être de la même mère : leur fréquence
mesure donc celle des simples homonymes, que l'on compare à la fréquence observée le même jour
(jumeaux) ou avec un écart plausible (frères et sœurs). Le résultat dépend surtout du nombre de
personnes portant ce nom au même endroit. Commande de calibrage : "calibrer_fratries"."""

from django.conf import settings

# Au-delà de cet effectif (même nom, même lieu), les homonymes noient les fratries.
EFFECTIF_MAX_FRATRIE = 15
ECART_MAX_JOURS = 3650
ETENDUE_MAX_ANS = 25

EFFECTIFS = [2, 3, 5, 8, 15, 30, 50]  # bornes hautes ; au-delà : dernière tranche
ECARTS = [(300, 730), (731, 1460), (1461, 2555), (2556, ECART_MAX_JOURS)]
IMPOSSIBLE = (31, 250)


def tranche_effectif_sql(column: str) -> str:
    cases = " ".join(f"WHEN {column} <= {b} THEN {i}" for i, b in enumerate(EFFECTIFS))
    return f"CASE {cases} ELSE {len(EFFECTIFS)} END"


def tranche_ecart_sql(column: str) -> str:
    cases = " ".join(f"WHEN {column} BETWEEN {a} AND {b} THEN {i + 1}" for i, (a, b) in enumerate(ECARTS))
    return f"CASE WHEN {column} = 0 THEN 0 {cases} END"


def create_personnes(con):
    """Table temporaire _personnes : une ligne par personne utilisable, avec son groupe `g`
    (nom + lieu de naissance) et l'effectif `n` de ce groupe."""
    table = settings.DUCKDB_TABLE_NAME
    # Lieu : commune actuelle, ou arrondissement à Paris, Lyon et Marseille ; à l'étranger,
    # code pays + commune. Lieux connus seulement par département (Algérie) : écartés.
    lieu = """
        CASE
            WHEN "code_insee_naissance" LIKE '99%' THEN
                CASE WHEN TRIM("commune_naissance") != '' THEN "code_insee_naissance" || '|' || "commune_naissance" END
            WHEN "db_code_actuel" IN ('75056', '69123', '13055') THEN "code_insee_naissance"
            ELSE "db_code_actuel"
        END
    """
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _personnes AS
        WITH base AS (
            SELECT rowid AS rid, hash("nom", {lieu}) AS g, hash("prenoms") AS p,
                   CAST("date_naissance" AS DATE) AS d, "code_insee_naissance" LIKE '99%' AS etranger,
                   hash("date_deces0", "code_insee_deces", "fichier_origine", "sexe") AS ordre
            FROM {table}
            WHERE NOT "est_doublon" AND "db_precision" = 'exacte'
              AND TRIM("nom") != '' AND TRIM("prenoms") != '' AND ({lieu}) IS NOT NULL
              -- 1er janvier à l'étranger : le plus souvent une date par défaut.
              AND NOT ("code_insee_naissance" LIKE '99%' AND substr("date_naissance0", 5, 4) = '0101')
        ),
        -- Mêmes prénoms le même jour : une seule personne, publiée avec deux dates de décès. La
        -- ligne gardée ne doit pas dépendre de l'ordre physique de la table (rejeu identique).
        uniques AS (SELECT g, d, etranger, min_by(rid, ordre) AS rid FROM base GROUP BY g, d, p, etranger),
        effectifs AS (SELECT g, COUNT(*) AS n FROM uniques GROUP BY g HAVING COUNT(*) > 1)
        SELECT rid, g, d, etranger, n, {tranche_effectif_sql('n')} AS tranche
        FROM uniques JOIN effectifs USING (g)
        """
    )


def calibrer(con) -> list:
    """[(étranger, tranche d'effectif, tranche d'écart, paires, confiance en %)]."""
    create_personnes(con)
    ecarts = "[" + ", ".join(str(b - a + 1) for a, b in ECARTS) + "]"
    largeur = IMPOSSIBLE[1]
    return con.execute(
        f"""
        WITH jumeaux AS (
            SELECT etranger, tranche, 0 AS e, SUM(k * (k - 1) / 2) AS paires
            FROM (SELECT g, d, etranger, tranche, COUNT(*) AS k FROM _personnes GROUP BY ALL HAVING COUNT(*) > 1)
            GROUP BY ALL
        ),
        cases AS (SELECT *, date_diff('day', DATE '1800-01-01', d) AS j FROM _personnes),
        voisins AS (SELECT *, unnest([j // {largeur}, j // {largeur} + 1]) AS c FROM cases),
        bruit AS (
            SELECT a.etranger, a.tranche, COUNT(*) / {IMPOSSIBLE[1] - IMPOSSIBLE[0] + 1}.0 AS par_jour
            FROM voisins a JOIN cases b ON a.g = b.g AND b.j // {largeur} = a.c
            WHERE b.j - a.j BETWEEN {IMPOSSIBLE[0]} AND {IMPOSSIBLE[1]}
            GROUP BY ALL
        ),
        fratries AS (
            SELECT a.etranger, a.tranche, {tranche_ecart_sql('b.j - a.j')} AS e, COUNT(*) AS paires
            FROM cases a JOIN cases b ON a.g = b.g AND b.j > a.j
            WHERE a.n <= {EFFECTIF_MAX_FRATRIE} AND b.j - a.j BETWEEN {ECARTS[0][0]} AND {ECART_MAX_JOURS}
            GROUP BY ALL
        )
        SELECT etranger, tranche, e, paires,
               -- Homonymes nés le même jour : deux fois moins de paires que pour un écart de x
               -- jours, qui se produit dans les deux sens (a avant b, ou b avant a).
               CAST(floor(100 * greatest(0, 1 - par_jour * CASE WHEN e = 0 THEN 0.5 ELSE {ecarts}[e] END / paires)) AS INTEGER)
        FROM (SELECT * FROM jumeaux UNION ALL SELECT * FROM fratries) JOIN bruit USING (etranger, tranche)
        ORDER BY 1, 2, 3
        """
    ).fetchall()
