"""Requêtes du site public sur la base de PROD (tables DECES et FRATRIES). Les doublons
(est_doublon) sont toujours écartés des listes et des comptages."""

from django.conf import settings

from core.duckdb_utils import get_columns

DECES = settings.PROD_DECES_TABLE_NAME
FRATRIES = settings.FRATRIES_TABLE_NAME

COLONNES_REQUISES = {"db_precision", "dd_precision", "db_code_actuel", "dd_code_actuel", "est_doublon"}

_PERSONNE = """
    "Id_HASH" AS id, nom, prenoms, sexe, age,
    CAST(date_naissance AS DATE) AS date_naissance, db_precision,
    CAST(date_deces AS DATE) AS date_deces, dd_precision,
    commune_naissance, db_code_actuel, db_dept_actuel, code_insee_naissance, pays_naissance,
    commune_deces, dd_code_actuel, dd_dept_actuel, code_insee_deces, dd_pays,
    "Distance" AS distance, iso_commune, fichier_origine, est_doublon
"""


def _dicts(cursor) -> list:
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def base_prete(con) -> bool:
    return COLONNES_REQUISES <= set(get_columns(con, DECES)) and bool(get_columns(con, FRATRIES))


def _echapper(texte: str) -> str:
    return texte.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _where(f: dict):
    clauses, params = ["NOT est_doublon"], []
    if f.get("nom"):
        if f["nom"].endswith("*"):
            clauses.append("nom LIKE ? ESCAPE '\\'")
            params.append(_echapper(f["nom"].rstrip("*")) + "%")
        else:
            clauses.append("nom = ?")
            params.append(f["nom"])
    # Chaque prénom saisi doit figurer, entier, parmi les prénoms de la personne.
    for prenom in f.get("prenoms") or []:
        clauses.append("list_contains(string_split(prenoms, ', '), ?)")
        params.append(prenom)
    if f.get("codes"):
        colonnes = {
            "naissance": ["db_code_actuel"],
            "deces": ["dd_code_actuel"],
        }.get(f.get("lieu"), ["db_code_actuel", "dd_code_actuel"])
        clauses.append("(" + " OR ".join(f"list_contains(?, {c})" for c in colonnes) + ")")
        params += [f["codes"]] * len(colonnes)
    for champ, colonne in (("ne", "date_naissance"), ("mort", "date_deces")):
        debut, fin = f.get(f"{champ}_de"), f.get(f"{champ}_a")
        if debut:
            clauses.append(f"{colonne} >= make_date(?, 1, 1)")
            params.append(debut)
        if fin:
            clauses.append(f"{colonne} < make_date(?, 1, 1)")
            params.append(fin + 1)
    if f.get("sexe"):
        clauses.append("sexe = ?")
        params.append(f["sexe"])
    return " AND ".join(clauses), params


