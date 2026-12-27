"""Extrait de l'export mondial GeoNames (allCountries.zip) les coordonnées des communes des DOM,
absentes de france_geonames.csv (GeoNames classe chaque DOM comme un pays à part).

Produit coordonnees_communes_dom.csv : une ligne par code INSEE (colonne "admin4 code"), au
point du lieu habité le plus peuplé de la commune.

Usage : python extraire_coordonnees_dom.py (à relancer seulement si allCountries.zip change)
"""

import csv
import io
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PAYS_DOM = {"GP", "MQ", "GF", "RE", "YT"}


def main():
    best = {}
    with zipfile.ZipFile(BASE_DIR / "allCountries.zip") as archive:
        with archive.open("allCountries.txt") as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8"):
                f = line.rstrip("\n").split("\t")
                if f[8] not in PAYS_DOM or f[6] != "P" or not f[13]:
                    continue
                population = int(f[14] or 0)
                if f[13] not in best or population > best[f[13]][0]:
                    best[f[13]] = (population, f[4], f[5], f[1])

    with (BASE_DIR / "coordonnees_communes_dom.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["code", "latitude", "longitude", "lieu", "population"])
        for code, (population, lat, lon, name) in sorted(best.items()):
            writer.writerow([code, lat, lon, name, population])
    print(f"{len(best)} communes")


if __name__ == "__main__":
    main()
