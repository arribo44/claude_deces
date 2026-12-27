from django.urls import reverse

from core import duckdb_utils
from preparation.tests import PreparationTestCase


class PrenomsPublicTests(PreparationTestCase):
    """Pages Prénoms sur une petite table PRENOMS écrite à la main."""

    def get(self, name, status=200, **params):
        response = self.client.get(reverse(f"stats:prenoms_{name}"), params)
        self.assertEqual(response.status_code, status)
        return response

    def remplir(self):
        (self.dir / "finale").mkdir(exist_ok=True)
        with duckdb_utils.write_connection(self.dir / "finale" / "deces.db", self.dir / ".finale.lock") as con:
            con.execute(
                """
                CREATE TABLE PRENOMS AS
                -- 300 personnes nées en 1920 : 100 MARIE (Nord), 50 JEANNE et 150 PAUL (Corse)
                SELECT 'DB' AS EVT, 'P' AS LEVEL, CASE WHEN i < 150 THEN 'F' ELSE 'M' END AS SEXE,
                       DATE '1920-05-01' AS "DATE",
                       CASE WHEN i < 100 THEN '59350' WHEN i < 120 THEN '2A004' ELSE '2B033' END AS code_commune,
                       'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS' AS PAYS,
                       CASE WHEN i < 100 THEN 'MARIE' WHEN i < 150 THEN 'JEANNE' ELSE 'PAUL' END AS PRENOM,
                       '1990' AS FICHIER
                FROM range(300) t(i)
                UNION ALL  -- MARIE en deuxième prénom des 50 JEANNE
                SELECT 'DB', 'S', 'F', DATE '1920-05-01', '2B033', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', 'MARIE', '1990'
                FROM range(50)
                UNION ALL  -- 30 MARIA nées en Italie en 1921 : moins de 200 personnes cette année-là
                SELECT 'DB', 'P', 'F', DATE '1921-01-01', NULL, 'ITALIE', 'MARIA', '1990' FROM range(30)
                UNION ALL
                SELECT 'DD', 'P', 'F', DATE '1990-02-01', '59350', 'FRANCE', 'MARIE', '1990' FROM range(100)
                """
            )

    def test_table_absente(self):
        self.get("evolution", status=503)
        self.get("palmares", status=503)

    def test_evolution(self):
        self.client.logout()  # site public
        self.remplir()
        self.get("evolution")

        def serie(**params):
            context = self.get("evolution", **params).context
            valeurs = dict(zip(context["chart"]["labels"], context["chart"]["series"][0]["data"]))
            return context, valeurs

        context, valeurs = serie(prenoms="marie")
        self.assertEqual(valeurs[1920], 333.33)  # 100 premiers prénoms pour 300 personnes
        self.assertIsNone(valeurs[1921])  # trop peu de personnes
        self.assertEqual(context["series"][0]["profil"], {"femmes": 100, "hommes": 0, "premier": 100, "suivant": 50})
        self.assertEqual(context["departements"][0][:3], ("59", "Nord (59)", 100))
        self.assertEqual(serie(prenoms="marie", level="T", mesure="nombre")[1][1920], 150)
        self.assertEqual(serie(prenoms="marie", level="S")[1][1920], 166.67)
        self.assertEqual(serie(prenoms="jeanne", dept="2B", mesure="nombre")[1][1920], 30)
        self.assertEqual(serie(prenoms="maria", dept="99", mesure="nombre")[1][1921], 30)
        self.assertEqual([c[:3] for c in context["communes"]], [("59350", "Lille (59)", 100)])
        # Dans une commune : par décennie, et la commune l'emporte sur le département.
        context, valeurs = serie(prenoms="marie", commune="lille", dept="2A")
        self.assertEqual((valeurs[1920], context["lieu"], "communes" in context), (1000, "Lille (59)", False))
        self.assertEqual(serie(prenoms="marie", evt="DD", mesure="nombre")[1][1990], 100)
        context, _ = serie(prenoms="maria", mesure="nombre")
        self.assertEqual([p[:2] for p in context["pays"]], [("ITALIE", 30)])

        response = self.get("evolution", prenoms="Marié, paul, marii")
        self.assertEqual([s["prenom"] for s in response.context["series"]], ["MARIE", "PAUL"])
        self.assertIn("MARIE", response.context["absents"][0][1])
        self.assertContains(self.get("evolution", prenoms="</script><b>"), "&lt;/SCRIPT&gt;")

    def test_saisies_invalides(self):
        self.remplir()
        for params in ({"prenoms": ","}, {"prenoms": "a,b,c,d,e"}, {"prenoms": "a", "de": 1950, "a": 1940},
                       {"prenoms": "a", "de": "x"}, {"prenoms": "a", "dept": "zz"}, {"prenoms": "a", "dept": "97"},
                       {"prenoms": "a", "commune": "zzz"}, {"prenoms": "a", "commune": "Saint-Denis"}, {"prenoms": "a", "a": 9999}):
            response = self.get("evolution", **params)
            self.assertTrue(response.context["form"].errors, params)
            self.assertNotIn("series", response.context)
        self.assertNotIn("listes", self.get("palmares", evt="XX").context)

    def test_palmares(self):
        self.remplir()
        femmes, hommes = self.get("palmares").context["listes"]
        self.assertEqual(femmes["lignes"], [("MARIE", 100, 100), ("JEANNE", 50, 50), ("MARIA", 30, 30)])
        self.assertEqual(hommes["lignes"], [("PAUL", 150, 100)])
        self.assertEqual(femmes["typiques"], [])
        femmes, _ = self.get("palmares", dept="2A").context["listes"]
        self.assertEqual([p for p, *_ in femmes["typiques"]], ["JEANNE"])
        femmes, hommes = self.get("palmares", evt="DD", de=1990, a=1990).context["listes"]
        self.assertEqual((femmes["lignes"][0][:2], hommes["lignes"]), (("MARIE", 100), []))
        femmes, _ = self.get("palmares", commune="Bastia (2B)").context["listes"]
        self.assertEqual([p for p, *_ in femmes["typiques"]], ["JEANNE"])

    def test_commune(self):
        self.get("commune", status=503)
        self.remplir()
        self.assertNotIn("lignes", self.get("commune").context)
        self.assertEqual(
            self.get("commune", commune="bastia").context["lignes"],
            [(1920, 1920, 1929, 180, [("JEANNE", 30)], [("PAUL", 150)])],
        )
        self.assertTrue(self.get("commune", commune="zzz").context["form"].errors)

    def test_table_a_l_ancien_format(self):
        """Avant la reconstruction de PRENOMS, les pages restent utilisables sans filtre de lieu."""
        self.remplir()
        with duckdb_utils.write_connection(self.dir / "finale" / "deces.db", self.dir / ".finale.lock") as con:
            con.execute("ALTER TABLE PRENOMS RENAME code_commune TO code_dpt")
        context = self.get("evolution", prenoms="marie", dept="59", commune="Lille").context
        self.assertEqual(context["series"][0]["total"], 100)
        self.assertNotIn("dept", context["form"].fields)
        self.assertEqual(self.get("palmares", dept="59").context["listes"][1]["lignes"], [("PAUL", 150, 100)])
        self.assertNotIn("lignes", self.get("commune", commune="Lille").context)
