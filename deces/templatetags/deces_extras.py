from django import template
from django.utils.formats import date_format

register = template.Library()


@register.filter
def date_selon(date, precision):
    """Date affichée au niveau de précision réellement connu : jamais un jour tiré au sort."""
    if date is None or precision == "inconnue":
        return "date inconnue"
    if precision == "mois":
        return date_format(date, "F Y")
    if precision == "annee":
        return str(date.year)
    if precision == "estimee":
        return f"vers {date.year}"
    return date_format(date, "d/m/Y")


@register.filter
def niveau_confiance(confiance):
    if confiance >= 90:
        return "très probable"
    return "probable" if confiance >= 70 else "possible"


@register.filter
def nom_multiple(nb):
    return {2: "Jumeaux", 3: "Triplés", 4: "Quadruplés", 5: "Quintuplés", 6: "Sextuplés"}.get(nb, f"{nb} enfants")


@register.simple_tag(takes_context=True)
def url_page(context, page):
    params = context["request"].GET.copy()
    params["page"] = page
    return "?" + params.urlencode()
