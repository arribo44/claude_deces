import datetime
import tempfile
from pathlib import Path

import duckdb
from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import duckdb_utils
from stats import queries as stats_queries

from .models import PreparationBatch, PreparationStep
from .runner import LotDejaEnCours, active_batch, create_batch, run_batch, run_step
from .steps.flag_doublons import FlagDoublonsStepHandler

COLONNES = (
    "nom, prenoms, sexe, date_naissance0, code_insee_naissance, commune_naissance, "
    "pays_naissance0, pays_naissance, date_deces0, code_insee_deces, fichier_origine"
)
LIGNES = """
    ('DURAND', 'JEAN, PAUL', 'M', '19200000', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19850312', '59350', '1985'),
    ('DURAND', 'MARIE', 'F', '19210500', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990000', '69123', '1999'),
    ('PETIT', 'LOUISE', 'F', '00000412', '33063', 'BORDEAUX', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '20010700', '33063', '2001'),
    ('ROSSI', 'MARIO', 'M', '19300101', '99127', 'ROME', 'ITALIE', 'ITALIE', '20230102', '13055', '2023'),
    ('MOREAU', 'ANNE', 'F', '19450230', '35238', 'RENNES', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '0000', '35238', '2010'),
    ('BLANC', 'LUCIE', 'F', '19250310', '75024', 'CLICHY', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19980701', '13055', '1999'),
    ('BLANC', 'LUCIE', 'F', '19250310', '75024', 'CLICHY', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19980701', '13204', '1999'),
    ('NOIR', 'LUC', 'M', '19250310', '59510', 'ROSENDAEL', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19980701', '75114', '1999'),
    ('NOIR', 'ABEL', 'M', '19980701', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19200000', '59350', '1998'),
    ('JUMELLE', 'ADELE', 'F', '19230514', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990203', '59350', '1999'),
    ('JUMELLE', 'EMILE', 'M', '19230514', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990204', '75115', '1999'),
    ('JUMELLE', 'ROSE', 'F', '19260630', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990205', '59350', '1999'),
    ('HOMONYME', 'PAUL', 'M', '19230101', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990203', '59350', '1999'),
    ('HOMONYME', 'LEON', 'M', '19230501', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990203', '59350', '1999'),
    ('JUMELLE', 'ADELE', 'F', '19230514', '59350', 'LILLE', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990303', '59350', '1999'),
    ('ROUX', 'YVES', 'M', '19230505', '75024', 'CLICHY', '', 'FRANCE OU ANCIENS TERRITOIRES FRANÇAIS', '19990203', '92024', '1999')
"""

CHAINE = [
    ("id_hash", {"columns": ["nom", "prenoms", "date_naissance0"], "target_column": "Id_HASH"}),
    ("flag_dates_estimees", {}),
    ("add_computed_columns", {}),
    ("add_week_columns", {}),
    ("add_geo_columns", {}),
    ("random_death_date", {}),
    ("random_death_date_mortality", {}),
    ("random_birth_date", {}),
    ("random_death_day", {}),
    ("random_birth_day", {}),
    ("fix_death_before_birth_swap", {}),
    ("fix_birth_leap_year_error", {}),
    ("random_birth_year_mortality", {}),
    ("fix_commune_naissance", {}),
    ("normalize_pays_naissance", {}),
    ("add_commune_deces_column", {}),
    ("fill_commune_deces", {}),
    ("rattacher_commune_actuelle", {}),
    ("completer_coordonnees", {}),
    ("add_iso_distance_columns", {}),
    ("fill_iso_columns", {}),
    ("fill_distance", {}),
    ("recompute_derived_columns", {}),
    ("flag_doublons", {}),
    ("controle_qualite", {}),
    ("backup_prod", {}),
    ("copy_deces_to_prod", {}),
    ("create_prenoms_table", {}),
    ("fill_prenoms_by_decade", {"decade": "toutes"}),
    ("fill_fratries", {}),
]


