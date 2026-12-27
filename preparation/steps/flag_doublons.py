from django import forms
from django.conf import settings

from core.duckdb_utils import get_columns

from ..registry import BaseStepHandler, register_step

REQUIRED_COLUMNS = {"dd_precision", "db_code_actuel"}

# Codes des villes entières : moins précis que celui d'un de leurs arrondissements.
VILLES_A_ARRONDISSEMENTS = "('75056', '69123', '13055')"

# De vrais jumeaux peuvent mourir le même jour, surtout nourrissons : avant 2 ans, seuls des
# prénoms aux lettres identiques ("MARIE, JEANNE" et "MARIE-JEANNE") désignent la même personne.
# Ensuite, on accepte aussi des prénoms omis ou dans un autre ordre, et une faute de frappe.
AGE_MIN_JOURS = 730
MEMES_PRENOMS = """(
    (a.lettres = b.lettres AND a.lettres != '')
    OR (a.grand AND len(a.mots) > 0 AND len(b.mots) > 0
        AND (list_has_all(a.mots, b.mots) OR list_has_all(b.mots, a.mots)))
    OR (a.grand AND a."sexe" = b."sexe" AND least(length(a.lettres), length(b.lettres)) >= 5
        AND (damerau_levenshtein(a.lettres, b.lettres) <= 2
             OR jaro_winkler_similarity(a.lettres, b.lettres) > 0.9))
)"""


@register_step
class FlagDoublonsStepHandler(BaseStepHandler):
    slug = "flag_doublons"
    category = "nom_prenom"
    label = "Marquer les doublons (même personne publiée plusieurs fois)"
    description = (
        "Ajoute \"est_doublon\" : vrai pour les lignes en trop quand une même personne (nom, "
        "date et commune de naissance, date de décès exacte identiques, prénoms identiques ou "
        "presque) figure plusieurs fois : deux lieux de décès (Marseille et un de ses "
        "arrondissements), ou prénoms écrits autrement (MARIE-JEANNE et MARIE, JEANNE ; prénoms "
        "secondaires absents ; faute de frappe). La ligne gardée est celle du lieu le plus précis, "
        "puis des prénoms les plus complets, puis du fichier le plus récent. Aucune ligne n'est supprimée : filtrer sur \"est_doublon\" = FALSE "
        "pour compter les personnes."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = settings.DUCKDB_TABLE_NAME
        existing = set(get_columns(con, table))
        missing = REQUIRED_COLUMNS - existing
        if missing:
            raise ValueError(
                f"Colonne(s) manquante(s) : {', '.join(sorted(missing))}. Exécutez d'abord les "
                "étapes qui marquent la précision des dates et rattachent les communes actuelles."
            )

        if "est_doublon" not in existing:
            con.execute(f'ALTER TABLE {table} ADD COLUMN "est_doublon" BOOLEAN DEFAULT FALSE')
        else:
            con.execute(f'UPDATE {table} SET "est_doublon" = FALSE WHERE "est_doublon"')

        # Même personne probable : tout est identique sauf, peut-être, l'écriture des prénoms.
        key = (
            '"nom", "date_naissance0", "date_deces0", '
            'coalesce("db_code_actuel", "code_insee_naissance", \'\')'
        )
        eligible = "TRIM(\"nom\") != '' AND TRIM(\"prenoms\") != '' AND \"dd_precision\" = 'exacte'"
        # Présélection sur un hash de la clé, pour ne comparer que les quelques lignes concernées.
        count = con.execute(
            f"""
            WITH suspects AS (
                SELECT hash({key}) AS h FROM {table} WHERE {eligible} GROUP BY 1 HAVING COUNT(*) > 1
            ),
            candidats AS (
                SELECT rowid AS rid, "prenoms", "sexe", dense_rank() OVER (ORDER BY {key}) AS groupe,
                       "db_precision" = 'exacte' AS naissance_exacte,
                       date_diff('day', "date_naissance", "date_deces") >= {AGE_MIN_JOURS} AS grand,
                       regexp_replace("prenoms", '[^[:alpha:]]', '', 'g') AS lettres,
                       list_filter(regexp_split_to_array("prenoms", '[^[:alpha:]]+'), x -> x != '') AS mots,
                       row_number() OVER (
                           PARTITION BY {key}
                           ORDER BY (coalesce("code_insee_deces", '') IN ('', {VILLES_A_ARRONDISSEMENTS[1:-1]})),
                                    len(string_split("prenoms", ',')) DESC, length("prenoms") DESC,
                                    "fichier_origine" DESC NULLS LAST, "code_insee_deces" DESC,
                                    "code_insee_naissance" DESC, "prenoms", "sexe", rowid
                       ) AS rang
                FROM {table}
                WHERE {eligible} AND hash({key}) IN (SELECT h FROM suspects)
            ),
            en_trop AS (
                SELECT DISTINCT b.rid
                FROM candidats a JOIN candidats b ON a.groupe = b.groupe AND a.rang < b.rang
                WHERE a."prenoms" = b."prenoms"
                   OR (a.naissance_exacte AND {MEMES_PRENOMS})
            )
            UPDATE {table} SET "est_doublon" = TRUE FROM en_trop WHERE {table}.rowid = en_trop.rid
            """
        ).fetchone()[0]
        return f"{count} ligne(s) marquée(s) comme doublon (aucune supprimée)."
