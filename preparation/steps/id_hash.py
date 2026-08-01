from django import forms

from core.duckdb_utils import ensure_updated_column

from ..registry import BaseStepHandler, register_step


@register_step
class IdHashStepHandler(BaseStepHandler):
    slug = "id_hash"
    category = "administration"
    label = "Créer colonnes ID_HASH et UPDATED"
    description = (
        "Ajoute une colonne contenant le hash MD5 de la concaténation des colonnes "
        "sélectionnées, et (ré)initialise la colonne \"Updated\" à FALSE pour tous les "
        "enregistrements — cette étape sert de point de référence : les étapes suivantes "
        "marqueront ensuite à TRUE les lignes qu'elles modifient effectivement."
    )

    def build_form(self, con, data=None, initial=None):
        columns = self.get_columns(con)
        choices = [(c, c) for c in columns]

        class IdHashForm(forms.Form):
            columns_selected = forms.MultipleChoiceField(
                choices=choices,
                widget=forms.CheckboxSelectMultiple,
                label="Colonnes à hasher",
            )
            target_column = forms.CharField(
                initial="Id_HASH",
                label="Nom de la colonne cible",
                max_length=100,
                widget=forms.TextInput(attrs={"class": "form-control"}),
            )

            def clean_target_column(self):
                value = self.cleaned_data["target_column"].strip()
                if not value.isidentifier():
                    raise forms.ValidationError(
                        "Le nom de colonne doit être un identifiant valide (lettres, chiffres, underscore)."
                    )
                return value

        return IdHashForm(data=data, initial=initial)

    def clean_config(self, con, form):
        valid_columns = set(self.get_columns(con))
        chosen = form.cleaned_data["columns_selected"]
        if not set(chosen).issubset(valid_columns):
            raise forms.ValidationError("Une ou plusieurs colonnes sélectionnées n'existent plus.")
        return {
            "columns": chosen,
            "target_column": form.cleaned_data["target_column"],
        }

    def apply(self, con, config: dict, run_id: str = "") -> str:
        columns = config["columns"]
        target_column = config["target_column"]

        if not columns:
            raise ValueError("Aucune colonne sélectionnée.")
        if not target_column.isidentifier():
            raise ValueError("Nom de colonne cible invalide.")

        valid_columns = set(self.get_columns(con))
        if not set(columns).issubset(valid_columns):
            raise ValueError("Une ou plusieurs colonnes sélectionnées n'existent plus dans la table.")

        table = self._table_name()
        col_exprs = ", ".join(f'coalesce("{c}"::VARCHAR, \'\')' for c in columns)

        con.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "{target_column}" VARCHAR')
        con.execute(f'UPDATE {table} SET "{target_column}" = md5(concat_ws(\'||\', {col_exprs}))')

        ensure_updated_column(con, table)
        con.execute(f'UPDATE {table} SET "Updated" = FALSE')

        row_count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        return (
            f"Colonnes \"{target_column}\" et \"Updated\" calculées sur {row_count} lignes "
            f"(\"{target_column}\" à partir de : {', '.join(columns)})."
        )

    @staticmethod
    def _table_name() -> str:
        from django.conf import settings

        return settings.DUCKDB_TABLE_NAME
