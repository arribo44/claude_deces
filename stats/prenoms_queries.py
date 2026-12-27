from django.conf import settings

from core.duckdb_utils import get_columns
from core.duckdb_utils import table_exists as _table_exists


def table_exists(con) -> bool:
    return _table_exists(con, settings.PRENOMS_TABLE_NAME)


def get_years(con) -> list:
    if not table_exists(con):
        return []
    return [
        r[0]
        for r in con.execute(
            f"SELECT DISTINCT FICHIER FROM {settings.PRENOMS_TABLE_NAME} ORDER BY 1"
        ).fetchall()
    ]


def get_top_prenoms(con, annee: str, sexe: str, limit: int = 15) -> list:
    """Prénoms de naissance (EVT="DB", LEVEL="P" — premier prénom donné) les plus fréquents
    pour l'année et le sexe demandés."""
    return con.execute(
        f"""
        SELECT PRENOM, COUNT(*) AS nb
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE FICHIER = ? AND EVT = 'DB' AND LEVEL = 'P' AND SEXE = ?
        GROUP BY PRENOM
        ORDER BY nb DESC, PRENOM
        LIMIT ?
        """,
        [annee, sexe, limit],
    ).fetchall()


def get_kpis(con, annee: str) -> dict:
    row = con.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE EVT = 'DB' AND LEVEL = 'P') AS naissances,
            COUNT(DISTINCT PRENOM) FILTER (WHERE EVT = 'DB' AND LEVEL = 'P') AS prenoms_distincts,
            COUNT(*) FILTER (WHERE EVT = 'DB' AND LEVEL = 'S') AS prenoms_composes
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE FICHIER = ?
        """,
        [annee],
    ).fetchone()
    keys = ["naissances", "prenoms_distincts", "prenoms_composes"]
    return dict(zip(keys, row))


def get_decades(con) -> list:
    """Décennies de naissance disponibles (1970, 1980...), déduites de la colonne "DATE"
    des lignes de naissance (EVT="DB"). Couverture limitée aux années de fichier_origine
    déjà traitées par l'étape "Table PROD des PRENOMS" (voir Préparation)."""
    if not table_exists(con):
        return []
    rows = con.execute(
        f"""
        SELECT DISTINCT (YEAR("DATE") // 10) * 10 AS decade
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE EVT = 'DB' AND LEVEL = 'P' AND "DATE" IS NOT NULL
        ORDER BY 1
        """
    ).fetchall()
    return [int(r[0]) for r in rows]


def get_top_prenoms_by_decade(con, decade: int, sexe: str, limit: int = 15) -> list:
    """Prénoms de naissance (premier prénom) les plus fréquents pour une décennie de
    naissance (ex. 1970 -> [1970, 1980[) et un sexe donnés."""
    where_sexe = "AND SEXE = ?" if sexe in ("M", "F") else ""
    params = [decade, decade + 10]
    if sexe in ("M", "F"):
        params.append(sexe)
    params.append(limit)
    return con.execute(
        f"""
        SELECT PRENOM, COUNT(*) AS nb
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE EVT = 'DB' AND LEVEL = 'P'
          AND YEAR("DATE") >= ? AND YEAR("DATE") < ?
          {where_sexe}
        GROUP BY PRENOM
        ORDER BY nb DESC, PRENOM
        LIMIT ?
        """,
        params,
    ).fetchall()


def get_diversity_by_year_by_sexe(con) -> dict:
    """Indice de diversité de Simpson (1 - somme des parts au carré) par année de naissance,
    pour Tout/Hommes/Femmes : proche de 1 = prénoms très diversifiés cette année-là, proche
    de 0 = concentrés sur peu de prénoms. Calculé en Python à partir des comptages bruts
    (volume modeste : quelques milliers de lignes prénom x année x sexe)."""
    rows = con.execute(
        f"""
        SELECT YEAR("DATE") AS annee, SEXE, PRENOM, COUNT(*) AS nb
        FROM {settings.PRENOMS_TABLE_NAME}
        WHERE EVT = 'DB' AND LEVEL = 'P' AND "DATE" IS NOT NULL
        GROUP BY annee, SEXE, PRENOM
        """
    ).fetchall()

    counts = {}
    for annee, sexe, prenom, nb in rows:
        counts.setdefault((int(annee), "total"), {})
        counts[(int(annee), "total")][prenom] = counts[(int(annee), "total")].get(prenom, 0) + nb
        counts.setdefault((int(annee), sexe), {})
        counts[(int(annee), sexe)][prenom] = counts[(int(annee), sexe)].get(prenom, 0) + nb

    def simpson(prenom_counts: dict) -> float:
        total = sum(prenom_counts.values())
        if not total:
            return 0.0
        return 1 - sum((n / total) ** 2 for n in prenom_counts.values())

    annees = sorted({a for a, _serie in counts.keys()})
    result = {"annees": annees, "total": [], "hommes": [], "femmes": []}
    for annee in annees:
        result["total"].append(round(simpson(counts.get((annee, "total"), {})), 4))
        result["hommes"].append(round(simpson(counts.get((annee, "M"), {})), 4))
        result["femmes"].append(round(simpson(counts.get((annee, "F"), {})), 4))
    return result


