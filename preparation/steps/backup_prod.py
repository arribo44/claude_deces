import shutil

from django import forms
from django.conf import settings
from django.utils import timezone

from ..registry import BaseStepHandler, register_step


@register_step
class BackupProdStepHandler(BaseStepHandler):
    slug = "backup_prod"
    category = "administration"
    label = "Sauvegarder la base de PROD"
    description = (
        "Copie DATA/DUCKDB/1_FINALE/deces.db à côté de l'original, avec la date dans le nom "
        "(deces.db.backup_auto_AAAAMMJJ_HHMMSS). À jouer juste avant la copie en PROD. Les "
        "anciennes sauvegardes ne sont jamais supprimées : pensez à faire le ménage."
    )

    def build_form(self, con, data=None, initial=None):
        class ConfirmForm(forms.Form):
            pass

        return ConfirmForm(data=data, initial=initial)

    def clean_config(self, con, form):
        return {}

    def apply(self, con, config: dict, run_id: str = "") -> str:
        source = settings.DUCKDB_FINALE_PATH
        if not source.exists():
            return "Aucune base de PROD à sauvegarder (première mise en PROD)."

        size = source.stat().st_size
        if shutil.disk_usage(source.parent).free < 3 * size:
            raise RuntimeError(
                "Espace disque insuffisant pour sauvegarder puis reconstruire la PROD "
                f"(base actuelle : {size / 1e9:.1f} Go)."
            )

        stamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
        target = source.with_name(f"{source.name}.backup_auto_{stamp}")
        partial = target.with_name(target.name + ".partiel")
        shutil.copy2(source, partial)
        wal = source.with_name(source.name + ".wal")
        if wal.exists():
            shutil.copy2(wal, target.with_name(target.name + ".wal"))
        partial.rename(target)
        return f"PROD sauvegardée dans {target.name} ({size / 1e9:.1f} Go)."
