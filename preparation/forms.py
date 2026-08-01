from django import forms


class StepMetaForm(forms.Form):
    name = forms.CharField(
        label="Nom de l'étape", max_length=255, widget=forms.TextInput(attrs={"class": "form-control"})
    )
    order = forms.IntegerField(
        label="Ordre", min_value=0, widget=forms.NumberInput(attrs={"class": "form-control"})
    )
    is_active = forms.BooleanField(
        label="Active", required=False, initial=True, widget=forms.CheckboxInput(attrs={"class": "form-check-input"})
    )
