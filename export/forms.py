from django import forms


class ExportForm(forms.Form):
    FORMAT_CHOICES = [
        ("csv", "CSV"),
        ("parquet", "Parquet"),
    ]

    export_format = forms.ChoiceField(
        choices=FORMAT_CHOICES,
        widget=forms.RadioSelect,
        initial="csv",
        label="Format d'export",
    )
    filter_year = forms.BooleanField(
        required=False,
        label="Filtrer par année (fichier d'origine)",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    year = forms.ChoiceField(
        required=False,
        label="Année",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    filter_missing_name = forms.BooleanField(
        required=False,
        label="Nom ou prénom manquant (vide ou null)",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, year_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["year"].choices = year_choices or []

    def clean(self):
        cleaned = super().clean()
        filter_year = cleaned.get("filter_year")
        filter_missing_name = cleaned.get("filter_missing_name")

        if not filter_year and not filter_missing_name:
            raise forms.ValidationError("Cochez au moins un filtre à exporter.")

        if filter_year and not cleaned.get("year"):
            self.add_error("year", "Choisissez une année.")

        return cleaned
