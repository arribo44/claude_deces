from django.contrib import admin

from .models import PrenomDecision, PrenomDecisionLigne


@admin.register(PrenomDecision)
class PrenomDecisionAdmin(admin.ModelAdmin):
    list_display = ("sexe", "prenom", "decision", "correction", "confiance", "decided_by", "decided_at")
    list_filter = ("decision", "sexe")
    search_fields = ("prenom", "correction")


@admin.register(PrenomDecisionLigne)
class PrenomDecisionLigneAdmin(admin.ModelAdmin):
    list_display = ("id_hash", "sexe", "prenom", "decision", "correction", "decided_by", "decided_at")
    list_filter = ("decision", "sexe")
    search_fields = ("prenom", "id_hash")
