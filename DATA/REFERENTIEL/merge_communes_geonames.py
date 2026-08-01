"""Fusionne v_commune_2025.csv (COG INSEE) et france_geonames.csv (export GeoNames) en
france_communes_2025_geonames.csv : le fichier COG augmenté des colonnes "latitude" et
"longitude", en faisant correspondre COM (colonne 2 de v_commune_2025.csv) avec
admin4 code (colonne 14 de france_geonames.csv, qui porte le code INSEE côté GeoNames).

Seules les lignes TYPECOM "COM" (commune active) et "ARM" (arrondissement municipal
Paris/Lyon/Marseille) sont conservées : les lignes "COMD"/"COMA" (communes déléguées ou
associées, absorbées par une fusion) peuvent partager le même code INSEE qu'une commune
actuelle tout en portant un nom différent (ex. code 01015 : "COMD" Arbignieu vs "COM" Arboys
en Bugey) — les inclure rendrait COM non unique et fausserait toute jointure sur ce code.

Un même code INSEE correspond souvent à plusieurs entrées GeoNames (le bourg principal,
mais aussi des hameaux/lieux-dits rattachés à la même commune) : en cas d'ambiguïté, on
retient l'entrée de plus forte population, meilleure approximation du bourg principal.

Usage : python merge_communes_geonames.py
(exécuter depuis n'importe quel répertoire ; les chemins sont relatifs à ce script)
"""

import csv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
COMMUNES_PATH = BASE_DIR / "v_commune_2025.csv"
GEONAMES_PATH = BASE_DIR / "france_geonames.csv"
OUTPUT_PATH = BASE_DIR / "france_communes_2025_geonames.csv"

ACTIVE_TYPECOM = {"COM", "ARM"}


def load_geonames_by_insee(path: Path) -> dict:
    """Retourne {code_insee: (latitude, longitude, nb_candidats)} en retenant, pour chaque
    code INSEE ("admin4 code"), l'entrée GeoNames de plus forte population."""
    best_by_insee = {}
    candidate_counts = {}

    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            insee = row["admin4 code"].strip()
            if not insee:
                continue

            candidate_counts[insee] = candidate_counts.get(insee, 0) + 1

            try:
                population = int(row["population"]) if row["population"] else 0
            except ValueError:
                population = 0

            current_best = best_by_insee.get(insee)
            if current_best is None or population > current_best[2]:
                best_by_insee[insee] = (row["latitude"], row["longitude"], population)

    return {
        insee: (lat, lon, candidate_counts[insee])
        for insee, (lat, lon, _population) in best_by_insee.items()
    }


def merge():
    geonames_by_insee = load_geonames_by_insee(GEONAMES_PATH)

    total = 0
    skipped_inactive = 0
    matched = 0
    ambiguous = 0

    with COMMUNES_PATH.open(newline="", encoding="utf-8") as f_in, \
         OUTPUT_PATH.open("w", newline="", encoding="utf-8") as f_out:
        reader = csv.DictReader(f_in)
        fieldnames = reader.fieldnames + ["latitude", "longitude"]
        writer = csv.DictWriter(f_out, fieldnames=fieldnames, quoting=csv.QUOTE_ALL)
        writer.writeheader()

        for row in reader:
            if row["TYPECOM"] not in ACTIVE_TYPECOM:
                skipped_inactive += 1
                continue

            total += 1
            insee = row["COM"].strip()
            entry = geonames_by_insee.get(insee)

            if entry is not None:
                latitude, longitude, nb_candidates = entry
                matched += 1
                if nb_candidates > 1:
                    ambiguous += 1
            else:
                latitude, longitude = "", ""

            row["latitude"] = latitude
            row["longitude"] = longitude
            writer.writerow(row)

    print(f"Lignes ignorées (COMD/COMA, non actives) : {skipped_inactive}")
    print(f"Communes traitées   : {total}")
    print(f"Correspondance trouvée : {matched} ({matched / total:.1%})")
    print(f"  dont ambiguës (plusieurs candidats GeoNames, résolues par population) : {ambiguous}")
    print(f"Sans correspondance : {total - matched}")
    print(f"Fichier écrit : {OUTPUT_PATH}")


if __name__ == "__main__":
    merge()
