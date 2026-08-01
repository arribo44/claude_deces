from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def active_app(context, app_name, css_class="menu-open"):
    """Retourne css_class si l'app_name (namespace d'URL) correspond à la page courante."""
    request = context.get("request")
    if not request or not request.resolver_match:
        return ""
    return css_class if request.resolver_match.app_name == app_name else ""


@register.simple_tag(takes_context=True)
def nav_active(context, app_name):
    """Retourne 'active' si l'app_name (namespace d'URL) correspond à la page courante."""
    request = context.get("request")
    if not request or not request.resolver_match:
        return ""
    return "active" if request.resolver_match.app_name == app_name else ""


@register.filter
def dict_get(d, key):
    """Permet {{ mon_dict|dict_get:variable_cle }} : accès à un dict par une clé dynamique
    (les templates Django ne résolvent pas {{ dict.variable }} comme un lookup dynamique)."""
    if not d:
        return ""
    return d.get(key, "")
