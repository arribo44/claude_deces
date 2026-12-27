from django.test import SimpleTestCase
from django.urls import reverse

from preparation.runner import create_batch, run_batch
from preparation.tests import PreparationTestCase

from . import communes


class CommunesTests(SimpleTestCase):
    def test_recherche_tolerante(self):
        self.assertEqual(communes.codes_pour("st-denis (93)"), ["93066"])
        self.assertIn("97411", communes.codes_pour("Saint Denis"))
        self.assertEqual(communes.codes_pour("Orleans"), communes.codes_pour("ORLÉANS (45)"))
        self.assertEqual(communes.codes_pour("Nullepart"), [])
        self.assertIn("Lille (59)", communes.suggestions("lill"))


class SitePublicTests(PreparationTestCase):
    """Une seule exécution de la chaîne (lente) pour toutes les pages."""

    def get(self, url_name, params=None, status=200, args=()):
        response = self.client.get(reverse(f"deces:{url_name}", args=args), params or {})
        self.assertEqual(response.status_code, status, url_name)
        return response

    def prenoms(self, **params):
        response = self.get("recherche", params)
        self.assertEqual(response.context["form"].errors, {})
        return [p["prenoms"] for p in response.context["personnes"]]

    def test_pages(self):
        self.get("recherche", status=503)  # PROD pas encore construite

        self.creer_chaine()
        self.importer()
        batch = create_batch(self.user)
        self.assertTrue(run_batch(batch), batch.message)
        self.client.logout()  # site public

        for verifier in (self.recherche, self.saisies_invalides, self.fiche, self.statistiques, self.jumeaux):
            with self.subTest(verifier.__name__):
                verifier()

    def recherche(self):
        self.assertEqual(self.prenoms(nom="durand"), ["JEAN, PAUL", "MARIE"])
        self.assertEqual(self.prenoms(nom="dur*", prenom="paul"), ["JEAN, PAUL"])
        self.assertEqual(self.prenoms(nom="blanc"), ["LUCIE"])  # doublon affiché une fois
        # Ancien code 75024 retrouvé par le nom actuel de la commune.
        self.assertEqual(self.prenoms(commune="Clichy (92)", lieu="naissance"), ["LUCIE", "YVES"])
        self.assertEqual(self.prenoms(commune="Clichy (92)", lieu="deces"), ["YVES"])
        self.assertEqual(self.prenoms(nom="jumelle", ne_de=1925, ne_a=1930), ["ROSE"])
        # Caractères spéciaux pris au pied de la lettre.
        self.assertEqual(self.prenoms(nom="D%*"), [])
        self.assertEqual(self.prenoms(nom="' OR 1=1 --"), [])

    def saisies_invalides(self):
        for params in ({"sexe": "F"}, {"nom": "d*"}, {"commune": "Nullepart"}, {"nom": "a", "ne_de": 1950, "ne_a": 1900}):
            response = self.get("recherche", params)
            self.assertTrue(response.context["form"].errors, params)
            self.assertNotIn("personnes", response.context)
        self.get("recherche", {"nom": "durand", "page": "abc"})
        self.get("recherche", {"nom": "durand", "page": "999"})

    def _id(self, nom, prenoms):
        return self.lignes_prod(f"SELECT \"Id_HASH\" FROM DECES WHERE nom = '{nom}' AND prenoms = '{prenoms}'")[0][0]

    def fiche(self):
        response = self.get("personne", args=[self._id("JUMELLE", "EMILE")])
        self.assertContains(response, "Jumeaux")
        self.assertContains(response, "Frères et sœurs")
        self.assertContains(response, "ROSE")
        # Jour et mois inconnus dans le fichier : seule l'année est affichée.
        response = self.get("personne", args=[self._id("DURAND", "JEAN, PAUL")])
        self.assertContains(response, "1920,")
        self.assertNotContains(response, "/1920")
        self.assertContains(response, "Aucun frère")
        self.assertContains(self.get("personne", args=[self._id("BLANC", "LUCIE")]), "avec un autre lieu")
        self.get("personne", args=["inconnu"], status=404)

    def statistiques(self):
        self.assertEqual(self.get("nom", {"nom": "Durand"}).context["stats"]["total"], 2)
        self.get("nom", {"nom": "zzz"}, status=404)
        self.get("nom", status=404)
        stats = self.get("commune", args=["92024"]).context["stats"]
        self.assertEqual((stats["natifs"], stats["deces"], stats["sur_place"]), (2, 1, 1))
        self.get("commune", args=["00000"], status=404)

    def jumeaux(self):
        response = self.get("jumeaux")
        self.assertEqual([len(g["membres"]) for g in response.context["groupes"]], [2])
        self.assertEqual(self.get("jumeaux", {"min": "3"}).context["groupes"], [])
        self.get("jumeaux", {"min": "x", "page": "-4"})
