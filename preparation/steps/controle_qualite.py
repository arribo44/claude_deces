from django import forms

from ..qualite import verifier_qualite
from ..registry import BaseStepHandler, register_step


@register_step
class ControleQualiteStepHandler(BaseStepHandler):
    slug = "controle_qualite"
    category = "administration"
    label = "Contrôler la qualité avant passage en PROD"
    description = (
        "Vérifie en pré-PROD les diagnostics critiques (dates invalides, colonnes dérivées "
        "périmées, pays non normalisés, noms bouche-trous...). Échoue, et arrête donc "
        "\"Exécuter tout\", si l'un d'eux dépasse la tolérance (QUALITE_TOLERANCE_LIGNES). "
        "Ne modifie aucune donnée. Les étapes qui écrivent en PROD refont ce contrôle."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        return verifier_qualite(con)
