def log_action(category: str, label: str, user=None, run_id: str = ""):
    """Enregistre une entrée dans le journal des actions du back office. `category` doit
    correspondre à l'une des valeurs de ActionLog.CATEGORY_CHOICES (import, export,
    preparation, batch, diagnostic). `run_id`, s'il est fourni, relie cette entrée au détail
    avant/après enregistré dans core.duckdb_utils.AUDIT_TABLE_NAME pour cette exécution."""
    from .models import ActionLog

    ActionLog.objects.create(category=category, label=label, triggered_by=user, run_id=run_id)
