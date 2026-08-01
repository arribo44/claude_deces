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
]

CHECKS_BY_SLUG = {c["slug"]: c for c in CHECKS}
