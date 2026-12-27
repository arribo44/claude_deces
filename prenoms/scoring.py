"""Indice de confiance (0-100) qu'un prénom rare soit une faute de frappe de sa suggestion.

rapidfuzz ne fournit qu'une ressemblance entre deux chaînes, pas une probabilité de faute :
"AHDON" (faute) et "ABDOUN" (vrai prénom) sont tous deux à une lettre d'"ABDON". L'indice
combine donc plusieurs indices, chacun plafonné :

- fréquence (0-40) : rapport entre les occurrences de la suggestion et du suspect
  (GUILLAUME très courant contre GUILLAMUE vu une fois → quasi certain) ;
- longueur (0-20) : plus le prénom est long, moins une ressemblance est fortuite ;
- type de faute (6-20) : lettre doublée ou inversion de deux lettres = faute de frappe
  typique ; lettre remplacée = plus souvent une variante réelle (ALEJANDRINE) ;
- ressemblance rapidfuzz (0-20) ;
- pénalité si le suspect est aussi porté par l'autre sexe (indice d'un vrai prénom).

Seuils (settings) : au-dessus de PRENOMS_CONFIANCE_AUTO la correction est appliquée
d'office ; entre PRENOMS_CONFIANCE_MIN et ce seuil, elle est soumise à validation ; en
dessous, rien n'est proposé.
"""

import math

from rapidfuzz import fuzz
from rapidfuzz.distance import OSA, Levenshtein

TYPE_LABELS = {
    "inversion": "Deux lettres inversées",
    "lettre_doublee": "Lettre doublée",
    "lettre_en_trop": "Lettre en trop",
    "lettre_manquante": "Lettre manquante",
    "lettre_remplacee": "Lettre remplacée",
}
TYPE_POINTS = {
    "inversion": 20,
    "lettre_doublee": 20,
    "lettre_en_trop": 12,
    "lettre_manquante": 12,
    "lettre_remplacee": 6,
}


def error_type(suspect: str, suggestion: str) -> str:
    """Nature de l'unique faute qui sépare le suspect de la suggestion."""
    if Levenshtein.distance(suspect, suggestion) == 2 and OSA.distance(suspect, suggestion) == 1:
        return "inversion"
    op = Levenshtein.editops(suspect, suggestion)[0]
    if op.tag == "delete":
        i = op.src_pos
        doubled = (i > 0 and suspect[i - 1] == suspect[i]) or (
            i + 1 < len(suspect) and suspect[i + 1] == suspect[i]
        )
        return "lettre_doublee" if doubled else "lettre_en_trop"
    return "lettre_manquante" if op.tag == "insert" else "lettre_remplacee"


def confidence(suspect: str, suggestion: str, n_suspect: int, n_suggestion: int, n_other_sex: int):
    """Retourne (indice 0-100, type de faute)."""
    kind = error_type(suspect, suggestion)
    freq = min(40.0, max(0.0, (math.log10(n_suggestion / n_suspect) - 2.5) / 3 * 40))
    length = min(20.0, max(0.0, (len(suspect) - 4) * 4.0))
    ratio = min(20.0, max(0.0, (fuzz.ratio(suspect, suggestion) - 75) / 20 * 20))
    score = freq + length + TYPE_POINTS[kind] + ratio
    if n_other_sex >= 3:
        score -= 40
    elif n_other_sex:
        score -= 15
    return round(max(0.0, min(100.0, score))), kind
