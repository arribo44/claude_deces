import csv
import re
from functools import lru_cache

from django import forms
from django.conf import settings

from deces.communes import codes_pour, libelle, normaliser

MAX_PRENOMS = 4
ANNEE_MIN = 1840
# Première année par défaut : le fichier des décès commence en 1970, et très peu de personnes
# nées avant 1890 y figurent.
DEBUT = {"DB": 1890, "DD": 1970}


@lru_cache(maxsize=1)
def departements() -> dict:
    """{code: libellé} des départements et collectivités d'outre-mer actuels, et de l'étranger."""
    noms = {}
    for fichier, colonne in (("v_departement_2025.csv", "DEP"), ("v_comer_2025.csv", "COMER")):
        with open(settings.COG_DIR / fichier, encoding="utf-8") as f:
            noms.update({r[colonne]: r["LIBELLE"] for r in csv.DictReader(f)})
    for inhabite in ("981", "984", "989"):
        noms.pop(inhabite, None)
    noms = {code: f"{nom} ({code})" for code, nom in sorted(noms.items())}
    return {**noms, "99": "Étranger"}


class PalmaresForm(forms.Form):
    evt = forms.ChoiceField(required=False, label="Événement", choices=[("DB", "Naissances"), ("DD", "Décès")])
    level = forms.ChoiceField(
        required=False, label="Rang", choices=[("P", "Premier prénom"), ("S", "Prénoms suivants"), ("T", "Tous")]
    )
    dept = forms.ChoiceField(
        required=False, label="Département", choices=lambda: [("", "Tous"), *departements().items()]
    )
    commune = forms.CharField(required=False, max_length=100, label="ou commune")
    de = forms.IntegerField(required=False, label="De")
    a = forms.IntegerField(required=False, label="à")

    def __init__(self, *args, derniere_annee, avec_lieux=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.derniere_annee = derniere_annee
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control form-control-sm"
        self.fields["commune"].widget.attrs.update(
            {"placeholder": "Saint-Denis (93)", "list": "liste-communes", "autocomplete": "off"}
        )
        if not avec_lieux:
            del self.fields["dept"], self.fields["commune"]
        for name in ("de", "a"):
            self.fields[name].widget.attrs.update({"min": ANNEE_MIN, "max": derniere_annee, "placeholder": "année"})

    def clean(self):
        data = super().clean()
        # "commune" devient le libellé exact, "code" son code ; elle l'emporte sur le département.
        data["code"] = None
        if data.get("commune"):
            codes = codes_pour(data["commune"])
            if len(codes) == 1:
                data.update(code=codes[0], commune=libelle(codes[0]), dept="")
            elif codes:
                noms = ", ".join(libelle(c) for c in codes[:8])
                self.add_error("commune", f"Plusieurs communes portent ce nom, précisez : {noms}.")
            else:
                self.add_error("commune", "Commune inconnue : choisissez-la dans la liste proposée.")
        data["lieu"] = data.get("commune") or departements().get(data.get("dept"), "")
        data["evt"] = data.get("evt") or "DB"
        data["level"] = data.get("level") or "P"
        for name, defaut in (("de", DEBUT[data["evt"]]), ("a", self.derniere_annee)):
            if name in self.errors:
                continue
            if data.get(name) is None:
                data[name] = defaut
            elif not ANNEE_MIN <= data[name] <= self.derniere_annee:
                self.add_error(name, f"Entre {ANNEE_MIN} et {self.derniere_annee}.")
        if not self.errors and data["de"] > data["a"]:
            self.add_error("a", "L'année de fin précède l'année de début.")
        return data


class EvolutionForm(PalmaresForm):
    prenoms = forms.CharField(max_length=120, label=f"Prénom(s), {MAX_PRENOMS} au plus")
    sexe = forms.ChoiceField(required=False, label="Sexe", choices=[("", "Tous"), ("F", "Femmes"), ("M", "Hommes")])
    mesure = forms.ChoiceField(
        required=False, label="Courbe", choices=[("part", "Pour 1 000 personnes"), ("nombre", "Nombre")]
    )
    field_order = ["prenoms", "sexe", "evt", "level", "dept", "commune", "de", "a", "mesure"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prenoms"].widget.attrs["placeholder"] = "Germaine, Monique, Jean-Paul"

    def clean_prenoms(self):
        saisis = re.split(r"[,;]", self.cleaned_data["prenoms"])
        noms = list(dict.fromkeys(normaliser(p) for p in saisis if p.strip()))
        if not noms:
            raise forms.ValidationError("Saisissez un prénom.")
        if len(noms) > MAX_PRENOMS:
            raise forms.ValidationError(f"{MAX_PRENOMS} prénoms au plus.")
        return noms
