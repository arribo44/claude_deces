"""Fragments SQL partagés entre les étapes de préparation qui complètent des dates
partiellement inconnues (voir random_death_date.py, random_day.py)."""

# Nombre de jours du mois `mo` pour l'année `yr` (colonnes attendues dans la requête
# appelante). Bissextile : divisible par 4, sauf les siècles non divisibles par 400.
DAYS_IN_MONTH_SQL = """
    CASE mo
        WHEN 2 THEN CASE
            WHEN (yr % 4 = 0 AND yr % 100 != 0) OR yr % 400 = 0 THEN 29
            ELSE 28
        END
        WHEN 4 THEN 30
        WHEN 6 THEN 30
        WHEN 9 THEN 30
        WHEN 11 THEN 30
        ELSE 31
    END
"""

# Dernier jour valide de février pour l'année `yr` (colonne attendue dans la requête
# appelante). Utilisé pour corriger tout jour de février excédant cette borne (29 sur une
# année non bissextile, 30, ou toute autre valeur aberrante), pas seulement le cas "29".
FEB_MAX_DAY_SQL = """
    CASE WHEN (yr % 4 = 0 AND yr % 100 != 0) OR yr % 400 = 0 THEN 29 ELSE 28 END
"""

# Liste des mois compatibles avec le jour `da` (et l'année `yr`, pour février) : jour 31 ->
# seuls les mois de 31 jours ; jour 30 -> tous sauf février ; jour 29 -> tous sauf février
# une année non bissextile ; jour <= 28 -> les 12 mois conviennent.
VALID_MONTHS_FOR_DAY_SQL = """
    CASE
        WHEN da = 31 THEN [1, 3, 5, 7, 8, 10, 12]
        WHEN da = 30 THEN [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        WHEN da = 29 THEN CASE
            WHEN (yr % 4 = 0 AND yr % 100 != 0) OR yr % 400 = 0
            THEN [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
            ELSE [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        END
        ELSE [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    END
"""
