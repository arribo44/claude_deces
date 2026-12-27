"""Requêtes de diagnostic prédéfinies sur la base DuckDB de préparation.

Chaque diagnostic est une clause WHERE fixe (aucune saisie utilisateur) identifiant des
enregistrements suspects. Pour en ajouter un nouveau : ajouter une entrée à CHECKS
ci-dessous, aucune autre modification n'est requise (page de liste et page de détail
génériques dans diagnostics/views.py).

Pour les dates au format "AAAAMMJJ" (date_naissance0, date_deces0), try_strptime renvoie
NULL sans lever d'exception dès que la chaîne ne correspond à aucune date calendaire
réelle : mois ou jour absent (00), mois > 12, jour hors plage du mois (ex. jour 31 pour un
mois de 30 jours, 29 février une année non bissextile), etc.
"""

from django.conf import settings


from preparation.steps.analyze_prenoms_typos import SUSPECT_LINES_TABLE, SUSPECTS_TABLE
from preparation.steps.add_geo_columns import _strip_accents, load_country_names
from preparation.steps.clear_placeholder_names import (
    NOM_PLACEHOLDER_RE,
    PRENOMS_PLACEHOLDER_RE,
    _sql_literal,
)

_TABLE = settings.DUCKDB_TABLE_NAME


