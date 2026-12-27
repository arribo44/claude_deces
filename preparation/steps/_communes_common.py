"""Référentiel des communes de pré-PROD (table "ref_communes") : pour chaque code INSEE connu
depuis 1943, la commune actuelle correspondante et ses coordonnées. Construit à partir du COG
2025 (communes actuelles, mouvements de communes, outre-mer) et de GeoNames."""

import csv
import json
import re

from django.conf import settings

REF_TABLE = "ref_communes"

# Mouvements qui créent ou rétablissent une commune : la commune d'origine continue d'exister,
# ils n'indiquent donc pas ce qu'elle est devenue.
MOD_SANS_SUCCESSEUR = {"20", "21"}

# Codes rencontrés dans le fichier des décès mais absents du COG.
CODES_HORS_COG = {
    **{f"752{n:02d}": f"751{n:02d}" for n in range(1, 21)},  # "PARIS 14" codé 75214
    "13155": "13055",  # Marseille
    "97123": "97701",  # Saint-Barthélemy, détachée de la Guadeloupe en 2007
    "97127": "97801",  # Saint-Martin, idem
}

# "Paris 14 Observatoire", "Lyon 02", "Marseille 08" ; écarte "Paris 05 Ancien - Quartier...".
_ARRONDISSEMENT_RE = re.compile(r"^(Paris|Lyon|Marseille) (\d\d)(?: (?!Ancien).+)?$")
_ARRONDISSEMENT_BASE = {"Paris": 75100, "Lyon": 69380, "Marseille": 13200}


def rows_source(columns: dict, rows: list) -> tuple[str, str]:
    """(sous-requête SQL, paramètre) exposant `rows` comme une table. Passe par du JSON : un
    paramètre liste de dizaines de milliers d'éléments prend plusieurs secondes à DuckDB."""
    structure = json.dumps([columns])
    data = json.dumps([dict(zip(columns, row)) for row in rows])
    return f"(SELECT unnest(from_json(?, '{structure}'), recursive := true))", data


def _read(path):
    if not path.exists():
        raise FileNotFoundError(f"Référentiel introuvable : {path}")
    with path.open(newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def _successeurs() -> dict:
    """{ancien code: code suivant}, d'après le mouvement le plus récent de chaque code."""
    best = {}
    for row in _read(settings.COG_MOUVEMENTS_PATH):
        old, new = row["COM_AV"], row["COM_AP"]
        if not old or old == new or row["MOD"] in MOD_SANS_SUCCESSEUR:
            continue
        if row["TYPECOM_AP"] not in ("COM", "ARM"):
            continue
        key = (row["DATE_EFF"], row["TYPECOM_AV"] == "COM", new)
        if old not in best or key > best[old]:
            best[old] = key
    return {old: key[2] for old, key in best.items()}


def load_communes() -> dict:
    """{code: (code_actuel, libellé actuel, département actuel)}."""
    actuelles, parents = {}, {}
    for row in _read(settings.COMMUNES_GEONAMES_TABLE_PATH):
        actuelles[row["COM"]] = (row["LIBELLE"], row["DEP"])
        if row["COMPARENT"]:
            parents[row["COM"]] = row["COMPARENT"]
    for row in _read(settings.COG_COMMUNES_COMER_PATH):
        actuelles.setdefault(row["COM_COMER"], (row["LIBELLE"], row["COMER"]))

    successeurs = _successeurs()
    # Mayotte : codes 985xx jusqu'en 2007 (hors COG des communes), 976xx depuis.
    for code in list(actuelles):
        if code.startswith("976"):
            successeurs.setdefault("985" + code[3:], code)
    successeurs.update({k: v for k, v in CODES_HORS_COG.items() if k not in actuelles})

    result = {}
    for code in set(actuelles) | set(successeurs):
        current, seen = code, set()
        while current not in actuelles and current in successeurs and current not in seen:
            seen.add(current)
            current = successeurs[current]
        if current not in actuelles:
            continue
        # Arrondissement municipal -> Paris, Lyon ou Marseille.
        current = parents.get(current, current)
        label, dept = actuelles[current]
        result[code] = (current, label, dept)
    return result


def load_coordinates(communes: dict) -> dict:
    """{code: (latitude, longitude, source)}. Par ordre de préférence : point du code
    lui-même, puis d'une ancienne commune qui le compose, puis de sa commune actuelle."""
    points, arrondissements = {}, {}
    for row in _read(settings.GEONAMES_FRANCE_PATH):
        position = (float(row["latitude"]), float(row["longitude"]))
        match = _ARRONDISSEMENT_RE.match(row["name"])
        if match and row["feature class"] == "P":
            arrondissements[str(_ARRONDISSEMENT_BASE[match[1]] + int(match[2]))] = position
        code = row["admin4 code"].strip()
        population = int(row["population"] or 0)
        if code and (code not in points or population > points[code][0]):
            points[code] = (population, position)

    exact = {code: position for code, (_population, position) in points.items()}
    # Le fichier déjà fusionné reste la référence pour les communes actuelles.
    for row in _read(settings.COMMUNES_GEONAMES_TABLE_PATH):
        if row["latitude"] and row["longitude"]:
            exact[row["COM"]] = (float(row["latitude"]), float(row["longitude"]))
    exact.update(arrondissements)
    for row in _read(settings.COORDONNEES_DOM_PATH):
        exact.setdefault(row["code"], (float(row["latitude"]), float(row["longitude"])))
    for alias, code in CODES_HORS_COG.items():
        if code in exact:
            exact.setdefault(alias, exact[code])

    # Communes nouvelles absentes de GeoNames : ancienne commune la plus peuplée.
    composantes = {}
    for code, (current, _label, _dept) in communes.items():
        if code != current and code in points and current not in exact:
            composantes[current] = max(composantes.get(current, (-1, None)), points[code])

    result = {}
    for code, (current, _label, _dept) in communes.items():
        if code in exact:
            result[code] = (*exact[code], "commune")
        elif code in composantes:
            result[code] = (*composantes[code][1], "ancienne commune")
        elif current in exact:
            result[code] = (*exact[current], "commune actuelle")
        elif current in composantes:
            result[code] = (*composantes[current][1], "ancienne commune")
    return result
