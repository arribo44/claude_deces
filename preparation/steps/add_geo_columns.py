import csv
import unicodedata

from django import forms

from core.duckdb_utils import rebuild_table_with_columns

from ..registry import BaseStepHandler, register_step

# Continent du pays de naissance ("pays_naissance"), couvrant ~99,99 % des enregistrements
# (les ~300 valeurs les plus fréquentes sur 1101 valeurs distinctes ; le reste — variantes de
# frappe très rares, codes bruts résiduels type "99134" — reste NULL faute de pouvoir les
# rattacher avec certitude). Choix de continent pour les cas transcontinentaux/ambigus :
# Russie/URSS -> Europe, Turquie -> Asie (sauf "TURQUIE D'EUROPE" -> Europe), Chypre ->
# Europe, Réunion/Mayotte -> Afrique (géographie), Guyane/Martinique/Guadeloupe -> Amérique.
COUNTRY_TO_CONTINENT = {
    "FRANCE OU ANCIENS TERRITOIRES FRANÇAIS": "Europe",
    "ALGERIE": "Afrique",
    "ITALIE": "Europe",
    "ESPAGNE": "Europe",
    "MAROC": "Afrique",
    "TUNISIE": "Afrique",
    "REUNION": "Afrique",
    "REUNION(LA)": "Afrique",
    "97 REUNION": "Afrique",
    "PORTUGAL": "Europe",
    "MARTINIQUE": "Amérique",
    "ALLEMAGNE": "Europe",
    "ALLEMAGNE FEDERALE": "Europe",
    "EX-REPUBLIQUE FEDERALE D'ALLEM": "Europe",
    "REPUBLIQUE DEMOCRATIQUE ALLEMA": "Europe",
    "RDA": "Europe",
    "(ALLEMAGNE)": "Europe",
    "GUADELOUPE": "Amérique",
    "POLOGNE": "Europe",
    "(POLOGNE)": "Europe",
    "BELGIQUE": "Europe",
    "(BELGIQUE)": "Europe",
    "ROYAUME-UNI": "Europe",
    "GRANDE-BRETAGNE": "Europe",
    "ECOSSE": "Europe",
    "PAYS DE GALLES": "Europe",
    "IRLANDE DU NORD": "Europe",
    "T ROYAUM UNI": "Europe",
    "JERSEY": "Europe",
    "ANGLO NORMAN": "Europe",
    "GIBRALTAR": "Europe",
    "SUISSE": "Europe",
    "(SUISSE)": "Europe",
    "TURQUIE": "Asie",
    "TURQUIE D'EUROPE": "Europe",
    "TURQUIE ASI": "Asie",
    "TURQUIE D'ASIE": "Asie",
    "VIETNAM": "Asie",
    "SUD-VIETNAM": "Asie",
    "NORD-VIETNAM": "Asie",
    "VIET-NAM DU SUD": "Asie",
    "SUD VIET NAM": "Asie",
    "SUD  VIETNAM": "Asie",
    "TONKIN": "Asie",
    "COCHINCHINE": "Asie",
    "ANNAM": "Asie",
    "INDOCHINE": "Asie",
    "MADAGASCAR": "Afrique",
    "SENEGAL": "Afrique",
    "SERBIE": "Europe",
    "SERBIE ET MONTENEGRO": "Europe",
    "SERBIE MONTENEGRO": "Europe",
    "MONTENEGRO": "Europe",
    "GUYANE": "Amérique",
    "GUYANA": "Amérique",
    "ROUMANIE": "Europe",
    "RUSSIE": "Europe",
    "FEDERATION DE RUSSIE": "Europe",
    "U.R.S.S.": "Europe",
    "U.R.S.S": "Europe",
    "URSS": "Europe",
    "SIBERIE": "Asie",
    "CAMBODGE": "Asie",
    "EGYPTE": "Afrique",
    "INDE": "Asie",
    "LIBAN": "Asie",
    "HAITI": "Amérique",
    "YOUGOSLAVIE": "Europe",
    "HONGRIE": "Europe",
    "COTE D'IVOIRE": "Afrique",
    "COTE D IVOIRE": "Afrique",
    "COTE-D'IVOIRE": "Afrique",
    "LAOS": "Asie",
    "CAMEROUN": "Afrique",
    "CAMEROUN ET TOGO": "Afrique",
    "MALI": "Afrique",
    "COMORES": "Afrique",
    "GRANDE COMORE": "Afrique",
    "PAYS-BAS": "Europe",
    "PAYS BAS": "Europe",
    "TERRITOIRE DES PAYS-BAS": "Amérique",
    "TERRITOIRE DES PAYS-BAS : ANTI": "Amérique",
    "ANTILLES NEERLANDAISES": "Amérique",
    "SAINT-MARTIN (PARTIE NEERLANDA": "Amérique",
    "CHINE": "Asie",
    "MAURICE": "Afrique",
    "ILE-MAURICE": "Afrique",
    "TCHECOSLOVAQUIE": "Europe",
    "TCHEQUE (REPUBLIQUE)": "Europe",
    "REPUBLIQUE TCHEQUE": "Europe",
    "CONGO": "Afrique",
    "CONGO (REPUBLIQUE DEMOCRATIQUE": "Afrique",
    "MOYEN CONGO": "Afrique",
    "AUTRICHE": "Europe",
    "GRECE": "Europe",
    "SYRIE": "Asie",
    "ETATS-UNIS": "Amérique",
    "ETATS UNIS": "Amérique",
    "ETATS-UNIS-D'AMERIQUE": "Amérique",
    "U.S.A.": "Amérique",
    "U.S.A": "Amérique",
    "U S A": "Amérique",
    "LUXEMBOURG": "Europe",
    "BRESIL": "Amérique",
    "ARGENTINE": "Amérique",
    "GUINEE": "Afrique",
    "GUINEE-BISSAU": "Afrique",
    "GUINEE BISSAU": "Afrique",
    "GUINEE EQUATORIALE": "Afrique",
    "SRI LANKA": "Asie",
    "SRI-LANKA": "Asie",
    "CEYLAN": "Asie",
    "IRAN": "Asie",
    "MONACO": "Europe",
    "PRINCIPAUTE DE MONACO": "Europe",
    "BULGARIE": "Europe",
    "UKRAINE": "Europe",
    "CANADA": "Amérique",
    "BENIN": "Afrique",
    "DAHOMEY": "Afrique",
    "CHILI": "Amérique",
    "TOGO": "Afrique",
    "ARMENIE": "Asie",
    "GEORGIE": "Asie",
    "PAKISTAN": "Asie",
    "CAP-VERT": "Afrique",
    "CAP VERT": "Afrique",
    "ILES DU CAP VERT": "Afrique",
    "SUEDE": "Europe",
    "MAURITANIE": "Afrique",
    "DANEMARK": "Europe",
    "SURINAME": "Amérique",
    "SURINAM": "Amérique",
    "GABON": "Afrique",
    "MAYOTTE": "Afrique",
    "98 MAYOTTE": "Afrique",
    "98MAYOTTE": "Afrique",
    "JAPON": "Asie",
    "DOMINIQUE": "Amérique",
    "ILE DE LA DOMINIQUE": "Amérique",
    "ANGOLA": "Afrique",
    "ISRAEL": "Asie",
    "CENTRAFRICAINE (REPUBLIQUE)": "Afrique",
    "REPUBLIQUE CENTRAFRICAINE": "Afrique",
    "CENTRAFRIQUE": "Afrique",
    "COLOMBIE": "Amérique",
    "MEXIQUE": "Amérique",
    "ALBANIE": "Europe",
    "TCHAD": "Afrique",
    "ZAIRE": "Afrique",
    "SAINTE-LUCIE": "Amérique",
    "SAINTE LUCIE": "Amérique",
    "CROATIE": "Europe",
    "PEROU": "Amérique",
    "PHILIPPINES": "Asie",
    "NOUVELLE CALEDONIE": "Océanie",
    "NOUVELLE-CALEDONIE": "Océanie",
    "SLOVAQUIE": "Europe",
    "IRAQ": "Asie",
    "IRAK": "Asie",
    "SOUDAN": "Afrique",
    "AUSTRALIE": "Océanie",
    "THAILANDE": "Asie",
    "IRLANDE, OU EIRE": "Europe",
    "IRLANDE": "Europe",
    "AFRIQUE DU SUD": "Afrique",
    "AFRIQUE SUD": "Afrique",
    "BURKINA": "Afrique",
    "BURKINA-FASO": "Afrique",
    "BURKINA FASO": "Afrique",
    "HAUTE VOLTA": "Afrique",
    "HAUTE-VOLTA": "Afrique",
    "AFGHANISTAN": "Asie",
    "INDONESIE": "Asie",
    "LITUANIE": "Europe",
    "DJIBOUTI": "Afrique",
    "REPUBLIQUE DE DJIBOUTI": "Afrique",
    "ACORES, MADERE": "Europe",
    "ACORES": "Europe",
    "MADERE": "Europe",
    "GHANA": "Afrique",
    "MOLDAVIE": "Europe",
    "NIGER": "Afrique",
    "KOSOVO": "Europe",
    "CUBA": "Amérique",
    "NORVEGE": "Europe",
    "ETHIOPIE": "Afrique",
    "FINLANDE": "Europe",
    "LIBYE": "Afrique",
    "LYBIE": "Afrique",
    "POLYNESIE FRANCAISE": "Océanie",
    "NIGERIA": "Afrique",
    "URUGUAY": "Amérique",
    "BOSNIE-HERZEGOVINE": "Europe",
    "BOSNIE HERZEGOVINE": "Europe",
    "BOSNIE": "Europe",
    "KOWEIT": "Asie",
    "LETTONIE": "Europe",
    "SAINT PIERRE ET MIQUELON": "Amérique",
    "SAINT-PIERRE ET MIQUELON": "Amérique",
    "SAINT-PIERRE-ET-MIQUELON": "Amérique",
    "ST PIERRE ET MIQUELON": "Amérique",
    "DOMINICAINE (REPUBLIQUE)": "Amérique",
    "REPUBLIQUE DOMINICAINE": "Amérique",
    "SAINT DOMINGUE": "Amérique",
    "BANGLADESH": "Asie",
    "AZERBAIDJAN": "Asie",
    "COREE": "Asie",
    "COREE (REPUBLIQUE DE)": "Asie",
    "COREE DU SUD": "Asie",
    "COREE (REPUBLIQUE POPULAIRE DE": "Asie",
    "ANDORRE": "Europe",
    "SLOVENIE": "Europe",
    "RWANDA": "Afrique",
    "TANGER": "Afrique",
    "SOMALIE": "Afrique",
    "MALAISIE": "Asie",
    "ESTONIE": "Europe",
    "MALTE": "Europe",
    "EQUATEUR": "Amérique",
    "BIELORUSSIE": "Europe",
    "ANTILLES BRITANNIQUES": "Amérique",
    "ANTILLES BRITANIQUES": "Amérique",
    "VIERGES BRITANNIQUES (ILES)": "Amérique",
    "VIERGES DES ETATS-UNIS (ILES)": "Amérique",
    "ILES VIERGES": "Amérique",
    "BOLIVIE": "Amérique",
    "BURUNDI": "Afrique",
    "GAMBIE": "Afrique",
    "KAZAKHSTAN": "Asie",
    "NOUVELLE-ZELANDE": "Océanie",
    "NOUVELLE ZELANDE": "Océanie",
    "HONG-KONG": "Asie",
    "HONG KONG": "Asie",
    "SINGAPOUR": "Asie",
    "ARABIE SAOUDITE": "Asie",
    "ARABIE SAOUDIENNE": "Asie",
    "PANAMA": "Amérique",
    "VANUATU": "Océanie",
    "NOUVELLES HEBRIDES": "Océanie",
    "JORDANIE": "Asie",
    "(ITALIE)": "Europe",
    "TAIWAN": "Asie",
    "MONGOLIE": "Asie",
    "KENYA": "Afrique",
    "MOZAMBIQUE": "Afrique",
    "EX-MOZAMBIQUE": "Afrique",
    "CHYPRE": "Europe",
    "CHYPRE EUROPE": "Europe",
    "PALESTINE": "Asie",
    "PALESTINE (ETAT DE)": "Asie",
    "JAMAIQUE": "Amérique",
    "SICILE": "Europe",
    "SARDAIGNE": "Europe",
    "SARRE": "Europe",
    "GUATEMALA": "Amérique",
    "ERYTHREE": "Afrique",
    "SAINT-MARIN": "Europe",
    "SAINT MARIN": "Europe",
    "TANZANIE": "Afrique",
    "PARAGUAY": "Amérique",
    "BIRMANIE": "Asie",
    "SIERRA LEONE": "Afrique",
    "LIBERIA": "Afrique",
    "ZIMBABWE": "Afrique",
    "ZAMBIE": "Afrique",
    "YEMEN": "Asie",
    "SEYCHELLES": "Afrique",
    "COSTA RICA": "Amérique",
    "EL SALVADOR": "Amérique",
    "LE SALVADOR": "Amérique",
    "TRINITE-ET-TOBAGO": "Amérique",
    "TRINITE ET TOBAGO": "Amérique",
    "OUZBEKISTAN": "Asie",
    "WALLIS ET FUTUNA": "Océanie",
    "NEPAL": "Asie",
    "OUGANDA": "Afrique",
    "OCEAN INDIEN (TERRITOIRE BRITA": "Afrique",
    "EMIRATS ARABES UNIS": "Asie",
    "EMIRAT ARABES UNIS": "Asie",
    "KIRGHIZISTAN": "Asie",
    "(MAROC)": "Afrique",
    "(PORTUGAL)": "Europe",
    "(TUNISIE)": "Afrique",
    "(ESPAGNE)": "Europe",
    "( ESPAGNE )": "Europe",
    "ISLANDE": "Europe",
    "SAO TOME-ET-PRINCIPE": "Afrique",
    "BALEARES": "Europe",
    "PRESIDES": "Afrique",
    "QATAR": "Asie",
    "GRENADE": "Amérique",
    "BAHREIN": "Asie",
    "ANTIGUA-ET-BARBUDA": "Amérique",
    "FIDJI": "Océanie",
    "SAINT-CHRISTOPHE-ET-NIEVES": "Amérique",
    "BARBADE": "Amérique",
    "HONDURAS": "Amérique",
    "NICARAGUA": "Amérique",
    "AFRIQUE": "Afrique",
    "VENEZUELA": "Amérique",
    "MACEDOINE": "Europe",
    "MACEDOINE DU NORD": "Europe",
    "EX-REPUBLIQUE YOUGOSLAVE DE MA": "Europe",
    "ZANZIBAR": "Afrique",
    "PROVINCES ESPAGNOLES D'AFRIQUE": "Afrique",
}


