from django import forms
from django.conf import settings

from ..registry import BaseStepHandler, register_step


@register_step
class RechargerDecisionsPrenomsStepHandler(BaseStepHandler):
    slug = "recharger_decisions_prenoms"
    category = "nom_prenom"
    label = "Recharger les décisions sur les prénoms (CSV)"
    description = (
        "Relit les décisions de la page \"Prénoms à valider\" sauvegardées dans "
        "DATA/REFERENTIEL/prenoms_decisions.csv (fichier suivi par git) et ajoute celles qui "
        "manquent, par exemple sur une nouvelle installation. Une décision plus récente dans "
        "l'application n'est jamais remplacée. À jouer avant \"Appliquer les corrections de "
        "prénoms\". Ne modifie pas les données."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from prenoms.sauvegarde import recharger

        nouvelles, total = recharger()
        if not total:
            return f"Aucune décision dans {settings.PRENOMS_DECISIONS_PATH.name}."
        return f"{nouvelles} décision(s) ajoutée(s) ou mise(s) à jour, sur {total} dans le fichier."
