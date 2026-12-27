"""Copie des décisions "Prénoms à valider" dans un CSV suivi par git (db.sqlite3 ne l'est pas).

La base et le fichier sont toujours fusionnés, la décision la plus récente l'emporte : ni la
sauvegarde ni le rechargement ne peuvent faire perdre une décision. Seule une annulation dans
la page retire une ligne (voir `oublier`). Les exceptions liées à une personne précise
(PrenomDecisionLigne) ne sont pas copiées."""

import csv
import datetime
import os

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import DECISION_CHOICES, PrenomDecision

CHAMPS = ["sexe", "prenom", "decision", "correction", "suggestion", "confiance", "decided_at"]
_DECISIONS = {code for code, _label in DECISION_CHOICES}


def lire() -> dict:
    """{(sexe, prénom): champs} du fichier ; vide s'il n'existe pas encore."""
    path = settings.PRENOMS_DECISIONS_PATH
    if not path.exists():
        return {}
    resultat = {}
    with path.open(newline="", encoding="utf-8") as f:
        lecteur = csv.DictReader(f)
        if lecteur.fieldnames != CHAMPS:
            raise ValueError(f"{path.name} : colonnes attendues {', '.join(CHAMPS)}.")
        for ligne in lecteur:
            try:
                date = datetime.datetime.fromisoformat(ligne["decided_at"])
                valide = (
                    ligne["sexe"] in ("M", "F")
                    and ligne["prenom"]
                    and ligne["decision"] in _DECISIONS
                    and (ligne["correction"] or ligne["decision"] == "refuse")
                    and timezone.is_aware(date)
                )
                confiance = int(ligne["confiance"]) if ligne["confiance"] else None
            except (TypeError, ValueError):
                valide = False
            if not valide:
                raise ValueError(f"{path.name}, ligne {lecteur.line_num} : décision illisible.")
            resultat[(ligne["sexe"], ligne["prenom"])] = {
                "decision": ligne["decision"],
                "correction": ligne["correction"],
                "suggestion": ligne["suggestion"],
                "confiance": confiance,
                "decided_at": date,
            }
    return resultat


def _ecrire(decisions: dict) -> None:
    """Remplace le fichier d'un coup, trié pour que git ne montre que les vrais changements."""
    path = settings.PRENOMS_DECISIONS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    provisoire = path.with_name(path.name + ".tmp")
    with provisoire.open("w", newline="", encoding="utf-8") as f:
        sortie = csv.DictWriter(f, CHAMPS, lineterminator="\n")
        sortie.writeheader()
        for (sexe, prenom), d in sorted(decisions.items()):
            date = d["decided_at"].astimezone(datetime.timezone.utc).isoformat()
            sortie.writerow({"sexe": sexe, "prenom": prenom, **d, "decided_at": date})
    os.replace(provisoire, path)


def _en_base() -> dict:
    champs = CHAMPS[2:]
    return {
        (d.sexe, d.prenom): {champ: getattr(d, champ) for champ in champs} for d in PrenomDecision.objects.all()
    }


def _plus_recentes(source: dict, cible: dict) -> dict:
    """Décisions de `source` absentes de `cible`, ou plus récentes."""
    return {
        cle: d for cle, d in source.items() if cle not in cible or d["decided_at"] > cible[cle]["decided_at"]
    }


def sauvegarder() -> tuple[int, int]:
    """Base -> fichier. Retourne (décisions ajoutées ou mises à jour, total du fichier)."""
    fichier = lire()
    nouvelles = _plus_recentes(_en_base(), fichier)
    if nouvelles:
        fichier.update(nouvelles)
        _ecrire(fichier)
    return len(nouvelles), len(fichier)


def recharger() -> tuple[int, int]:
    """Fichier -> base. Retourne (décisions ajoutées ou mises à jour, total du fichier)."""
    fichier = lire()
    nouvelles = _plus_recentes(fichier, _en_base())
    with transaction.atomic():
        for (sexe, prenom), d in nouvelles.items():
            decision, _ = PrenomDecision.objects.update_or_create(
                sexe=sexe, prenom=prenom, defaults={**d, "decided_by": None}
            )
            # "decided_at" est rempli automatiquement à l'enregistrement : remettre la vraie date.
            PrenomDecision.objects.filter(pk=decision.pk).update(decided_at=d["decided_at"])
    return len(nouvelles), len(fichier)


def oublier(sexe: str, prenom: str) -> None:
    """Décision annulée : la retirer du fichier, sinon elle reviendrait au rechargement."""
    fichier = lire()
    if fichier.pop((sexe, prenom), None):
        _ecrire(fichier)
