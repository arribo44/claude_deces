"""Contrôle qualité entre la pré-PROD (prep_deces.db) et la PROD (1_FINALE/deces.db).

Toute étape qui écrit en PROD appelle verifier_qualite() avant d'y toucher : si un diagnostic
critique dépasse la tolérance (settings.QUALITE_TOLERANCE_LIGNES), elle échoue et la PROD
reste inchangée."""

from django.conf import settings

# Diagnostics (voir diagnostics/checks.py) censés être à zéro après un nettoyage complet.
# Les autres diagnostics signalent des cas douteux, qui ne bloquent pas le passage en PROD.
DIAGNOSTICS_CRITIQUES = [
    "date_naissance_invalide",
    "date_deces_invalide",
    "pays_naissance_caractere_special",
    "commune_naissance_incorrecte",
    "colonnes_derivees_perimees",
    "pays_naissance_non_normalise",
    "nom_prenom_bouche_trou",
]


class QualiteInsuffisante(Exception):
    pass


def verifier_qualite(con) -> str:
    """Retourne un résumé si les données sont propres, lève QualiteInsuffisante sinon."""
    from diagnostics.checks import CHECKS_BY_SLUG

    table = settings.DUCKDB_TABLE_NAME
    tolerance = settings.QUALITE_TOLERANCE_LIGNES

    total = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    if not total:
        raise QualiteInsuffisante("La table de pré-PROD est vide.")

    details, blocages = [], []
    for slug in DIAGNOSTICS_CRITIQUES:
        check = CHECKS_BY_SLUG[slug]
        try:
            n = con.execute(f"SELECT COUNT(*) FROM {table} WHERE {check['where_sql']}").fetchone()[0]
        except Exception as exc:
            blocages.append(f"{check['label']} : contrôle impossible ({str(exc).splitlines()[0]})")
            continue
        details.append(f"{check['label']} : {n}")
        if n > tolerance:
            blocages.append(f"{check['label']} : {n} ligne(s)")

    if blocages:
        raise QualiteInsuffisante(
            "Passage en PROD bloqué, données de pré-PROD non conformes "
            f"(tolérance : {tolerance} ligne(s) par contrôle). " + " ; ".join(blocages)
        )
    count_str = f"{total:,}".replace(",", " ")
    return f"Pré-PROD conforme ({count_str} lignes). " + " ; ".join(details)
