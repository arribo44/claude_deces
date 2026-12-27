import json
import unicodedata

from django import forms
from nameparser import HumanName
from nameparser.config import CONSTANTS

from core.duckdb_utils import AUDIT_TABLE_NAME, ensure_audit_table, ensure_updated_column, get_columns

from ..registry import BaseStepHandler, register_step

# nameparser reconnaît nativement "da"/"de"/"do"/"dos" comme préfixes de nom de famille
# composé, mais pas "das" (féminin pluriel, ex. "das Dores", "das Tores") : sans cet ajout,
# HumanName("MARIA DAS DORES").last ne renvoie que "DORES", jamais associé à la particule
# configurée "das Dores", et l'enregistrement est silencieusement ignoré par apply().
CONSTANTS.prefixes.add("das")

# Particules de nom de famille portugaises fréquemment laissées dans "prenoms" quand "nom"
# est vide (le champ "prenoms" de cette base stocke les prénoms/particules sous forme de
# tokens séparés par des virgules, ex. "IZILDA, DA, CONCEICAO"). Détectées via nameparser
# (HumanName.last), qui reconnaît nativement "de", "da", "dos", "do" comme conjonctions de
# noms de famille composés une fois les tokens rejoints par des espaces.
#
# Liste par défaut, utilisée tant que l'étape n'a pas été reconfigurée depuis le back office
# (voir build_form/clean_config ci-dessous : chaque instance de l'étape peut avoir sa propre
# liste, stockée dans PreparationStep.config["particles"]).
DEFAULT_TARGET_PARTICLES = [
    "da Conceição",
    "de Jesus",
    "da Soledade",
    "dos Prazeres",
    "da Graça",
    "dos Santos",
    "da Cruz",
    "do Carmo",
    "da Assunção",
]


def _strip_accents(value: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)
    ).upper()


@register_step
class FixMissingNameParticleStepHandler(BaseStepHandler):
    slug = "fix_missing_name_particle"
    category = "nom_prenom"
    label = "Déplacer les particules de nom de famille portugaises (prénoms → nom)"
    description = (
        "Pour les enregistrements dont \"nom\" est vide et dont \"prenoms\" se termine par "
        "une particule de nom de famille configurée ci-dessous, détectée via la bibliothèque "
        "nameparser, retire cette particule de \"prenoms\" et la place dans \"nom\" en "
        "majuscules (ex. \"DOS PRAZERES\")."
    )

    def build_form(self, con, data=None, initial=None):
        particles = (initial or {}).get("particles") or DEFAULT_TARGET_PARTICLES

        class ParticlesForm(forms.Form):
            particles = forms.CharField(
                label="Particules de nom de famille (une par ligne)",
                widget=forms.Textarea(attrs={"class": "form-control", "rows": 12}),
                help_text=(
                    "Une particule par ligne, ex. \"da Conceição\". Insensible à la casse et "
                    "aux accents. Ajoutez ou retirez des lignes selon les cas rencontrés."
                ),
            )

            def clean_particles(self):
                lines = [line.strip() for line in self.cleaned_data["particles"].splitlines()]
                cleaned = [line for line in lines if line]
                if not cleaned:
                    raise forms.ValidationError("Au moins une particule doit être renseignée.")
                return cleaned

        return ParticlesForm(data=data, initial={"particles": "\n".join(particles)})

    def clean_config(self, con, form):
        return {"particles": form.cleaned_data["particles"]}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        table = self._table_name()
        particles = config.get("particles") or DEFAULT_TARGET_PARTICLES
        target_particles_norm = {_strip_accents(p) for p in particles}
        has_hash = "Id_HASH" in get_columns(con, table)
        hash_select = ', "Id_HASH"' if has_hash else ""

        rows = con.execute(
            f"""
            SELECT rowid, "nom", "prenoms"{hash_select} FROM {table}
            WHERE ("nom" IS NULL OR TRIM("nom") = '')
              AND "prenoms" IS NOT NULL AND TRIM("prenoms") != ''
            """
        ).fetchall()

        updates = []
        for row in rows:
            rid, old_nom, prenoms = row[0], row[1], row[2]
            id_hash = row[3] if has_hash else None

            tokens = [t.strip() for t in prenoms.split(",")]
            if len(tokens) < 2:
                continue

            last = HumanName(prenoms.replace(",", " ")).last.strip()
            if _strip_accents(last) not in target_particles_norm:
                continue

            n_words = len(last.split())
            if not (0 < n_words <= len(tokens)):
                continue

            remaining, particle_tokens = tokens[:-n_words], tokens[-n_words:]
            new_prenoms, new_nom = ", ".join(remaining), " ".join(particle_tokens)
            updates.append((rid, id_hash, old_nom, prenoms, new_nom, new_prenoms))

        if not updates:
            return (
                "Aucune particule de nom de famille portugaise trouvée dans \"prenoms\" pour "
                "un enregistrement avec \"nom\" vide."
            )

        ensure_updated_column(con, table)

        # Chaque ligne est déjà identifiée individuellement (pas de clause WHERE unique
        # commune) : le journal avant/après est écrit directement ici plutôt que via
        # core.duckdb_utils.audit_step (prévu pour un UPDATE ... WHERE condition unique).
        ensure_audit_table(con)
        next_id = con.execute(f"SELECT COALESCE(MAX(id), 0) FROM {AUDIT_TABLE_NAME}").fetchone()[0]
        audit_rows = [
            (
                next_id + i,
                run_id,
                id_hash,
                rid,
                json.dumps({"nom": old_nom, "prenoms": old_prenoms}),
                json.dumps({"nom": new_nom, "prenoms": new_prenoms}),
                self.label,
            )
            for i, (rid, id_hash, old_nom, old_prenoms, new_nom, new_prenoms) in enumerate(updates, start=1)
        ]
        con.executemany(
            f"""
            INSERT INTO {AUDIT_TABLE_NAME}
                (id, run_id, id_hash, row_identifier, data_before, data_after, step_name, modified_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, current_timestamp)
            """,
            audit_rows,
        )

        con.executemany(
            f'UPDATE {table} SET "prenoms" = ?, "nom" = ?, "Updated" = TRUE WHERE rowid = ?',
            [(new_prenoms, new_nom, rid) for rid, _id_hash, _old_nom, _old_prenoms, new_nom, new_prenoms in updates],
        )

        return (
            f'{len(updates)} enregistrement(s) : particule de nom de famille déplacée de '
            '"prenoms" vers "nom" (ex. "DOS PRAZERES").'
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
