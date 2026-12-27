from django import forms
from django.conf import settings

from ..registry import BaseStepHandler, register_step


@register_step
class SauvegarderDecisionsPrenomsStepHandler(BaseStepHandler):
    slug = "sauvegarder_decisions_prenoms"
    category = "nom_prenom"
    label = "Sauvegarder les décisions sur les prénoms (CSV)"
    description = (
        "Copie les décisions de la page \"Prénoms à valider\" (sexe, prénom, décision, "
        "correction) dans DATA/REFERENTIEL/prenoms_decisions.csv, à commiter ensuite : la base "
        "de l'application n'est pas dans git. À rejouer après une séance de validation. Les "
        "exceptions liées à une seule personne ne sont pas copiées. Ne modifie pas les données."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from prenoms.models import PrenomDecisionLigne
        from prenoms.sauvegarde import sauvegarder

        nouvelles, total = sauvegarder()
        message = f"{nouvelles} décision(s) ajoutée(s) ou mise(s) à jour, {total} dans {settings.PRENOMS_DECISIONS_PATH.name}."
        exceptions = PrenomDecisionLigne.objects.count()
        if exceptions:
            message += f" {exceptions} exception(s) liée(s) à une seule personne non copiée(s)."
        return message
