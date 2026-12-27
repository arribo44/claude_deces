"""Ajoute l'étape qui construit la table FRATRIES en PROD, et remet iso_commune à recalculer
(comparaison sur la commune actuelle). Aucune étape n'est exécutée ici."""

from django.db import migrations


def appliquer(apps, schema_editor):
    Step = apps.get_model("preparation", "PreparationStep")
    if not Step.objects.filter(step_type="copy_deces_to_prod").exists():
        return
    if not Step.objects.filter(step_type="fill_fratries").exists():
        Step.objects.create(
            step_type="fill_fratries",
            order=470,
            name="Table PROD des FRATRIES (jumeaux, frères et sœurs probables)",
            config={},
        )
    Step.objects.filter(step_type="fill_iso_columns").update(last_status="never_run")


class Migration(migrations.Migration):
    dependencies = [("preparation", "0004_etapes_dates_communes_doublons")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
