"""Recherche de communes par nom, d'après le référentiel INSEE (communes actuelles)."""

import re
import unicodedata
from functools import lru_cache

from preparation.steps._communes_common import load_communes


def normaliser(texte: str) -> str:
    """Majuscules sans accent, espaces simples : la forme des noms et prénoms dans la base."""
    texte = unicodedata.normalize("NFD", texte or "")
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texte.replace("’", "'")).strip().upper()


def _cle(texte: str) -> str:
    """Comparaison tolérante : "st denis" = "SAINT-DENIS"."""
    texte = re.sub(r"[-' ]+", " ", normaliser(texte)).strip()
    return re.sub(r"\bST(E?)\b", r"SAINT\1", texte)


@lru_cache(maxsize=1)
def _actuelles() -> dict:
    """{code: (libellé, département, clé de recherche)}."""
    return {
        code: (libelle, dept, _cle(libelle))
        for code, (code_actuel, libelle, dept) in load_communes().items()
        if code == code_actuel
    }


def libelle(code: str):
    commune = _actuelles().get(code)
    return f"{commune[0]} ({commune[1]})" if commune else None


def suggestions(texte: str, limite: int = 12) -> list:
    cle = _cle(texte)
    if len(cle) < 2:
        return []
    trouvees = [(c[2] != cle, c[2], c[1], code) for code, c in _actuelles().items() if c[2].startswith(cle)]
    return [libelle(code) for *_, code in sorted(trouvees)[:limite]]


def codes_pour(texte: str) -> list:
    """Codes des communes portant exactement ce nom ; "Saint-Denis (93)" précise le
    département."""
    match = re.fullmatch(r"(.+?)\s*\((\w{2,3})\)", texte.strip())
    nom, dept = (match[1], match[2].upper()) if match else (texte, None)
    cle = _cle(nom)
    return sorted(c for c, (_l, d, k) in _actuelles().items() if k == cle and dept in (None, d))