def _continent_lookup_sql() -> str:
    values = ", ".join(
        "('{}', '{}')".format(country.replace("'", "''"), continent)
        for country, continent in COUNTRY_TO_CONTINENT.items()
    )
    return f"(SELECT * FROM (VALUES {values}) AS t(pays, continent))"


def _strip_accents(value: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)
    ).upper()


def load_country_names(path) -> dict:
    """Lit le référentiel INSEE des codes pays (COG) : code "99xxx" -> libellé. Le fichier
    liste l'historique des appellations successives pour un même code (ex. "URSS" puis
    "Russie") ; on ne garde que le dernier libellé rencontré, le plus récent."""
    names = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            names[row["COG"].strip()] = row["LIBCOG"].strip()
    return names


def _country_code_lookup_sql(names: dict) -> str:
    values = ", ".join(
        "('{}', '{}')".format(code, name.replace("'", "''")) for code, name in names.items()
    )
    return f"(SELECT * FROM (VALUES {values}) AS t(code, pays))"


def _death_country_sql(code_column: str, names: dict) -> str:
    """Pays de décès : "FRANCE" pour un code de département/DOM/TOM français, sinon le
    libellé du pays étranger déduit du code "99xxx" via le référentiel INSEE des codes
    pays. Aucune valeur pour un code manifestement ni français ni un code pays connu."""
    lookup = _country_code_lookup_sql(names)
    return f"""
        CASE
            WHEN "{code_column}" IS NULL OR TRIM("{code_column}") = '' THEN NULL
            WHEN substr("{code_column}", 1, 2) != '99' THEN 'FRANCE'
            ELSE (SELECT pays FROM {lookup} WHERE code = "{code_column}")
        END
    """


