"""Pages publiques sur les prénoms, à partir de la seule table PRENOMS de la PROD."""

from functools import wraps

from django.conf import settings
from django.shortcuts import render

from core import duckdb_utils

from deces import communes

from . import prenoms_queries as queries
from .prenoms_forms import DEBUT, EvolutionForm, PalmaresForm, departements

# Ordre fixe d'une palette lisible par les daltoniens : la couleur suit la position du prénom.
COULEURS = ["#257de0", "#f47230", "#00b894", "#f2a600"]
# En dessous, la part d'une année n'a pas de sens : la courbe s'interrompt.
PERSONNES_MIN = 200
# Une commune compte trop peu de personnes par année : la courbe y est tracée par décennie.
PERSONNES_MIN_COMMUNE = 50


def avec_prenoms(view):
    @wraps(view)
    def wrapper(request):
        with duckdb_utils.read_connection(settings.DUCKDB_FINALE_PATH) as con:
            derniere = queries.get_last_year(con) if con is not None and queries.table_exists(con) else None
            if derniere is None:
                return render(request, "stats/prenoms_absents.html", status=503)
            return view(request, con, derniere)

    return wrapper


def _par_decennie(par_annee: dict) -> dict:
    """Même forme que get_evolution, années regroupées sous la première de leur décennie."""
    resultat = {}
    for annee, (personnes, citations) in par_annee.items():
        total, sommes = resultat.get(annee // 10 * 10, (0, [0] * len(citations)))
        resultat[annee // 10 * 10] = (total + personnes, [a + b for a, b in zip(sommes, citations)])
    return resultat


def _part(n: int, personnes: int):
    return round(1000 * n / personnes, 2) if personnes else None


@avec_prenoms
def evolution(request, con, derniere_annee):
    avec_lieux = queries.has_communes(con)
    form = EvolutionForm(request.GET if "prenoms" in request.GET else None, derniere_annee=derniere_annee, avec_lieux=avec_lieux)
    context = {"form": form, "avec_lieux": avec_lieux}
    if form.is_bound and form.is_valid():
        f = form.cleaned_data
        par_annee = queries.get_evolution(con, f["prenoms"], f)
        annees, minimum = list(range(f["de"], f["a"] + 1)), PERSONNES_MIN
        if f["code"]:
            par_annee, minimum = _par_decennie(par_annee), PERSONNES_MIN_COMMUNE
            annees = sorted({a // 10 * 10 for a in annees})
        en_part = f["mesure"] != "nombre"
        series, absents = [], []
        for i, prenom in enumerate(f["prenoms"]):
            nombres = [par_annee[a][1][i] if a in par_annee else 0 for a in annees]
            if not any(nombres):
                absents.append((prenom, queries.get_prenoms_proches(con, prenom)))
                continue
            personnes = [par_annee[a][0] if a in par_annee else 0 for a in annees]
            parts = [_part(n, p) if p >= minimum else None for n, p in zip(nombres, personnes)]
            sommet = max((p, a) for p, a in zip(parts, annees) if p is not None) if any(parts) else None
            series.append(
                {
                    "prenom": prenom,
                    "couleur": COULEURS[len(series)],
                    "data": parts if en_part else nombres,
                    "nombres": nombres,
                    "total": sum(nombres),
                    "sommet": sommet,
                    "profil": queries.get_profil(con, prenom, f),
                }
            )
        context["absents"] = absents
        if series:
            decennies = []
            for d in sorted({a // 10 * 10 for a in annees}):
                rang = [i for i, a in enumerate(annees) if a // 10 * 10 == d]
                personnes = sum(par_annee[annees[i]][0] for i in rang if annees[i] in par_annee)
                valeurs = [sum(s["nombres"][i] for i in rang) for s in series]
                decennies.append((d, personnes, [(n, _part(n, personnes)) for n in valeurs]))
            context.update(
                series=series,
                f=f,
                en_part=en_part,
                lieu=f["lieu"] or "tous départements",
                minimum=minimum,
                decennies=decennies,
                chart={
                    "labels": annees,
                    "unite": "pour 1 000 personnes" if en_part else "personnes",
                    "series": [{k: s[k] for k in ("prenom", "couleur", "data")} for s in series],
                },
            )
            if len(series) == 1 and avec_lieux:
                noms = departements()
                prenom = series[0]["prenom"]
                context["departements"] = [
                    (code, noms.get(code, code), n, part)
                    for code, n, part in queries.get_lieux(con, prenom, f, "dept")
                ]
                if not f["code"] and f["dept"] != queries.ETRANGER:
                    context["communes"] = [
                        (code, communes.libelle(code) or code, n, part)
                        for code, n, part in queries.get_lieux(con, prenom, f, "commune")
                    ]
                if f["evt"] == "DB":
                    context["pays"] = queries.get_lieux(con, prenom, f, "pays", limit=10)
    return render(request, "stats/prenoms_evolution.html", context)


@avec_prenoms
def palmares(request, con, derniere_annee):
    avec_lieux = queries.has_communes(con)
    form = PalmaresForm(request.GET, derniere_annee=derniere_annee, avec_lieux=avec_lieux)
    context = {"form": form, "avec_lieux": avec_lieux}
    if form.is_valid():
        f = form.cleaned_data
        listes = []
        for titre, sexe in (("Femmes", "F"), ("Hommes", "M")):
            filtre = {**f, "sexe": sexe}
            lignes = queries.get_palmares(con, filtre)
            maximum = lignes[0][1] if lignes else 1
            listes.append(
                {
                    "titre": titre,
                    "sexe": sexe,
                    "lignes": [(p, n, round(100 * n / maximum)) for p, n in lignes],
                    "typiques": queries.get_typiques(con, filtre) if f["lieu"] else [],
                }
            )
        context.update(
            f=f,
            listes=listes,
            lieu=f["lieu"] or "tous départements",
            decennies=[(d, min(d + 9, derniere_annee)) for d in range(DEBUT[f["evt"]], derniere_annee + 1, 10)],
        )
    return render(request, "stats/prenoms_palmares.html", context)


@avec_prenoms
def commune(request, con, derniere_annee):
    """Les prénoms d'une commune au fil des décennies."""
    avec_lieux = queries.has_communes(con)
    # Rien n'est demandé au premier affichage : formulaire vide.
    data = request.GET if request.GET.get("commune", "").strip() else None
    form = PalmaresForm(data, derniere_annee=derniere_annee, avec_lieux=avec_lieux)
    form.fields.pop("dept", None)
    if avec_lieux:
        form.fields["commune"].label = "Commune"
        form.order_fields(["commune"])
    context = {"form": form, "avec_lieux": avec_lieux}
    if avec_lieux and form.is_bound and form.is_valid():
        f = form.cleaned_data
        tops = queries.get_tops_par_decennie(con, f)
        personnes = {
            d: total for d, (total, _) in _par_decennie(queries.get_evolution(con, [""], f)).items()
        }
        context.update(
            f=f,
            lignes=[
                (d, max(d, f["de"]), min(d + 9, f["a"]), n, tops.get((d, "F"), []), tops.get((d, "M"), []))
                for d, n in sorted(personnes.items())
            ],
            typiques=[
                (titre, sexe, queries.get_typiques(con, {**f, "sexe": sexe}))
                for titre, sexe in (("Femmes", "F"), ("Hommes", "M"))
            ],
        )
    return render(request, "stats/prenoms_commune.html", context)
