from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from core import duckdb_utils
from logs.services import log_action

from . import queries
from .forms import ExportForm

EXPORT_DIRS = {
    "csv": settings.EXPORT_CSV_DIR,
    "parquet": settings.EXPORT_PARQUET_DIR,
}
FORMAT_SUFFIXES = {
    "csv": ".csv",
    "parquet": ".parquet",
}


@login_required(login_url="login")
def export_home(request):
    with duckdb_utils.read_connection() as con:
        if con is None:
            messages.error(request, "Aucune donnée disponible : effectuez d'abord un import.")
            return redirect("imports:import_home")

        year_choices = [(str(y), str(y)) for y in queries.get_available_years(con)]

        if request.method == "POST":
            form = ExportForm(request.POST, year_choices=year_choices)
            if form.is_valid():
                filter_year = form.cleaned_data["filter_year"]
                year = int(form.cleaned_data["year"]) if form.cleaned_data.get("year") else None
                where_sql, params = queries.build_where(
                    filter_year=filter_year,
                    year=year,
                    filter_missing_name=form.cleaned_data["filter_missing_name"],
                )
                fmt = form.cleaned_data["export_format"]
                row_count = queries.get_export_count(con, where_sql, params)

                if row_count == 0:
                    messages.warning(request, "Aucune ligne ne correspond aux filtres sélectionnés.")
                else:
                    annee_label = str(year) if filter_year else "TOUTES"
                    horodatage = timezone.localdate().strftime("%Y%m%d")
                    filename = f"deces_{annee_label}_{horodatage}{FORMAT_SUFFIXES[fmt]}"
                    dest_dir = EXPORT_DIRS[fmt]
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest_path = dest_dir / filename

                    try:
                        queries.export_to_file(con, where_sql, params, str(dest_path), fmt)
                    except Exception as exc:
                        messages.error(request, f"Échec de l'export : {exc}")
                        log_action("export", f"Échec export {fmt} « {filename} » : {exc}", user=request.user)
                    else:
                        messages.success(
                            request,
                            f"Export réussi : {row_count:,} ligne(s) écrite(s) dans {dest_path}".replace(",", " "),
                        )
                        log_action(
                            "export",
                            f"Export {fmt} réussi : « {filename} » — {row_count:,} ligne(s).".replace(",", " "),
                            user=request.user,
                        )
                        return redirect("export:export_home")
        else:
            form = ExportForm(year_choices=year_choices)

    return render(request, "export/export_home.html", {"form": form})


CSV_VIEW_PAGE_SIZE = 100


def _resolve_csv(filename: str):
    """Chemin d'un CSV du dossier d'export, ou Http404 : seul un nom de fichier simple
    (pas de sous-dossier, pas de "..") situé directement dans EXPORT_CSV_DIR est servi."""
    from django.http import Http404

    base = settings.EXPORT_CSV_DIR.resolve()
    path = (base / filename).resolve()
    if path.parent != base or path.suffix.lower() != ".csv" or not path.is_file():
        raise Http404("Fichier d'export introuvable.")
    return path


@login_required(login_url="login")
def csv_view(request, filename):
    """Visualisation paginée d'un CSV exporté (séparateur ';'), lu par DuckDB sans charger
    tout le fichier."""
    import duckdb

    path = _resolve_csv(filename)
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1

    source = "read_csv(?, delim=';', header=true, all_varchar=true)"
    con = duckdb.connect()
    try:
        total = con.execute(f"SELECT COUNT(*) FROM {source}", [str(path)]).fetchone()[0]
        total_pages = max(1, -(-total // CSV_VIEW_PAGE_SIZE))
        page = min(page, total_pages)
        cur = con.execute(
            f"SELECT * FROM {source} LIMIT {CSV_VIEW_PAGE_SIZE} OFFSET {(page - 1) * CSV_VIEW_PAGE_SIZE}",
            [str(path)],
        )
        columns = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        con.close()

    stat = path.stat()
    context = {
        "filename": path.name,
        "file_path": str(path),
        "file_size_mb": stat.st_size / 1_048_576,
        "modified_at": timezone.datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone()),
        "columns": columns,
        "rows": rows,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "first_row": (page - 1) * CSV_VIEW_PAGE_SIZE + 1 if total else 0,
        "last_row": min(page * CSV_VIEW_PAGE_SIZE, total),
        "back_url": request.GET.get("back", ""),
    }
    return render(request, "export/csv_view.html", context)


@login_required(login_url="login")
def csv_download(request, filename):
    from django.http import FileResponse

    path = _resolve_csv(filename)
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name, content_type="text/csv")


LOCAL_ADDRESSES = {"127.0.0.1", "::1"}


def _open_with_default_app(path) -> None:
    """Ouvre le fichier avec le logiciel associé à son extension sur la machine qui fait
    tourner le serveur (ex. LibreOffice Calc pour .csv), comme un double-clic."""
    import os
    import platform
    import subprocess

    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))  # noqa: S606
        return
    command = ["open", str(path)] if system == "Darwin" else ["xdg-open", str(path)]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # le logiciel survit à un redémarrage du serveur
    )


@login_required(login_url="login")
def csv_open(request, filename):
    """Lance le fichier dans le logiciel associé du PC. Réservé aux requêtes locales : le
    serveur tourne sur le poste de l'utilisateur, un navigateur distant ne doit pas pouvoir
    ouvrir des fichiers sur cette machine."""
    from django.utils.http import url_has_allowed_host_and_scheme

    if request.method != "POST":
        return redirect("export:csv_view", filename=filename)

    path = _resolve_csv(filename)
    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = ""

    if request.META.get("REMOTE_ADDR") not in LOCAL_ADDRESSES:
        messages.error(
            request,
            "Ouverture dans un logiciel impossible depuis un autre poste : utilisez "
            "« Télécharger ».",
        )
    else:
        try:
            _open_with_default_app(path)
        except Exception as exc:
            messages.error(request, f"Impossible d'ouvrir le fichier : {exc}")
        else:
            messages.success(request, f"Ouverture de {path.name} dans le logiciel associé…")

    return redirect(next_url or "export:csv_view", **({} if next_url else {"filename": filename}))