# Continent du décès, déduit du seul code disponible ("code_insee_deces") faute de champ
# "pays_deces" : métropole + Corse -> Europe, DOM (971-976) -> continent géographique réel,
# décès à l'étranger ("99xxx") -> continent du pays déduit de "dd_pays" (même référentiel
# pays -> continent que pour la naissance), code absent ou pays non reconnu -> NULL.
DOM_CONTINENT = {
    "971": "Amérique",  # Guadeloupe
    "972": "Amérique",  # Martinique
    "973": "Amérique",  # Guyane
    "974": "Afrique",  # Réunion
    "975": "Amérique",  # Saint-Pierre-et-Miquelon
    "976": "Afrique",  # Mayotte
}


def _dom_cases_sql(code_column: str) -> str:
    """Cas DOM (971-976) uniquement, sans repli — à préfixer à un CASE plus large."""
    return " ".join(
        f"WHEN substr(\"{code_column}\", 1, 3) = '{code}' THEN '{continent}'"
        for code, continent in DOM_CONTINENT.items()
    )


def _abroad_code_to_continent(names: dict) -> dict:
    """code pays "99xxx" -> continent, en faisant correspondre le libellé du référentiel
    pays (accentué, ex. "Suède") au libellé utilisé dans COUNTRY_TO_CONTINENT (majuscules
    sans accent, ex. "SUEDE") via normalisation. Les codes dont le pays n'est pas reconnu
    dans COUNTRY_TO_CONTINENT sont simplement absents du résultat (repli sur NULL)."""
    normalized_continents = {_strip_accents(k): v for k, v in COUNTRY_TO_CONTINENT.items()}
    result = {}
    for code, country_name in names.items():
        continent = normalized_continents.get(_strip_accents(country_name))
        if continent:
            result[code] = continent
    return result