def get_epicene_prenoms(con, min_count: int = 10, limit: int = 15) -> list:
    """Prénoms donnés aux deux sexes de façon significative (au moins min_count occurrences
    de chaque côté, pour écarter le bruit des saisies erronées), triés par effectif total
    décroissant. Retourne des tuples (prenom, nb_hommes, nb_femmes)."""
    return con.execute(
        f"""
        WITH counts AS (
            SELECT PRENOM,
                COUNT(*) FILTER (WHERE SEXE = 'M') AS nb_m,
                COUNT(*) FILTER (WHERE SEXE = 'F') AS nb_f
            FROM {settings.PRENOMS_TABLE_NAME}
            WHERE EVT = 'DB' AND LEVEL = 'P'
            GROUP BY PRENOM
        )
        SELECT PRENOM, nb_m, nb_f
        FROM counts
        WHERE nb_m >= ? AND nb_f >= ?
        ORDER BY (nb_m + nb_f) DESC
        LIMIT ?
        """,
        [min_count, min_count, limit],
    ).fetchall()


def get_unique_prenoms_count(con) -> int:
    """Nombre de prénoms de naissance (premier prénom) donnés une seule fois dans toute la
    base actuellement chargée."""
    return con.execute(
        f"""
        SELECT COUNT(*) FROM (
            SELECT PRENOM FROM {settings.PRENOMS_TABLE_NAME}
            WHERE EVT = 'DB' AND LEVEL = 'P'
            GROUP BY PRENOM HAVING COUNT(*) = 1
        )
        """
    ).fetchone()[0]


# --- Pages "Évolution" et "Palmarès" -----------------------------------------------------------
# Une "part" est toujours rapportée au nombre de personnes, c'est-à-dire de premiers prénoms
# (LEVEL = "P") : le nombre brut dépend surtout de la génération, plus ou moins décédée.

# Le département se déduit du code de la commune actuelle (3 caractères outre-mer).
_DEPT = "left(code_commune, CASE WHEN left(code_commune, 2) IN ('97', '98') THEN 3 ELSE 2 END)"
PAYS_FRANCE = ("FRANCE", "FRANCE OU ANCIENS TERRITOIRES FRANÇAIS")
ETRANGER = "99"
_ETRANGER = f"(code_commune IS NULL AND PAYS NOT IN {PAYS_FRANCE})"


def has_communes(con) -> bool:
    """Faux pour une table remplie avant l'ajout de "code_commune" : pas de filtre par lieu."""
    return "code_commune" in get_columns(con, settings.PRENOMS_TABLE_NAME)


def _lieu(f: dict):
    """Condition sur le lieu demandé (commune, département ou étranger), ou None."""
    if f.get("code"):
        return "code_commune = ?", [f["code"]]
    if f.get("dept") == ETRANGER:
        return _ETRANGER, []
    if f.get("dept"):
        return "starts_with(code_commune, ?)", [f["dept"]]
    return None


def _filtre(f: dict, avec_lieu: bool = True):
    """Événement, sexe, années et lieu demandés (pas le rang du prénom)."""
    clauses = ["EVT = ?", '"DATE" >= make_date(?, 1, 1)', '"DATE" < make_date(?, 1, 1)']
    params = [f["evt"], f["de"], f["a"] + 1]
    if f.get("sexe"):
        clauses.append("SEXE = ?")
        params.append(f["sexe"])
    lieu = _lieu(f) if avec_lieu else None
    if lieu:
        clauses.append(lieu[0])
        params += lieu[1]
    return " AND ".join(clauses), params


def _cite(f: dict) -> str:
    """Lignes où le prénom est cité au rang demandé (premier, suivant, ou les deux)."""
    return f"PRENOM = ? AND LEVEL = '{f['level']}'" if f.get("level") in ("P", "S") else "PRENOM = ?"


def get_last_year(con) -> int:
    return con.execute(f'SELECT year(max("DATE")) FROM {settings.PRENOMS_TABLE_NAME}').fetchone()[0]


def get_evolution(con, prenoms: list, f: dict) -> dict:
    """{année: (personnes, [citations de chaque prénom])}."""
    where, params = _filtre(f)
    colonnes = ", ".join(f"COUNT(*) FILTER ({_cite(f)})" for _ in prenoms)
    rows = con.execute(
        f"""
        SELECT CAST(year("DATE") AS INTEGER) AS annee, COUNT(*) FILTER (LEVEL = 'P'), {colonnes}
        FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} GROUP BY 1
        """,
        [*prenoms, *params],
    ).fetchall()
    return {r[0]: (r[1], list(r[2:])) for r in rows}


def get_profil(con, prenom: str, f: dict) -> dict:
    """Répartition par sexe (au rang demandé) et par rang (premier ou suivant)."""
    where, params = _filtre(f)
    keys = ("femmes", "hommes", "premier", "suivant")
    row = con.execute(
        f"""
        SELECT COUNT(*) FILTER (SEXE = 'F' AND {_cite(f)}), COUNT(*) FILTER (SEXE = 'M' AND {_cite(f)}),
               COUNT(*) FILTER (LEVEL = 'P'), COUNT(*) FILTER (LEVEL = 'S')
        FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} AND PRENOM = ?
        """,
        [prenom, prenom, *params, prenom],
    ).fetchone()
    return dict(zip(keys, row))