def _path_sql(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


# Codes communes connus du COG INSEE : historique depuis 1943 + communes d'outre-mer.
_COG_CODES_SQL = (
    f"SELECT COM FROM read_csv({_path_sql(settings.COG_COMMUNES_HISTORY_PATH)}, header=true, all_varchar=true) "
    f"UNION SELECT COM_COMER FROM read_csv({_path_sql(settings.COG_COMMUNES_COMER_PATH)}, header=true, all_varchar=true)"
)


def _pays_ref_sql() -> str:
    """Code pays 99xxx -> libellé de référence (même règle que l'étape
    normalize_pays_naissance), sous forme de VALUES SQL."""
    names = load_country_names(settings.COUNTRY_CODE_TABLE_PATH)
    values = ", ".join(
        "('{}', '{}')".format(code, _strip_accents(name).replace("’", "'").replace("'", "''"))
        for code, name in names.items()
        if code.startswith("99") and code != "99100"
    )
    return f"SELECT * FROM (VALUES {values}) AS t(code, pays)"


_PAYS_REF_SQL = _pays_ref_sql()

_COMMUNES_REF_PATH = str(settings.COMMUNES_GEONAMES_TABLE_PATH).replace("'", "''")

CHECKS = [
    {
        "slug": "nom_vide",
        "label": "Nom vide ou nul",
        "description": "Enregistrements dont le champ \"nom\" est vide ou nul.",
        "where_sql": "\"nom\" IS NULL OR TRIM(\"nom\") = ''",
    },
    {
        "slug": "prenoms_vide",
        "label": "Prénoms vide ou nul",
        "description": "Enregistrements dont le champ \"prenoms\" est vide ou nul.",
        "where_sql": "\"prenoms\" IS NULL OR TRIM(\"prenoms\") = ''",
    },
    {
        "slug": "date_naissance_invalide",
        "label": "Date de naissance au format incorrect",
        "description": (
            "Enregistrements dont \"date_naissance0\" ne correspond à aucune date "
            "calendaire valide (jour absent, mois absent, jour hors plage du mois, "
            "29 février une année non bissextile, etc.), dont l'année est implausible "
            "(< 1700, y compris le cas \"0000\" — une année 0000/av. J.-C. reste "
            "syntaxiquement valide pour try_strptime, d'où son ajout explicite ici), ou dont "
            "la naissance est postérieure au décès ou à la date du jour."
        ),
        "where_sql": (
            "\"date_naissance0\" IS NULL "
            "OR try_strptime(\"date_naissance0\", '%Y%m%d') IS NULL "
            "OR TRY_CAST(substr(\"date_naissance0\", 1, 4) AS INTEGER) < 1700 "
            "OR (\"date_naissance\" IS NOT NULL AND \"date_deces\" IS NOT NULL "
            "AND \"date_naissance\" > \"date_deces\") "
            "OR \"date_naissance\" > CURRENT_DATE"
        ),
    },
    {
        "slug": "date_deces_invalide",
        "label": "Date de décès au format incorrect",
        "description": (
            "Enregistrements dont \"date_deces0\" ne correspond à aucune date "
            "calendaire valide (jour absent, mois absent, jour hors plage du mois, "
            "29 février une année non bissextile, etc.), ou dont le décès est postérieur à "
            "la date du jour ou antérieur à la naissance."
        ),
        "where_sql": (
            "\"date_deces0\" IS NULL "
            "OR try_strptime(\"date_deces0\", '%Y%m%d') IS NULL "
            "OR \"date_deces\" > CURRENT_DATE "
            "OR (\"date_naissance\" IS NOT NULL AND \"date_deces\" IS NOT NULL "
            "AND \"date_naissance\" > \"date_deces\")"
        ),
    },
    {
        "slug": "age_sup_100",
        "label": "Age > 100 ans",
        "description": "Enregistrements dont le champ \"age\" indique un âge strictement supérieur à 100 ans.",
        "where_sql": '"age" > 100',
    },
    {
        "slug": "pays_naissance_caractere_special",
        "label": "Pays de naissance débutant par un caractère spécial",
        "description": (
            "Enregistrements dont \"pays_naissance\" commence par un caractère de "
            "ponctuation manifestement parasite — \"(\", \"'\", \"#\" ou '\"' — "
            "généralement un pays valide entre parenthèses ou guillemets par erreur de "
            "saisie (ex. \"(ITALIE)\" pour \"ITALIE\")."
        ),
        "where_sql": (
            "\"pays_naissance\" IS NOT NULL "
            "AND substr(\"pays_naissance\", 1, 1) IN ('(', '''', '#', '\"')"
        ),
    },
    {
        "slug": "commune_naissance_prefixe_a",
        "label": "Commune de naissance préfixée par \"A \"",
        "description": (
            "Enregistrements dont \"commune_naissance\" commence par \"A \" — le plus "
            "souvent une ville étrangère précédée de l'article \"à\" sans son accent "
            "(ex. \"A TUNIS\", \"A ALGER\"), à ne pas confondre avec le préfixe \"L \" "
            "(apostrophe manquante, ex. \"L AIGLE\" pour \"L'AIGLE\"), qui lui est "
            "légitime et n'est pas concerné par ce diagnostic."
        ),
        "where_sql": "\"commune_naissance\" LIKE 'A %'",
    },
    {
        "slug": "commune_naissance_incorrecte",
        "label": "Commune de naissance incorrecte (référentiel INSEE)",
        "description": (
            "Enregistrements dont \"code_insee_naissance\" existe dans le référentiel des "
            "communes françaises (COG INSEE, voir DATA/REFERENTIEL/"
            "france_communes_2025_geonames.csv) mais dont \"commune_naissance\" ne "
            "correspond pas au libellé officiel de ce code (accents et casse mis à part)."
        ),
        "where_sql": (
            "\"code_insee_naissance\" IS NOT NULL AND \"code_insee_naissance\" != '' "
            "AND EXISTS ("
            f"SELECT 1 FROM read_csv('{_COMMUNES_REF_PATH}', header=true) c "
            "WHERE c.COM = \"code_insee_naissance\" "
            "AND upper(strip_accents(c.LIBELLE)) != \"commune_naissance\""
            ")"
        ),
    },

    # ------------------------------------------------------------------ Dates et âges
    {
        "slug": "deces_avant_1970",
        "group": "Dates et âges",
        "label": "Décès antérieur à 1970",
        "description": "Décès dont l'année est antérieure à 1970, début théorique du fichier INSEE (déclarations tardives ou erreurs de date).",
        "where_sql": "year(\"date_deces\") < 1970",
    },
    {
        "slug": "deces_futur",
        "group": "Dates et âges",
        "label": "Décès dans le futur",
        "description": "Date de décès postérieure à la date du jour.",
        "where_sql": "\"date_deces\" > current_date",
    },
    {
        "slug": "deces_apres_fichier",
        "group": "Dates et âges",
        "label": "Décès postérieur à l'année du fichier",
        "description": "Année du décès postérieure à l'année du fichier source (\"fichier_origine\") qui le déclare : date de décès probablement erronée.",
        "where_sql": "year(\"date_deces\") > TRY_CAST(\"fichier_origine\" AS INTEGER)",
    },
    {
        "slug": "declaration_tardive_10ans",
        "group": "Dates et âges",
        "label": "Décès déclaré plus de 10 ans après",
        "description": "Décès publié dans un fichier plus de 10 ans après l'année du décès (déclaration très tardive ou date erronée).",
        "where_sql": "TRY_CAST(\"fichier_origine\" AS INTEGER) - year(\"date_deces\") > 10",
    },
    {
        "slug": "age_sup_115",
        "group": "Dates et âges",
        "label": "Âge ≥ 115 ans",
        "description": "Âge au décès d'au moins 115 ans : quasi impossible (doyenne mondiale : 122 ans), date de naissance probablement erronée.",
        "where_sql": "\"age\" >= 115",
    },
    {
        "slug": "naissance_avant_1850",
        "group": "Dates et âges",
        "label": "Naissance avant 1850",
        "description": "Année de naissance antérieure à 1850.",
        "where_sql": "year(\"date_naissance\") < 1850",
    },
    {
        "slug": "naissance_deces_meme_jour",
        "group": "Dates et âges",
        "label": "Naissance et décès le même jour",
        "description": "Date de naissance égale à la date de décès : souvent légitime (nouveau-nés), mais peut révéler une date recopiée.",
        "where_sql": "\"date_naissance\" = \"date_deces\"",
    },
    # ------------------------------------------------------------------ Identité
    {
        "slug": "doublons_probables",
        "group": "Identité",
        "label": "Doublons probables",
        "description": "Même nom, prénoms, date de naissance et date de décès (dates brutes) sur plusieurs lignes : même personne publiée deux fois (ex. Marseille et son arrondissement, correction dans un fichier ultérieur). Requête lourde.",
        "where_sql": (
            "concat_ws('|', \"nom\", \"prenoms\", \"date_naissance0\", \"date_deces0\") IN ("
            "SELECT concat_ws('|', nom, prenoms, date_naissance0, date_deces0) "
            f"FROM {_TABLE} GROUP BY nom, prenoms, date_naissance0, date_deces0 HAVING COUNT(*) > 1)"
        ),
    },
    {
        "slug": "sexe_incoherent_prenom",
        "group": "Identité",
        "label": "Sexe incohérent avec le 1er prénom",
        "description": "Premier prénom porté à plus de 99,5 % par l'autre sexe (prénoms portés par au moins 500 personnes), ex. femme prénommée ANDRE ou JEAN : erreur de sexe ou prénom tronqué (ANDRE pour ANDREE). Requête lourde.",
        "where_sql": (
            "(\"sexe\" || '|' || split_part(\"prenoms\", ',', 1)) IN ("
            "SELECT CASE WHEN pf > 0.995 THEN 'M' ELSE 'F' END || '|' || p1 FROM ("
            "SELECT split_part(prenoms, ',', 1) AS p1, "
            "avg(CASE WHEN sexe = 'F' THEN 1.0 ELSE 0.0 END) AS pf, COUNT(*) AS n "
            f"FROM {_TABLE} WHERE prenoms IS NOT NULL AND prenoms != '' GROUP BY 1"
            ") WHERE n >= 500 AND (pf > 0.995 OR pf < 0.005))"
        ),
    },
    {
        "slug": "prenom_e_final",
        "group": "Identité",
        "label": "Prénom tronqué ou augmenté d'un E final",
        "description": (
            "Premier prénom dont le sexe contredit la présence ou l'absence du E final : "
            "femme prénommée ANDRE alors que ANDREE est un prénom féminin (E manquant), ou "
            "homme prénommé RENEE alors que RENE est masculin (E en trop). Les deux formes "
            "doivent être portées à plus de 95 % par un sexe chacune (prénoms d'au moins "
            "100 personnes). La colonne \"suggestion\" donne le prénom attendu. Requête lourde."
        ),
        "where_sql": (
            "(\"sexe\" || '|' || TRIM(split_part(\"prenoms\", ',', 1))) IN ("
            "WITH s AS ("
            "SELECT TRIM(split_part(prenoms, ',', 1)) AS p, "
            "avg(CASE WHEN sexe = 'F' THEN 1.0 ELSE 0.0 END) AS pf "
            f"FROM {_TABLE} WHERE prenoms IS NOT NULL AND prenoms != '' "
            "GROUP BY 1 HAVING COUNT(*) >= 100) "
            "SELECT 'F|' || m.p FROM s m JOIN s f ON f.p = m.p || 'E' WHERE m.pf < 0.05 AND f.pf > 0.95 "
            "UNION ALL "
            "SELECT 'M|' || f.p FROM s m JOIN s f ON f.p = m.p || 'E' WHERE m.pf < 0.05 AND f.pf > 0.95"
            ")"
        ),
        "extra_columns": [
            (
                "suggestion",
                "CASE WHEN \"sexe\" = 'F' THEN TRIM(split_part(\"prenoms\", ',', 1)) || 'E' "
                "ELSE left(TRIM(split_part(\"prenoms\", ',', 1)), "
                "length(TRIM(split_part(\"prenoms\", ',', 1))) - 1) END",
            ),
        ],
    },
    {
        "slug": "prenom_faute_frappe",
        "group": "Identité",
        "label": "Faute de frappe probable dans les prénoms",
        "description": (
            "Au moins un prénom rare (3 occurrences au plus pour ce sexe, 5 lettres et plus) "
            "situé à une seule faute de frappe d'un prénom fréquent du même sexe (au moins "
            "1 000 occurrences), ex. \"MATHURNIN\" → \"MATHURIN\", \"IMILIENNE\" → "
            "\"EMILIENNE\". La colonne \"suggestion\" donne la correction proposée. "
            "Peut signaler de vrais prénoms rares ou étrangers : à vérifier au cas par cas. "
            "Nécessite l'étape \"Analyser les fautes de frappe probables dans les prénoms\" "
            f"(table \"{SUSPECTS_TABLE}\")."
        ),
        "where_sql": (
            "(\"sexe\" || '|' || \"prenoms\") IN "
            f"(SELECT sexe || '|' || prenoms FROM {SUSPECT_LINES_TABLE})"
        ),
        "extra_columns": [
            (
                "suggestion",
                f"(SELECT l.suggestion FROM {SUSPECT_LINES_TABLE} l "
                f"WHERE l.sexe = {_TABLE}.\"sexe\" AND l.prenoms = {_TABLE}.\"prenoms\")",
            ),
        ],
    },
    {
        "slug": "nom_mention_etat_civil",
        "group": "Identité",
        "label": "Mention d'état civil dans le nom",
        "description": "Nom contenant EPOUSE, EP, VEUVE, VVE ou DIVORCEE (ex. \"DOUCET VVE BLANCHIER\") : nom de naissance et nom d'usage mélangés. \"DIT\"/\"DITE\" n'est pas concerné (fait partie de vrais noms).",
        "where_sql": "regexp_matches(\"nom\", '\\b(EPOUSE|EP|VEUVE|VVE|DIVORCEE)\\b')",
    },
    {
        "slug": "nom_une_lettre",
        "group": "Identité",
        "label": "Nom d'une seule lettre",
        "description": "Nom réduit à une seule lettre (initiale ou saisie incomplète).",
        "where_sql": "length(\"nom\") = 1",
    },
    {
        "slug": "prenoms_6_et_plus",
        "group": "Identité",
        "label": "6 prénoms ou plus",
        "description": "Au moins 6 prénoms : souvent légitime, mais peut contenir des mentions parasites (\"PRENOM, USUEL\", \"AUSSI, PRENOMME\"...).",
        "where_sql": "\"nbre_prenom\" >= 6",
    },
    # ------------------------------------------------------------------ Géographie
    {
        "slug": "code_deces_vide",
        "group": "Géographie",
        "label": "Code commune de décès vide",
        "description": "\"code_insee_deces\" vide ou nul : lieu de décès inconnu.",
        "where_sql": "\"code_insee_deces\" IS NULL OR TRIM(\"code_insee_deces\") = ''",
    },
    {
        "slug": "commune_deces_vide_fr",
        "group": "Géographie",
        "label": "Commune de décès vide (code français)",
        "description": "\"commune_deces\" vide alors que \"code_insee_deces\" désigne une commune française (code hors 99xxx).",
        "where_sql": "(\"commune_deces\" IS NULL OR TRIM(\"commune_deces\") = '') AND TRIM(\"code_insee_deces\") != '' AND \"code_insee_deces\" NOT LIKE '99%'",
    },
    {
        "slug": "commune_naissance_vide_fr",
        "group": "Géographie",
        "label": "Commune de naissance vide (code français)",
        "description": "\"commune_naissance\" vide alors que \"code_insee_naissance\" désigne une commune française (code hors 99xxx).",
        "where_sql": "(\"commune_naissance\" IS NULL OR TRIM(\"commune_naissance\") = '') AND TRIM(\"code_insee_naissance\") != '' AND \"code_insee_naissance\" NOT LIKE '99%'",
    },
    {
        "slug": "code_naissance_hors_cog",
        "group": "Géographie",
        "label": "Code de naissance inconnu du COG",
        "description": "Code de naissance français (hors 99xxx) absent de l'historique COG INSEE depuis 1943 et des communes d'outre-mer : Algérie française (91 à 94), anciens codes de Mayotte (985xx), codes erronés.",
        "where_sql": f"\"code_insee_naissance\" NOT LIKE '99%' AND \"code_insee_naissance\" NOT IN ({_COG_CODES_SQL})",
    },
    {
        "slug": "code_deces_hors_cog",
        "group": "Géographie",
        "label": "Code de décès inconnu du COG",
        "description": "Code de décès français (hors 99xxx) absent de l'historique COG INSEE depuis 1943 et des communes d'outre-mer.",
        "where_sql": f"TRIM(\"code_insee_deces\") != '' AND \"code_insee_deces\" NOT LIKE '99%' AND \"code_insee_deces\" NOT IN ({_COG_CODES_SQL})",
    },
    {
        "slug": "commune_fictive",
        "group": "Géographie",
        "label": "Commune fictive (code xx990)",
        "description": "Code de naissance ou de décès en xx990 (\"COMMUNE FICTIVE\") : convention INSEE pour une commune inconnue dans le département.",
        "where_sql": "\"code_insee_naissance\" LIKE '__990' OR \"code_insee_deces\" LIKE '__990'",
    },
    {
        "slug": "code_bidon",
        "group": "Géographie",
        "label": "Code commune bidon",
        "description": "Code de naissance ou de décès 99999, 99990, 99000 ou 00000 : lieu inconnu.",
        "where_sql": "\"code_insee_naissance\" IN ('99999', '99990', '99000', '00000') OR \"code_insee_deces\" IN ('99999', '99990', '99000', '00000')",
    },
    {
        "slug": "pays_autres_etranger",
        "group": "Géographie",
        "label": "Pays de naissance « AUTRES ÉTRANGER »",
        "description": "Pays de naissance générique, non rattaché à un pays (codes pays absents du référentiel).",
        "where_sql": "\"pays_naissance\" = 'AUTRES ÉTRANGER'",
    },
    {
        "slug": "continent_naissance_inconnu",
        "group": "Géographie",
        "label": "Continent de naissance inconnu",
        "description": "\"db_continent\" vide : pays de naissance non reconnu.",
        "where_sql": "\"db_continent\" IS NULL",
    },
    {
        "slug": "continent_deces_inconnu",
        "group": "Géographie",
        "label": "Continent de décès inconnu",
        "description": "\"dd_continent\" vide : lieu de décès inconnu ou pays non reconnu.",
        "where_sql": "\"dd_continent\" IS NULL",
    },
    {
        "slug": "distance_manquante",
        "group": "Géographie",
        "label": "Distance naissance/décès manquante",
        "description": "Naissance et décès dans deux communes françaises différentes mais \"Distance\" non calculée : au moins un des deux codes est absent du référentiel 2025 géolocalisé (arrondissements, communes fusionnées, anciens codes).",
        "where_sql": "\"Distance\" IS NULL AND \"iso_commune\" = 0 AND \"code_insee_naissance\" NOT LIKE '99%' AND \"code_insee_deces\" NOT LIKE '99%' AND TRIM(\"code_insee_deces\") != ''",
    },
    # ------------------------------------------------------------------ Cohérence (garde-fous)
    {
        "slug": "colonnes_derivees_perimees",
        "group": "Cohérence (garde-fous)",
        "label": "Colonnes dérivées périmées",
        "description": "\"age\", \"jour\", \"nbre_prenom\" ou \"long_nom\" ne correspondent plus aux dates / nom / prénoms : rejouer l'étape \"Recalculer les colonnes dérivées\".",
        "where_sql": (
            "\"age\" IS DISTINCT FROM CAST(date_part('year', age(\"date_deces\", \"date_naissance\")) AS INTEGER) "
            "OR \"jour\" IS DISTINCT FROM date_diff('day', \"date_naissance\", \"date_deces\") "
            "OR \"long_nom\" IS DISTINCT FROM LENGTH(\"nom\") "
            "OR \"nbre_prenom\" IS DISTINCT FROM (CASE WHEN \"prenoms\" IS NULL OR TRIM(\"prenoms\") = '' "
            "THEN 0 ELSE len(str_split(\"prenoms\", ',')) END)"
        ),
    },
    {
        "slug": "pays_naissance_non_normalise",
        "group": "Cohérence (garde-fous)",
        "label": "Pays de naissance non normalisé",
        "description": "Naissance à l'étranger (code 99xxx du référentiel pays.csv) dont \"pays_naissance\" diffère du libellé de référence du code : rejouer l'étape \"Normaliser le pays de naissance\".",
        "where_sql": (
            f"\"code_insee_naissance\" IN (SELECT code FROM ({_PAYS_REF_SQL})) "
            f"AND (\"code_insee_naissance\" || '|' || COALESCE(\"pays_naissance\", '')) "
            f"NOT IN (SELECT code || '|' || pays FROM ({_PAYS_REF_SQL}))"
        ),
    },
    {
        "slug": "nom_prenom_bouche_trou",
        "group": "Cohérence (garde-fous)",
        "label": "Nom ou prénoms bouche-trou",
        "description": "Nom ou prénoms valant un bouche-trou (X, INCONNU, SANS, PRENOM...) : rejouer l'étape \"Vider les noms / prénoms bouche-trous\".",
        "where_sql": (
            f"regexp_full_match(\"prenoms\", {_sql_literal(PRENOMS_PLACEHOLDER_RE)}) "
            f"OR regexp_full_match(\"nom\", {_sql_literal(NOM_PLACEHOLDER_RE)})"
        ),
    },
]

# Groupe d'affichage des diagnostics historiques (ceux ajoutés depuis portent leur "group").
_DEFAULT_GROUPS = {
    "nom_vide": "Identité",
    "prenoms_vide": "Identité",
    "date_naissance_invalide": "Dates et âges",
    "date_deces_invalide": "Dates et âges",
    "age_sup_100": "Dates et âges",
}
for _check in CHECKS:
    _check.setdefault("group", _DEFAULT_GROUPS.get(_check["slug"], "Géographie"))

GROUP_ORDER = ["Identité", "Dates et âges", "Géographie", "Cohérence (garde-fous)"]
CHECKS.sort(key=lambda c: GROUP_ORDER.index(c["group"]))

CHECKS_BY_SLUG = {c["slug"]: c for c in CHECKS}


def check_source_sql(check) -> str:
    """Source FROM d'un diagnostic pour l'affichage détaillé et l'export : la table elle-même,
    ou, si le diagnostic déclare des "extra_columns" (ex. une suggestion de correction), une
    sous-requête déjà filtrée sur le diagnostic qui ajoute ces colonnes calculées (filtrer
    d'abord évite d'évaluer l'expression sur les 29 M de lignes)."""
    extra = check.get("extra_columns") or []
    if not extra:
        return _TABLE
    extra_sql = ", ".join(f'{expr} AS "{name}"' for name, expr in extra)
    return f'(SELECT {extra_sql}, * FROM {_TABLE} WHERE {check["where_sql"]}) AS diag'
