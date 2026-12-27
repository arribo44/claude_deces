"""Remet la liste d'étapes dans un ordre rejouable de bout en bout sur un nouveau fichier.

- corrections de prénoms validées : étape ajoutée, après l'analyse ;
- iso_* et Distance : après la normalisation des pays ;
- passage en PROD : contrôle qualité, sauvegarde, copie, puis reconstruction de PRENOMS.
Aucune étape n'est exécutée ici."""

from django.db import migrations

ORDRES = {
    "analyze_prenoms_typos": 356,
    "fill_iso_columns": 406,
    "fill_distance": 407,
    "recompute_derived_columns": 410,
    "copy_deces_to_prod": 430,
    "create_prenoms_table": 440,
    "fill_prenoms": 450,
    "fill_prenoms_by_decade": 460,
}

NOUVELLES = [
    ("apply_prenoms_corrections", 357, "Appliquer les corrections de prénoms (validées + confiance élevée)"),
    ("controle_qualite", 420, "Contrôler la qualité avant passage en PROD"),
    ("backup_prod", 425, "Sauvegarder la base de PROD"),
]

# À rejouer dès le prochain "Exécuter tout" : les corrections de prénoms modifient la pré-PROD,
# la PROD doit donc être regénérée derrière.
A_REJOUER = ["recompute_derived_columns", "copy_deces_to_prod", "fill_prenoms_by_decade"]


def appliquer(apps, schema_editor):
    Step = apps.get_model("preparation", "PreparationStep")
    if not Step.objects.filter(step_type="copy_deces_to_prod").exists():
        return  # liste d'étapes vide ou personnalisée autrement : ne rien imposer

    for step_type, order in ORDRES.items():
        Step.objects.filter(step_type=step_type).update(order=order)
    for step_type, order, name in NOUVELLES:
        if not Step.objects.filter(step_type=step_type).exists():
            Step.objects.create(step_type=step_type, order=order, name=name, config={})

    # L'étape "une seule année" ferait double emploi avec la reconstruction complète.
    Step.objects.filter(step_type="fill_prenoms").update(is_active=False)
    Step.objects.filter(step_type="fill_prenoms_by_decade").update(config={"decade": "toutes"})
    Step.objects.filter(step_type__in=A_REJOUER).update(last_status="never_run")


class Migration(migrations.Migration):
    dependencies = [("preparation", "0002_lot_preparation")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
