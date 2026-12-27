"""Registre des types d'étapes de préparation.

Chaque type d'étape est une classe dérivant de BaseStepHandler, enregistrée via
le décorateur @register_step. Les instances configurées par l'utilisateur sont
stockées dans le modèle PreparationStep (step_type = slug du handler, config =
dict libre propre au handler).

Pour ajouter un nouveau type d'étape : créer un fichier dans preparation/steps/,
sous-classer BaseStepHandler, décorer avec @register_step, puis l'importer
depuis preparation/steps/__init__.py. Aucune autre modification n'est requise.
"""

from django import forms

from core.duckdb_utils import get_columns


CATEGORIES = [
    ("administration", "Administration", "fas fa-database"),
    ("jour", "Jour", "fas fa-calendar-day"),
    ("nom_prenom", "Nom / Prénom", "fas fa-user"),
    ("commune_naissance", "Commune naissance", "fas fa-map-marker-alt"),
    ("commune_deces", "Commune décès", "fas fa-map-marked-alt"),
]
CATEGORY_LABELS = {slug: label for slug, label, _icon in CATEGORIES}


class BaseStepHandler:
    slug: str = ""
    label: str = ""
    description: str = ""
    # Slug de catégorie (voir CATEGORIES ci-dessus) utilisé pour filtrer la liste des étapes
    # dans le back office. Laisser vide si l'étape ne correspond à aucune catégorie affichée
    # (ex. id_hash, qui ne porte pas sur un champ métier précis).
    category: str = ""

    def get_columns(self, con) -> list[str]:
        return get_columns(con)

    def build_form(self, con, data=None, initial=None) -> forms.Form:
        raise NotImplementedError

    def clean_config(self, con, form: forms.Form) -> dict:
        raise NotImplementedError

    def apply(self, con, config: dict, run_id: str = "") -> str:
        """Exécute l'étape. Retourne un résumé texte, ou lève une exception.

        Toute étape qui modifie des enregistrements doit, dans la même requête UPDATE,
        mettre "Updated" à TRUE pour les lignes concernées (voir core.duckdb_utils.
        ensure_updated_column et preparation/steps/random_death_date.py). Exception : l'étape
        de calcul du hash (preparation/steps/id_hash.py) remet au contraire "Updated" à FALSE
        pour tous les enregistrements — elle sert de point de référence, les étapes suivantes
        marquant ensuite à TRUE les lignes qu'elles modifient réellement depuis ce point.

        `run_id` identifie l'exécution en cours (généré par preparation.runner.run_step) :
        toute étape qui modifie des enregistrements doit envelopper son UPDATE dans
        core.duckdb_utils.audit_step(con, table, condition, params, self.label, run_id,
        [colonnes modifiées]) pour journaliser un avant/après par enregistrement, consultable
        dans le back office via Logs (bouton "Détail"). Exception : les colonnes entièrement
        recalculables à partir des autres (age, iso_*, Distance, commune_deces...) ne sont pas
        auditées, sinon chaque rejeu complet ajoute des dizaines de millions de lignes."""
        raise NotImplementedError


STEP_REGISTRY: dict[str, BaseStepHandler] = {}


def register_step(handler_cls):
    instance = handler_cls()
    if not instance.slug:
        raise ValueError(f"{handler_cls.__name__} doit définir un attribut 'slug'.")
    STEP_REGISTRY[instance.slug] = instance
    return handler_cls


def get_handler(step_type: str) -> BaseStepHandler:
    return STEP_REGISTRY[step_type]


def registry_choices():
    return [(slug, handler.label) for slug, handler in STEP_REGISTRY.items()]