def rechercher(con, filtres: dict, page: int, taille: int):
    """(total, page effective, personnes)."""
    where, params = _where(filtres)
    total = con.execute(f"SELECT COUNT(*) FROM {DECES} WHERE {where}", params).fetchone()[0]
    page = max(1, min(page, (total + taille - 1) // taille))
    rows = _dicts(
        con.execute(
            f"""
            SELECT {_PERSONNE} FROM {DECES} WHERE {where}
            ORDER BY nom, prenoms, date_naissance, date_deces, "Id_HASH", code_insee_deces
            LIMIT ? OFFSET ?
            """,
            [*params, taille, (page - 1) * taille],
        )
    )
    return total, page, rows


def fiches(con, id_hash: str) -> list:
    """Enregistrements portant cet identifiant (nom, prénoms et date de naissance identiques) :
    un seul en général ; plusieurs en cas de doublon ou d'homonymes parfaits."""
    return _dicts(
        con.execute(
            f'SELECT {_PERSONNE} FROM {DECES} WHERE "Id_HASH" = ? '
            "ORDER BY est_doublon, date_deces, code_insee_deces LIMIT 20",
            [id_hash],
        )
    )


def fratries_de(con, nom: str, id_hash: str) -> list:
    """Groupes (jumeaux d'abord) auxquels appartient la personne, avec leurs membres."""
    rows = _dicts(
        con.execute(
            f"""
            SELECT *, "Id_HASH" AS id FROM {FRATRIES}
            WHERE nom = ? AND id_fratrie IN (
                SELECT id_fratrie FROM {FRATRIES} WHERE nom = ? AND "Id_HASH" = ?
            )
            ORDER BY type DESC, id_fratrie, rang
            """,
            [nom, nom, id_hash],
        )
    )
    return _grouper(rows)


def _grouper(rows: list) -> list:
    groupes = {}
    for row in rows:
        groupe = groupes.setdefault(
            row["id_fratrie"],
            {"type": row["type"], "nb": row["nb_membres"], "confiance": row["confiance"], "membres": []},
        )
        groupe["membres"].append(row)
    return list(groupes.values())


def naissances_multiples(con, taille_min: int, nom: str, page: int, taille: int):
    where, params = "type = 'jumeaux' AND nb_membres >= ?", [taille_min]
    if nom:
        where += " AND nom = ?"
        params.append(nom)
    total = con.execute(f"SELECT COUNT(*) FROM {FRATRIES} WHERE rang = 1 AND {where}", params).fetchone()[0]
    page = max(1, min(page, (total + taille - 1) // taille))
    rows = _dicts(
        con.execute(
            f"""
            WITH choisis AS (
                SELECT id_fratrie, row_number() OVER (ORDER BY nb_membres DESC, date_naissance DESC, id_fratrie) AS o
                FROM {FRATRIES} WHERE rang = 1 AND {where}
                ORDER BY o LIMIT ? OFFSET ?
            )
            SELECT f.*, f."Id_HASH" AS id FROM {FRATRIES} f JOIN choisis USING (id_fratrie) ORDER BY o, rang
            """,
            [*params, taille, (page - 1) * taille],
        )
    )
    return total, page, _grouper(rows)


def tailles_naissances_multiples(con) -> list:
    return con.execute(
        f"SELECT nb_membres, COUNT(*) FROM {FRATRIES} WHERE type = 'jumeaux' AND rang = 1 GROUP BY 1 ORDER BY 1"
    ).fetchall()


def _top(con, colonnes: str, where: str, params: list, limite: int = 15) -> list:
    return con.execute(
        f"SELECT {colonnes}, COUNT(*) AS n FROM {DECES} WHERE NOT est_doublon AND {where} "
        f"GROUP BY ALL ORDER BY n DESC, 1 LIMIT {int(limite)}",
        params,
    ).fetchall()


def stats_nom(con, nom: str) -> dict:
    total, hommes, femmes, age = con.execute(
        f"""
        SELECT COUNT(*), COUNT(*) FILTER (sexe = 'M'), COUNT(*) FILTER (sexe = 'F'), avg(age)
        FROM {DECES} WHERE NOT est_doublon AND nom = ?
        """,
        [nom],
    ).fetchone()
    decennies = con.execute(
        f"""
        SELECT CAST(year(date_naissance) // 10 * 10 AS INTEGER) AS d, COUNT(*) FROM {DECES}
        WHERE NOT est_doublon AND nom = ? AND db_precision != 'inconnue' GROUP BY 1 ORDER BY 1
        """,
        [nom],
    ).fetchall()
    groupes = dict(
        con.execute(f"SELECT type, COUNT(*) FROM {FRATRIES} WHERE nom = ? AND rang = 1 GROUP BY 1", [nom]).fetchall()
    )
    return {
        "total": total,
        "hommes": hommes,
        "femmes": femmes,
        "age": age,
        "decennies": decennies,
        "jumeaux": groupes.get("jumeaux", 0),
        "fratries": groupes.get("fratrie", 0),
        "communes": _top(
            con, "db_code_actuel, db_commune_actuelle, db_dept_actuel", "nom = ? AND db_code_actuel IS NOT NULL", [nom]
        ),
        "prenoms": _top(con, "split_part(prenoms, ',', 1)", "nom = ? AND prenoms != ''", [nom]),
    }


def stats_commune(con, code: str) -> dict:
    annees = con.execute(
        f"""
        SELECT CAST(year(date_deces) AS INTEGER), COUNT(*) FROM {DECES}
        WHERE NOT est_doublon AND dd_code_actuel = ? AND date_deces >= DATE '1970-01-01' GROUP BY 1 ORDER BY 1
        """,
        [code],
    ).fetchall()
    deces, age, natifs, sur_place = con.execute(
        f"""
        SELECT COUNT(*) FILTER (dd_code_actuel = $1), avg(age) FILTER (dd_code_actuel = $1),
               COUNT(*) FILTER (db_code_actuel = $1),
               COUNT(*) FILTER (db_code_actuel = $1 AND dd_code_actuel = $1)
        FROM {DECES} WHERE NOT est_doublon AND (dd_code_actuel = $1 OR db_code_actuel = $1)
        """,
        [code],
    ).fetchone()
    return {
        "annees": annees,
        "deces": deces,
        "age": age,
        "natifs": natifs,
        "sur_place": sur_place,
        "part_sur_place": 100 * sur_place / natifs if natifs else None,
        "noms": _top(con, "nom", "db_code_actuel = ? AND nom != ''", [code]),
        "lieux_deces": _top(
            con,
            "dd_code_actuel, dd_commune_actuelle, dd_dept_actuel",
            "db_code_actuel = ? AND dd_code_actuel IS NOT NULL",
            [code],
        ),
    }