def get_prenoms_proches(con, prenom: str, limit: int = 6) -> list:
    """Prénoms de la table les plus ressemblants, pour une saisie introuvable."""
    rows = con.execute(
        f"""
        SELECT PRENOM FROM {settings.PRENOMS_TABLE_NAME} WHERE EVT = 'DB' GROUP BY PRENOM
        HAVING COUNT(*) >= 5 AND (starts_with(PRENOM, $1) OR jaro_winkler_similarity(PRENOM, $1) > 0.88)
        ORDER BY starts_with(PRENOM, $1) DESC, COUNT(*) DESC, PRENOM LIMIT {int(limit)}
        """,
        [prenom],
    ).fetchall()
    return [r[0] for r in rows]


def get_lieux(con, prenom: str, f: dict, par: str, minimum: int = 20, limit: int = 15) -> list:
    """[(code ou pays, citations, pour 1 000 personnes)], là où le prénom est le plus fréquent.
    par : "dept", "commune" (celles du département demandé, s'il y en a un) ou "pays" (étranger)."""
    where, params = _filtre(f, avec_lieu=par == "commune")
    colonne, hors = {
        "dept": (_DEPT, "code_commune IS NOT NULL"),
        "commune": ("code_commune", "code_commune IS NOT NULL"),
        "pays": ("PAYS", _ETRANGER),
    }[par]
    return con.execute(
        f"""
        SELECT {colonne} AS lieu, COUNT(*) FILTER ({_cite(f)}) AS n,
               1000.0 * n / COUNT(*) FILTER (LEVEL = 'P') AS pour_mille
        FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} AND {hors}
        GROUP BY 1 HAVING n >= {int(minimum)} ORDER BY pour_mille DESC, lieu LIMIT {int(limit)}
        """,
        [prenom, *params],
    ).fetchall()


def get_palmares(con, f: dict, limit: int = 20) -> list:
    """[(prénom, citations)] les plus fréquents."""
    where, params = _filtre(f)
    niveau = f"AND LEVEL = '{f['level']}'" if f.get("level") in ("P", "S") else ""
    return con.execute(
        f"""
        SELECT PRENOM, COUNT(*) AS n FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} {niveau}
        GROUP BY 1 ORDER BY n DESC, 1 LIMIT {int(limit)}
        """,
        params,
    ).fetchall()


def get_typiques(con, f: dict, limit: int = 10) -> list:
    """[(prénom, citations dans le lieu demandé, fois plus fréquent qu'ailleurs)] : prénoms les
    plus surreprésentés, parmi ceux portés par au moins 1 personne sur 1 000 (et au moins 20)
    et au moins 1,5 fois plus fréquents qu'ailleurs."""
    where, params = _filtre(f, avec_lieu=False)
    ici, ici_params = _lieu(f)
    ici = f"coalesce({ici}, FALSE)"
    niveau = f"AND LEVEL = '{f['level']}'" if f.get("level") in ("P", "S") else ""
    return con.execute(
        f"""
        WITH c AS (
            SELECT PRENOM, COUNT(*) FILTER ({ici}) AS n_ici, COUNT(*) FILTER (NOT ({ici})) AS n_ailleurs
            FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} {niveau} GROUP BY 1
        ), t AS (SELECT sum(n_ici) AS ici, sum(n_ailleurs) AS ailleurs FROM c)
        SELECT PRENOM, n_ici, (n_ici / ici) / (greatest(n_ailleurs, 1) / ailleurs) AS fois
        FROM c, t WHERE n_ici >= greatest(20, ici / 1000) AND ailleurs > 0 AND fois >= 1.5
        ORDER BY fois DESC, PRENOM LIMIT {int(limit)}
        """,
        [*ici_params, *ici_params, *params],
    ).fetchall()


def get_tops_par_decennie(con, f: dict, limit: int = 3) -> dict:
    """{(décennie, sexe): [(prénom, citations)]} : les plus fréquents de chaque décennie."""
    where, params = _filtre(f)
    niveau = f"AND LEVEL = '{f['level']}'" if f.get("level") in ("P", "S") else ""
    rows = con.execute(
        f"""
        SELECT CAST(year("DATE") // 10 * 10 AS INTEGER) AS decennie, SEXE, PRENOM, COUNT(*) AS n
        FROM {settings.PRENOMS_TABLE_NAME} WHERE {where} {niveau} GROUP BY 1, 2, 3
        QUALIFY row_number() OVER (PARTITION BY decennie, SEXE ORDER BY n DESC, PRENOM) <= {int(limit)}
        ORDER BY decennie, SEXE, n DESC, PRENOM
        """,
        params,
    ).fetchall()
    tops = {}
    for decennie, sexe, prenom, n in rows:
        tops.setdefault((decennie, sexe), []).append((prenom, n))
    return tops