def _dept_continent_sql(code_column: str, names: dict) -> str:
    """Continent déduit du département pour la métropole/Corse/DOM (utilisé pour le décès,
    faute de "pays_deces"), et du pays (via le référentiel INSEE des codes pays, cf.
    "dd_pays") pour les décès à l'étranger ("99xxx"). NULL si rien de tout cela ne
    s'applique (code absent, ou pays étranger non reconnu dans COUNTRY_TO_CONTINENT)."""
    abroad_continents = _abroad_code_to_continent(names)
    abroad_cases = " ".join(
        f"WHEN \"{code_column}\" = '{code}' THEN '{continent}'"
        for code, continent in abroad_continents.items()
    )
    return f"""
        CASE
            WHEN substr("{code_column}", 1, 2) IN ('2A', '2B') THEN 'Europe'
            {_dom_cases_sql(code_column)}
            WHEN substr("{code_column}", 1, 2) BETWEEN '01' AND '95' THEN 'Europe'
            {abroad_cases}
            ELSE NULL
        END
    """


def _birth_continent_sql(dept_column: str, country_column: str) -> str:
    """Continent de naissance : priorité au département quand il désigne un DOM (le libellé
    "pays_naissance" y est souvent le générique "FRANCE OU ANCIENS TERRITOIRES FRANÇAIS",
    ce qui donnerait à tort "Europe" pour une naissance en Martinique ou à la Réunion) ;
    sinon déduit du libellé du pays via COUNTRY_TO_CONTINENT."""
    lookup = _continent_lookup_sql()
    return f"""
        CASE
            {_dom_cases_sql(dept_column)}
            ELSE (SELECT continent FROM {lookup} WHERE pays = "{country_column}")
        END
    """


