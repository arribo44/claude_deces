from functools import wraps

from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import render

from core import duckdb_utils

from . import communes, queries
from .forms import RechercheForm

PAR_PAGE = 50
GROUPES_PAR_PAGE = 25


def avec_base(view):
    """Passe à la vue une connexion en lecture à la PROD, ou affiche une page d'attente si elle
    n'a pas encore été régénérée avec les colonnes et tables nécessaires."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        with duckdb_utils.read_connection(settings.DUCKDB_FINALE_PATH) as con:
            if con is None or not queries.base_prete(con):
                return render(request, "deces/base_absente.html", status=503)
            return view(request, con, *args, **kwargs)

    return wrapper


def _page(request) -> int:
    try:
        return max(1, int(request.GET.get("page", 1)))
    except ValueError:
        return 1


def _pagination(page: int, total: int, taille: int) -> dict:
    return {"page": page, "pages": max(1, (total + taille - 1) // taille), "total": total}


@avec_base
def recherche(request, con):
    soumis = any(v for k, v in request.GET.items() if k != "page")
    form = RechercheForm(request.GET if soumis else None)
    context = {"form": form, "soumis": soumis}
    if soumis and form.is_valid():
        total, page, personnes = queries.rechercher(con, form.cleaned_data, _page(request), PAR_PAGE)
        context.update(personnes=personnes, pagination=_pagination(page, total, PAR_PAGE), resultats=True)
        context["nom_exact"] = form.cleaned_data["nom"] if not form.cleaned_data["nom"].endswith("*") else ""
        context["communes_trouvees"] = [(c, communes.libelle(c)) for c in form.cleaned_data["codes"]]
    return render(request, "deces/recherche.html", context)


@avec_base
def personne(request, con, id_hash):
    fiches = queries.fiches(con, id_hash)
    if not fiches:
        raise Http404("Personne introuvable.")
    context = {
        "personne": fiches[0],
        "fiches": [f for f in fiches if not f["est_doublon"]],
        "doublons": [f for f in fiches if f["est_doublon"]],
        "groupes": queries.fratries_de(con, fiches[0]["nom"], id_hash),
        "id_hash": id_hash,
    }
    return render(request, "deces/personne.html", context)


@avec_base
def nom(request, con):
    valeur = communes.normaliser(request.GET.get("nom", ""))
    stats = queries.stats_nom(con, valeur) if valeur else None
    if not stats or not stats["total"]:
        raise Http404("Nom introuvable.")
    context = {
        "nom": valeur,
        "stats": stats,
        "chart": {"labels": [d for d, _ in stats["decennies"]], "data": [n for _, n in stats["decennies"]]},
    }
    return render(request, "deces/nom.html", context)


@avec_base
def commune(request, con, code):
    libelle = communes.libelle(code)
    if libelle is None:
        raise Http404("Commune inconnue.")
    stats = queries.stats_commune(con, code)
    context = {
        "code": code,
        "libelle": libelle,
        "stats": stats,
        "chart": {"labels": [a for a, _ in stats["annees"]], "data": [n for _, n in stats["annees"]]},
    }
    return render(request, "deces/commune.html", context)


@avec_base
def jumeaux(request, con):
    try:
        taille_min = min(10, max(2, int(request.GET.get("min", 2))))
    except ValueError:
        taille_min = 2
    valeur = communes.normaliser(request.GET.get("nom", ""))
    total, page, groupes = queries.naissances_multiples(con, taille_min, valeur, _page(request), GROUPES_PAR_PAGE)
    context = {
        "groupes": groupes,
        "pagination": _pagination(page, total, GROUPES_PAR_PAGE),
        "tailles": queries.tailles_naissances_multiples(con),
        "taille_min": taille_min,
        "nom": valeur,
    }
    return render(request, "deces/jumeaux.html", context)


def communes_json(request):
    return JsonResponse({"communes": communes.suggestions(request.GET.get("q", ""))})
