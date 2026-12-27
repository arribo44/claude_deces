from django.core.management.base import BaseCommand, CommandError

from preparation.models import PreparationBatch
from preparation.runner import LotDejaEnCours, create_batch, run_batch


class Command(BaseCommand):
    help = "Exécute dans l'ordre toutes les étapes de préparation en attente."

    def add_arguments(self, parser):
        parser.add_argument("--lot", type=int, help="Lot déjà créé par l'application (usage interne).")

    def handle(self, *args, **options):
        if options["lot"]:
            batch = PreparationBatch.objects.get(pk=options["lot"], status="running")
        else:
            try:
                batch = create_batch(None)
            except LotDejaEnCours:
                raise CommandError("Un lot est déjà en cours.")
        ok = run_batch(batch)
        self.stdout.write(batch.message)
        if not ok:
            raise CommandError("Lot arrêté sur une étape en échec.")