@register_step
class AddGeoColumnsStepHandler(BaseStepHandler):
    slug = "add_geo_columns"
    category = "administration"
    label = "Ajouter les colonnes géographiques (département, code ISO, continent)"
    description = (
        "Reconstruit la table pour ajouter, après \"commune_naissance\" : \"db_code_dept\" "
        "(VARCHAR, 2 premiers caractères de \"code_insee_naissance\" — \"97\" pour tous les "
        "DOM, \"99\" pour tous les pays étrangers, non détaillé) et \"db_dept_isocode_3166\" "
        "(ex. \"FR-30\", pour cartes choroplèthes). Après \"pays_naissance\" : \"db_continent\" "
        "(déduit du département pour les 6 DOM — le libellé \"pays_naissance\" y est souvent "
        "le générique \"France\", ce qui donnerait à tort \"Europe\" pour une naissance en "
        "Martinique ou à la Réunion —, sinon déduit du libellé du pays, ~99,99 % de "
        "couverture au total, NULL pour les libellés trop rares ou ambigus). Symétriquement "
        "après \"code_insee_deces\" (aucun champ \"pays_deces\" n'existe) : \"dd_pays\" "
        "(\"FRANCE\" pour un département/DOM/TOM français, sinon le libellé du pays "
        "étranger déduit du code \"99xxx\" via le référentiel INSEE des codes pays "
        "DATA/REFERENTIEL/pays.csv), puis \"dd_code_dept\"/\"dd_dept_isocode_3166\", et "
        "\"dd_continent\" (Europe pour métropole/Corse, continent réel pour les 6 DOM, "
        "continent du pays déduit de \"dd_pays\" pour les décès à l'étranger, NULL si le "
        "pays n'est pas reconnu ou le code absent). Ré-exécutable sans risque."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        from django.conf import settings

        table = self._table_name()
        row_count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        if not settings.COUNTRY_CODE_TABLE_PATH.exists():
            raise FileNotFoundError(
                f"Référentiel des codes pays introuvable : {settings.COUNTRY_CODE_TABLE_PATH}"
            )
        country_names = load_country_names(settings.COUNTRY_CODE_TABLE_PATH)

        rebuild_table_with_columns(
            con,
            table,
            [
                (
                    "commune_naissance",
                    [
                        ("db_code_dept", 'substr("code_insee_naissance", 1, 2)'),
                        ("db_dept_isocode_3166", "'FR-' || substr(\"code_insee_naissance\", 1, 2)"),
                    ],
                ),
                (
                    "pays_naissance",
                    [
                        (
                            "db_continent",
                            _birth_continent_sql("code_insee_naissance", "pays_naissance"),
                        ),
                    ],
                ),
                (
                    "code_insee_deces",
                    [
                        ("dd_pays", _death_country_sql("code_insee_deces", country_names)),
                        ("dd_code_dept", 'substr("code_insee_deces", 1, 2)'),
                        ("dd_dept_isocode_3166", "'FR-' || substr(\"code_insee_deces\", 1, 2)"),
                        ("dd_continent", _dept_continent_sql("code_insee_deces", country_names)),
                    ],
                ),
            ],
        )

        count_str = f"{row_count:,}".replace(",", " ")
        return (
            f"Colonnes géographiques (département, pays de décès, code ISO 3166-2, "
            f"continent) calculées sur {count_str} ligne(s), pour la naissance et le décès."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
