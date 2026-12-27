"""Ajoute à la liste les étapes : précision des dates, commune actuelle, coordonnées, doublons.
Aucune étape n'est exécutée ici."""

from django.db import migrations

NOUVELLES = [
    ("flag_dates_estimees", 15, "Marquer la précision des dates (exactes ou estimées)"),
    ("rattacher_commune_actuelle", 391, "Rattacher les lieux à la commune et au département actuels"),
    ("completer_coordonnees", 392, "Compléter les coordonnées des communes et arrondissements"),
    ("flag_doublons", 412, "Marquer les doublons (même personne publiée plusieurs fois)"),
]


def appliquer(apps, schema_editor):
    Step = apps.get_model("preparation", "PreparationStep")
    if not Step.objects.filter(step_type="copy_deces_to_prod").exists():
        return
    for step_type, order, name in NOUVELLES:
        if not Step.objects.filter(step_type=step_type).exists():
            Step.objects.create(step_type=step_type, order=order, name=name, config={})
    # Les distances doivent être recalculées avec les coordonnées complétées.
    Step.objects.filter(step_type="fill_distance").update(last_status="never_run")


class Migration(migrations.Migration):
    dependencies = [("preparation", "0003_chaine_rejouable")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