class PreparationTestCase(TestCase):
    """Bases DuckDB et fichier source dans un dossier temporaire : ne touche jamais DATA/."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        reglages = override_settings(
            PARQUET_DIR=self.dir,
            DUCKDB_PREP_PATH=self.dir / "prep.db",
            DUCKDB_WRITE_LOCK_PATH=self.dir / ".prep.lock",
            DUCKDB_FINALE_DIR=self.dir / "finale",
            DUCKDB_FINALE_PATH=self.dir / "finale" / "deces.db",
            PRENOMS_DECISIONS_PATH=self.dir / "decisions.csv",
            DUCKDB_ATTENTE_VERROU_SECONDES=0,
        )
        reglages.enable()
        self.addCleanup(reglages.disable)
        self.user = User.objects.create_user("test", password="test")
        self.client.force_login(self.user)
        self.ecrire_parquet("source.parquet")

    def ecrire_parquet(self, nom, exclure=""):
        duckdb.sql(
            f"""
            COPY (
                SELECT * {exclure} FROM (
                    SELECT *, CAST(try_strptime(date_naissance0, '%Y%m%d') AS TIMESTAMP) AS date_naissance,
                           CAST(try_strptime(date_deces0, '%Y%m%d') AS TIMESTAMP) AS date_deces,
                           CAST(50 AS DOUBLE) AS age, '1' AS numero_acte_deces, 0 AS flou_date_naissance
                    FROM (VALUES {LIGNES}) AS t({COLONNES})
                )
            ) TO '{self.dir / nom}' (FORMAT parquet)
            """
        )

    def importer(self, nom="source.parquet"):
        return self.client.post(reverse("imports:import_run"), {"parquet_filename": nom}, follow=True)

    def creer_chaine(self):
        for i, (step_type, config) in enumerate(CHAINE, start=1):
            PreparationStep.objects.create(step_type=step_type, name=step_type, order=i * 10, config=config)

    def lignes(self, sql, path=None):
        with duckdb_utils.read_connection(path) as con:
            return con.execute(sql).fetchall()

    def lignes_prod(self, sql):
        return self.lignes(sql, self.dir / "finale" / "deces.db")


class RejeuTests(PreparationTestCase):
    def test_import_remet_toutes_les_etapes_en_attente(self):
        self.creer_chaine()
        PreparationStep.objects.update(last_status="success", last_run_at=timezone.now())
        self.importer()
        self.assertTrue(all(s.is_pending for s in PreparationStep.objects.all()))

    def test_import_refuse_un_fichier_incomplet_sans_perdre_les_donnees(self):
        self.importer()
        self.ecrire_parquet("incomplet.parquet", exclure="EXCLUDE (date_deces0)")
        response = self.importer("incomplet.parquet")
        self.assertContains(response, "date_deces0")
        self.assertEqual(self.lignes("SELECT COUNT(*) FROM deces"), [(16,)])

    def test_rejeu_complet_identique_et_prod_complete(self):
        self.creer_chaine()
        resultats = []
        for _ in range(2):
            self.importer()
            batch = create_batch(self.user)
            self.assertTrue(run_batch(batch), batch.message)
            self.assertEqual(batch.done_steps, len(CHAINE))
            resultats.append(
                (
                    self.lignes("SELECT * FROM deces ORDER BY ALL"),
                    self.lignes_prod("SELECT * FROM DECES ORDER BY ALL"),
                    self.lignes_prod("SELECT * FROM PRENOMS ORDER BY ALL"),
                    self.lignes_prod("SELECT * FROM FRATRIES ORDER BY ALL"),
                )
            )
        self.assertEqual(resultats[0], resultats[1])
        annees = self.lignes_prod("SELECT DISTINCT FICHIER FROM PRENOMS ORDER BY 1")
        self.assertEqual(annees, [("1985",), ("1998",), ("1999",), ("2001",), ("2010",), ("2023",)])
        colonnes = [r[0] for r in self.lignes_prod("DESCRIBE PRENOMS")]
        self.assertIn("code_commune", colonnes)
        self.assertNotIn("code_dpt", colonnes)
        self.assertTrue(self.lignes_prod("SELECT 1 FROM PRENOMS WHERE code_commune IS NOT NULL LIMIT 1"))
        # Deuxième passage : la PROD du premier a été sauvegardée.
        self.assertEqual(len(list((self.dir / "finale").glob("*.backup_auto_*"))), 1)


class PassageEnProdTests(PreparationTestCase):
    def test_prenoms_a_l_ancien_format(self):
        """Une année seule est refusée sans rien perdre ; la reconstruction complète remplace la table."""
        self.creer_chaine()
        self.importer()
        self.assertTrue(run_batch(create_batch(self.user)))
        attendu = self.lignes_prod("SELECT * FROM PRENOMS ORDER BY ALL")
        with duckdb_utils.write_connection(self.dir / "finale" / "deces.db", self.dir / ".finale.lock") as con:
            con.execute("ALTER TABLE PRENOMS RENAME code_commune TO code_dpt")
        step = PreparationStep.objects.get(step_type="fill_prenoms_by_decade")
        step.config = {"decade": "1990"}
        self.assertFalse(run_step(step, self.user))
        self.assertTrue(run_step(PreparationStep.objects.get(step_type="create_prenoms_table"), self.user))
        self.assertEqual(self.lignes_prod("SELECT * FROM PRENOMS ORDER BY ALL"), attendu)
        step.config = {"decade": "toutes"}
        self.assertTrue(run_step(step, self.user))
        self.assertEqual(self.lignes_prod("SELECT code_commune FROM PRENOMS LIMIT 0"), [])
        self.assertEqual(self.lignes_prod("SELECT * FROM PRENOMS ORDER BY ALL"), attendu)

    def test_donnees_non_conformes_bloquees_et_prod_inchangee(self):
        self.creer_chaine()
        self.importer()
        self.assertTrue(run_batch(create_batch(self.user)))
        avant = self.lignes_prod("SELECT * FROM DECES ORDER BY ALL")

        with duckdb_utils.write_connection() as con:
            con.execute("UPDATE deces SET age = -5, nom = 'MODIFIE'")
        with override_settings(QUALITE_TOLERANCE_LIGNES=0):
            for step_type in ("controle_qualite", "copy_deces_to_prod", "fill_prenoms_by_decade", "fill_fratries"):
                step = PreparationStep.objects.get(step_type=step_type)
                self.assertFalse(run_step(step, self.user), step_type)
                self.assertIn("Passage en PROD bloqué", step.last_error)
        self.assertEqual(self.lignes_prod("SELECT * FROM DECES ORDER BY ALL"), avant)


class LotTests(PreparationTestCase):
    def test_arret_au_premier_echec_puis_reprise(self):
        self.creer_chaine()
        self.importer()
        PreparationStep.objects.create(step_type="inconnu", name="inconnu", order=25)
        batch = create_batch(self.user)
        self.assertFalse(run_batch(batch))
        self.assertEqual((batch.status, batch.done_steps), ("failed", 2))
        PreparationStep.objects.filter(step_type="inconnu").delete()
        batch = create_batch(self.user)
        self.assertTrue(run_batch(batch), batch.message)
        self.assertEqual(batch.done_steps, len(CHAINE) - 2)

    def test_un_seul_lot_a_la_fois(self):
        create_batch(self.user)
        with self.assertRaises(LotDejaEnCours):
            create_batch(self.user)

    def test_lot_interrompu_detecte(self):
        batch = create_batch(self.user)
        self.assertEqual(active_batch(), batch)
        PreparationBatch.objects.update(started_at=timezone.now() - datetime.timedelta(minutes=5))
        self.assertIsNone(active_batch())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "failed")

    def test_page_affiche_avancement_sans_ouvrir_la_base(self):
        self.creer_chaine()
        self.importer()
        create_batch(self.user)
        with duckdb_utils.write_connection():
            response = self.client.get(reverse("preparation:step_list"))
        self.assertContains(response, "Lot en cours")


class EtapesNettoyageTests(PreparationTestCase):
    def setUp(self):
        super().setUp()
        self.creer_chaine()
        self.importer()
        batch = create_batch(self.user)
        self.assertTrue(run_batch(batch), batch.message)

    def test_colonnes_ajoutees(self):
        """Une seule exécution de la chaîne (lente) pour toutes les vérifications en lecture."""
        for verifier in (
            self.verifier_precision_des_dates,
            self.verifier_commune_actuelle,
            self.verifier_distance_avec_ancien_code_et_arrondissement,
            self.verifier_doublon_garde_le_lieu_le_plus_precis,
            self.verifier_doublon_compte_une_fois,
            self.verifier_meme_commune_malgre_un_code_different,
            self.verifier_jumeaux_et_fratries,
        ):
            with self.subTest(verifier.__name__):
                verifier()

    def verifier_precision_des_dates(self):
        self.assertEqual(
            self.lignes(
                "SELECT nom, prenoms, db_precision, dd_precision FROM deces "
                "WHERE nom IN ('DURAND', 'MOREAU', 'NOIR', 'PETIT') ORDER BY nom, prenoms"
            ),
            [
                ("DURAND", "JEAN, PAUL", "annee", "exacte"),
                ("DURAND", "MARIE", "mois", "annee"),
                ("MOREAU", "ANNE", "estimee", "inconnue"),
                # Dates inversées dans le fichier : la précision a suivi l'échange.
                ("NOIR", "ABEL", "annee", "exacte"),
                ("NOIR", "LUC", "exacte", "exacte"),
                ("PETIT", "LOUISE", "estimee", "mois"),
            ],
        )

    def test_precision_refusee_sur_des_dates_deja_completees(self):
        with duckdb_utils.write_connection() as con:
            con.execute("ALTER TABLE deces DROP COLUMN db_precision")
        step = PreparationStep.objects.get(step_type="flag_dates_estimees")
        self.assertFalse(run_step(step, self.user))
        self.assertIn("Réimportez", step.last_error)

    def verifier_commune_actuelle(self):
        rows = self.lignes(
            "SELECT DISTINCT code_insee_naissance, db_code_actuel, db_commune_actuelle, db_dept_actuel "
            "FROM deces WHERE code_insee_naissance IN ('75024', '59510', '99127') ORDER BY 1"
        )
        self.assertEqual(
            rows,
            [
                ("59510", "59183", "DUNKERQUE", "59"),
                ("75024", "92024", "CLICHY", "92"),
                ("99127", None, None, None),
            ],
        )
        self.assertEqual(
            self.lignes("SELECT dd_code_actuel, dd_commune_actuelle FROM deces WHERE prenoms = 'LUC'"),
            [("75056", "PARIS")],
        )

    def verifier_distance_avec_ancien_code_et_arrondissement(self):
        distance = self.lignes("SELECT Distance FROM deces WHERE prenoms = 'LUC'")[0][0]
        self.assertTrue(235 <= distance <= 260, distance)  # Dunkerque - Paris

    def verifier_doublon_garde_le_lieu_le_plus_precis(self):
        self.assertEqual(
            self.lignes("SELECT nom, code_insee_deces FROM deces WHERE est_doublon"), [("BLANC", "13055")]
        )

    def verifier_doublon_compte_une_fois(self):
        self.assertEqual(
            self.lignes_prod("SELECT COUNT(*) FROM PRENOMS WHERE PRENOM = 'LUCIE' AND EVT = 'DB'"), [(1,)]
        )
        with duckdb_utils.read_connection() as con:
            self.assertEqual(stats_queries.get_kpis(con)["total"], 15)

    def verifier_meme_commune_malgre_un_code_different(self):
        self.assertEqual(
            self.lignes("SELECT iso_commune, Distance FROM deces WHERE nom = 'ROUX'"), [(1, None)]
        )

    def verifier_jumeaux_et_fratries(self):
        rows = self.lignes_prod(
            "SELECT type, nb_membres, string_agg(prenoms, '+' ORDER BY rang) FROM FRATRIES "
            "GROUP BY id_fratrie, type, nb_membres ORDER BY type"
        )
        # HOMONYME : 4 mois d'écart, impossible pour une même mère. BLANC : doublon.
        # ADELE, publiée avec deux dates de décès, n'est pas sa propre jumelle.
        self.assertEqual(rows, [("fratrie", 3, "ADELE+EMILE+ROSE"), ("jumeaux", 2, "ADELE+EMILE")])


class DoublonsTests(SimpleTestCase):
    """Prénoms écrits autrement pour une même personne, sans confondre de vrais jumeaux."""

    def test_variantes_de_prenoms(self):
        # (nom, prénoms, sexe, naissance, décès, doublon attendu)
        cas = [
            ("A", "MARIE, JEANNE", "F", "19370313", "19991212", False),
            ("A", "MARIE-JEANNE", "F", "19370313", "19991212", True),
            ("B", "ALICE", "F", "19100912", "19950428", True),
            ("B", "ALICE, MARIE", "F", "19100912", "19950428", False),
            ("C", "GILSELE, LUCIE", "F", "19500326", "20030518", None),
            ("C", "GISELE, LUCIE", "F", "19500326", "20030518", None),
            ("D", "JOSEPH, EUGENE", "M", "19140916", "19940320", None),
            ("D", "EUGENE, JOSEPH", "M", "19140916", "19940320", None),
            # Jumeaux nés et morts le même jour, ou adultes aux prénoms différents.
            ("E", "LEA", "F", "20160404", "20160404", False),
            ("E", "LEANA", "F", "20160404", "20160404", False),
            ("F", "CLAIRE", "F", "19680209", "19810217", False),
            ("F", "NATHALIE", "F", "19680209", "19810217", False),
            ("G", "JEAN", "M", "19061226", "19841221", False),
            ("G", "JEANNE", "F", "19061226", "19841221", False),
            # Mêmes prénoms proches, mais décès à des dates différentes.
            ("H", "ANNE, MARIE", "F", "19130415", "19940907", False),
            ("H", "ANNE-MARIE", "F", "19130415", "20020306", False),
        ]
        con = duckdb.connect()
        self.addCleanup(con.close)
        valeurs = ", ".join(str(c[:5]) for c in cas)
        con.execute(
            f"""
            CREATE TABLE {settings.DUCKDB_TABLE_NAME} AS
            SELECT *, strptime(date_naissance0, '%Y%m%d') AS date_naissance,
                   strptime(date_deces0, '%Y%m%d') AS date_deces,
                   'exacte' AS db_precision, 'exacte' AS dd_precision, '59350' AS db_code_actuel,
                   '59350' AS code_insee_naissance, '59350' AS code_insee_deces, '2020' AS fichier_origine
            FROM (VALUES {valeurs}) AS t(nom, prenoms, sexe, date_naissance0, date_deces0)
            """
        )
        for _ in range(2):  # rejouable
            FlagDoublonsStepHandler().apply(con, {})
            obtenu = con.execute(
                f"SELECT nom, prenoms, est_doublon FROM {settings.DUCKDB_TABLE_NAME}"
            ).fetchall()
            for nom, prenoms, _sexe, _n, _d, attendu in cas:
                if attendu is not None:
                    self.assertIn((nom, prenoms, attendu), obtenu)
            for nom in "CD":
                self.assertEqual(sum(d for n, _p, d in obtenu if n == nom), 1, nom)
