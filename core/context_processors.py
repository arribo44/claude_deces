from django.conf import settings


def mode_echantillon(request):
    return {"mode_echantillon": settings.MODE_ECHANTILLON}
