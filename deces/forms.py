from django import forms

from .communes import codes_pour, normaliser


class RechercheForm(forms.Form):
    nom = forms.CharField(required=False, max_length=80, label="Nom de naissance")
    prenom = forms.CharField(required=False, max_length=80, label="Prénom(s)")
    commune = forms.CharField(required=False, max_length=100, label="Commune")
    lieu = forms.ChoiceField(
        required=False,
        label="Lieu de",
        choices=[("", "Naissance ou décès"), ("naissance", "Naissance"), ("deces", "Décès")],
    )
    ne_de = forms.IntegerField(required=False, min_value=1800, max_value=2100, label="Né(e) de")
    ne_a = forms.IntegerField(required=False, min_value=1800, max_value=2100, label="à")
    mort_de = forms.IntegerField(required=False, min_value=1900, max_value=2100, label="Décédé(e) de")
    mort_a = forms.IntegerField(required=False, min_value=1900, max_value=2100, label="à")
    sexe = forms.ChoiceField(
        required=False, label="Sexe", choices=[("", "Tous"), ("F", "Femme"), ("M", "Homme")]
    )

    PLACEHOLDERS = {
        "nom": "DUPONT, ou DUP* pour « commence par »",
        "prenom": "MARIE LOUISE",
        "commune": "Saint-Denis (93)",
        "ne_de": "année",
        "ne_a": "année",
        "mort_de": "année",
        "mort_a": "année",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs.update({"class": "form-control form-control-sm"})
            if name in self.PLACEHOLDERS:
                field.widget.attrs["placeholder"] = self.PLACEHOLDERS[name]
        self.fields["commune"].widget.attrs.update({"list": "liste-communes", "autocomplete": "off"})

    def clean_nom(self):
        nom = normaliser(self.cleaned_data["nom"])
        if nom.endswith("*") and len(nom.rstrip("*")) < 2:
            raise forms.ValidationError("Saisissez au moins 2 lettres avant l'étoile.")
        return nom

    def clean_prenom(self):
        return normaliser(self.cleaned_data["prenom"].replace(",", " "))

    def clean(self):
        data = super().clean()
        data["prenoms"] = (data.get("prenom") or "").split()
        data["codes"] = []
        if data.get("commune"):
            data["codes"] = codes_pour(data["commune"])
            if not data["codes"]:
                self.add_error("commune", "Commune inconnue : choisissez-la dans la liste proposée.")
        for debut, fin in (("ne_de", "ne_a"), ("mort_de", "mort_a")):
            if data.get(debut) and data.get(fin) and data[debut] > data[fin]:
                self.add_error(fin, "L'année de fin précède l'année de début.")
        if not self.errors and not (data.get("nom") or data["prenoms"] or data["codes"]):
            raise forms.ValidationError("Indiquez au moins un nom, un prénom ou une commune.")
        return data
