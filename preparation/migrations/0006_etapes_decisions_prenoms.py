"""Ajoute les étapes qui rechargent et sauvegardent (CSV suivi par git) les décisions de la page
"Prénoms à valider". Aucune étape n'est exécutée ici."""

from django.db import migrations

NOUVELLES = [
    ("recharger_decisions_prenoms", 354, "Recharger les décisions sur les prénoms (CSV)"),
    ("sauvegarder_decisions_prenoms", 358, "Sauvegarder les décisions sur les prénoms (CSV)"),
]


def appliquer(apps, schema_editor):
    Step = apps.get_model("preparation", "PreparationStep")
    if not Step.objects.filter(step_type="apply_prenoms_corrections").exists():
        return
    for step_type, order, name in NOUVELLES:
        if not Step.objects.filter(step_type=step_type).exists():
            Step.objects.create(step_type=step_type, order=order, name=name, config={})


class Migration(migrations.Migration):
    dependencies = [("preparation", "0005_etape_fratries")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
