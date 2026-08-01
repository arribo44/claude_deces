from django.contrib import admin

from .models import PreparationStep, PreparationStepRun


class PreparationStepRunInline(admin.TabularInline):
    model = PreparationStepRun
    extra = 0
    readonly_fields = [f.name for f in PreparationStepRun._meta.fields if f.name != "id"]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(PreparationStep)
class PreparationStepAdmin(admin.ModelAdmin):
    list_display = ("order", "name", "step_type", "is_active", "last_status", "last_run_at")
    list_filter = ("step_type", "is_active", "last_status")
    inlines = [PreparationStepRunInline]


@admin.register(PreparationStepRun)
class PreparationStepRunAdmin(admin.ModelAdmin):
    list_display = ("step", "status", "started_at", "duration_seconds")
    list_filter = ("status",)

    def has_add_permission(self, request):
        return False
