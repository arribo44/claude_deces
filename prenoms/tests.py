from django.conf import settings
from django.urls import reverse

from core import duckdb_utils
from preparation.models import PreparationStep
from preparation.runner import run_step
from preparation.tests import PreparationTestCase

from .models import PrenomDecision


class SauvegardeDecisionsTests(PreparationTestCase):
    def jouer(self, step_type):
        step, _ = PreparationStep.objects.get_or_create(step_type=step_type, defaults={"name": step_type})
        ok = run_step(step, self.user)
        return ok, step.last_error or step.runs.first().result_summary

    def decider(self, action, prenom="JOOSEPH", correction="JOSEPH"):
        cle = f"M|{prenom}"
        self.client.post(
            reverse("prenoms:validation_decide"),
            {"do": f"{action}::{cle}", f"corr::{cle}": correction, f"sugg::{cle}": correction, f"conf::{cle}": 74},
        )

    def etat(self):
        return list(PrenomDecision.objects.order_by("prenom").values_list("prenom", "decision", "correction", "decided_at"))

    def test_nouvelle_installation_puis_fusion_et_annulation(self):
        self.decider("accept")
        self.decider("refuse", "MATHIS")
        avant = self.etat()
        self.assertEqual([e[1] for e in avant], ["accepte", "refuse"])
        self.assertTrue(self.jouer("sauvegarder_decisions_prenoms")[0])
        contenu = settings.PRENOMS_DECISIONS_PATH.read_text()
        self.assertNotIn(self.user.username, contenu)

        # Base vide : sauvegarder d'abord ne vide pas le fichier, recharger rend tout, dates comprises.
        PrenomDecision.objects.all().delete()
        self.jouer("sauvegarder_decisions_prenoms")
        self.assertEqual(settings.PRENOMS_DECISIONS_PATH.read_text(), contenu)
        self.jouer("recharger_decisions_prenoms")
        self.assertEqual(self.etat(), avant)

        # Une décision plus récente n'est pas écrasée, et une annulation ne revient pas.
        self.decider("accept", correction="JOSEPHE")
        self.decider("reset", "MATHIS")
        self.jouer("recharger_decisions_prenoms")
        self.assertEqual([e[:3] for e in self.etat()], [("JOOSEPH", "accepte", "JOSEPHE")])
        self.jouer("sauvegarder_decisions_prenoms")
        self.assertIn("JOSEPHE", settings.PRENOMS_DECISIONS_PATH.read_text())

    def test_fichier_absent_ou_illisible(self):
        self.assertTrue(self.jouer("recharger_decisions_prenoms")[0])
        self.decider("accept")
        self.jouer("sauvegarder_decisions_prenoms")
        with settings.PRENOMS_DECISIONS_PATH.open("a") as f:
            f.write("M,X,peut-etre,,,,2026-01-01\n")
        ok, message = self.jouer("recharger_decisions_prenoms")
        self.assertFalse(ok)
        self.assertIn("ligne 3", message)

    def test_decision_appliquee_meme_si_l_analyse_ne_signale_rien(self):
        self.importer()
        self.decider("accept", "PAUL", "PAULIN")
        self.decider("refuse", "LEON")
        self.assertTrue(self.jouer("analyze_prenoms_typos")[0])
        self.assertEqual(self.lignes("SELECT COUNT(*) FROM prenoms_suspects"), [(0,)])
        with duckdb_utils.write_connection() as con:
            con.execute("ALTER TABLE deces ADD COLUMN IF NOT EXISTS Id_HASH VARCHAR")
        ok, message = self.jouer("apply_prenoms_corrections")
        self.assertTrue(ok, message)
        self.assertEqual(
            self.lignes("SELECT prenoms FROM deces WHERE nom IN ('DURAND', 'HOMONYME') ORDER BY 1"),
            [("JEAN, PAULIN",), ("LEON",), ("MARIE",), ("PAULIN",)],
        )
