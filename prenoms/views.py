import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core import duckdb_utils
from preparation.steps.analyze_prenoms_typos import SUSPECT_LINES_TABLE, SUSPECTS_TABLE

from .models import PrenomDecision, PrenomDecisionLigne
from .sauvegarde import oublier
from .scoring import TYPE_LABELS

PAGE_SIZE = 25
GROUP_PAGE_SIZES = [10, 20, 50, 100]
DEFAULT_GROUP_PAGE_SIZE = 20
# Dans la vue groupée, une variante est pré-cochée (correction proposée) à partir de cette
# confiance ; en dessous, elle est présentée décochée et c'est à l'utilisateur de la cocher.
PRECHECK_MIN = 60
STATUTS = [
    ("a_valider", "À valider"),
    ("auto", "Corrigés d'office"),
    ("faible", "Non proposés"),
    ("accepte", "Acceptés"),
    ("refuse", "Refusés"),
    ("tous", "Tous"),
]
# Un prénom corrigé : lettres (accents compris), espaces, tirets, apostrophes.
CORRECTION_RE = re.compile(r"^[A-ZÀ-ÖØ-Þ' \-]+$")


def _statut(suspect, decision):
    if decision is not None:
        return decision.decision
    if suspect["confiance"] >= settings.PRENOMS_CONFIANCE_AUTO:
        return "auto"
    if suspect["confiance"] >= settings.PRENOMS_CONFIANCE_MIN:
        return "a_valider"
    return "faible"


def _load_suspects(con):
    tables = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
    if SUSPECTS_TABLE not in tables or SUSPECT_LINES_TABLE not in tables:
        return None
    cur = con.execute(
        f"SELECT sexe, prenom, suggestion, n_prenom, n_suggestion, type_faute, confiance, "
        f"n_autre_sexe FROM {SUSPECTS_TABLE}"
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _load_occurrences(con, page_suspects):
    """Lignes de "deces" contenant chacun des prénoms suspects de la page (au plus 3 par
    prénom : un suspect est rare par définition)."""
    if not page_suspects:
        return {}
    values = ", ".join("(?, ?)" for _ in page_suspects)
    params = [x for s in page_suspects for x in (s["sexe"], s["prenom"])]
    rows = con.execute(
        f"""
        WITH page(sexe, prenom) AS (VALUES {values})
        SELECT p.sexe, p.prenom, d."Id_HASH", d."nom", d."prenoms", d."date_naissance",
               d."date_deces", d."commune_naissance", d."fichier_origine"
        FROM page p
        JOIN {SUSPECT_LINES_TABLE} l
          ON l.sexe = p.sexe
         AND list_contains(list_transform(string_split(l.prenoms, ','), lambda x: TRIM(x)), p.prenom)
        JOIN {settings.DUCKDB_TABLE_NAME} d ON d."sexe" = l.sexe AND d."prenoms" = l.prenoms
        ORDER BY d."nom"
        """,
        params,
    ).fetchall()
    occurrences = {}
    for sexe, prenom, id_hash, nom, prenoms, dn, dd, commune, fichier in rows:
        occurrences.setdefault((sexe, prenom), []).append(
            {
                "id_hash": id_hash,
                "nom": nom,
                "prenoms": prenoms,
                "date_naissance": dn,
                "date_deces": dd,
                "commune_naissance": commune,
                "fichier": fichier,
            }
        )
    return occurrences


@login_required(login_url="login")
def validation_list(request):
    statut = request.GET.get("statut", "a_valider")
    if statut not in dict(STATUTS):
        statut = "a_valider"
    sexe = request.GET.get("sexe", "")
    type_faute = request.GET.get("type", "")
    q = request.GET.get("q", "").strip().upper()
    mode = request.GET.get("mode", "groupe")
    if mode not in ("groupe", "detail"):
        mode = "groupe"
    try:
        group_page_size = int(request.GET.get("taille", DEFAULT_GROUP_PAGE_SIZE))
    except ValueError:
        group_page_size = DEFAULT_GROUP_PAGE_SIZE
    if group_page_size not in GROUP_PAGE_SIZES:
        group_page_size = DEFAULT_GROUP_PAGE_SIZE

    context = {
        "mode": mode,
        "group_page_size": group_page_size,
        "group_page_sizes": GROUP_PAGE_SIZES,
        "precheck_min": PRECHECK_MIN,
        "statuts": STATUTS,
        "statut": statut,
        "sexe": sexe,
        "type_faute": type_faute,
        "q": q,
        "type_labels": TYPE_LABELS,
        "seuil_auto": settings.PRENOMS_CONFIANCE_AUTO,
        "seuil_min": settings.PRENOMS_CONFIANCE_MIN,
        "analysis_missing": False,
        "counts": {},
        "page_obj": None,
    }

    with duckdb_utils.read_connection() as con:
        suspects = _load_suspects(con) if con is not None else None
        if suspects is None:
            context["analysis_missing"] = True
            return render(request, "prenoms/validation_list.html", context)

        decisions = {(d.sexe, d.prenom): d for d in PrenomDecision.objects.all()}
        line_decisions = {}
        for d in PrenomDecisionLigne.objects.all():
            line_decisions[(d.id_hash, d.sexe, d.prenom)] = d

        for s in suspects:
            s["decision"] = decisions.get((s["sexe"], s["prenom"]))
            s["statut"] = _statut(s, s["decision"])
            s["key"] = f'{s["sexe"]}|{s["prenom"]}'
            s["type_label"] = TYPE_LABELS.get(s["type_faute"], s["type_faute"])
            s["correction"] = (
                s["decision"].correction if s["decision"] and s["decision"].correction
                else s["suggestion"]
            )

        counts = {key: 0 for key, _ in STATUTS}
        for s in suspects:
            counts[s["statut"]] += 1
        counts["tous"] = len(suspects)
        context["counts"] = counts

        selected = [
            s for s in suspects
            if (statut == "tous" or s["statut"] == statut)
            and (not sexe or s["sexe"] == sexe)
            and (not type_faute or s["type_faute"] == type_faute)
            and (not q or q in s["prenom"] or q in s["suggestion"])
        ]
        selected.sort(key=lambda s: (-s["confiance"], -s["n_suggestion"], s["prenom"]))

        if mode == "groupe":
            # Un groupe = toutes les variantes fautives d'un même prénom corrigé (même sexe).
            groups = {}
            for s in selected:
                groups.setdefault((s["sexe"], s["suggestion"]), []).append(s)
            group_list = [
                {
                    "key": f"{sexe}|{suggestion}",
                    "sexe": sexe,
                    "suggestion": suggestion,
                    "variants": variants,
                    "n_lignes": sum(v["n_prenom"] for v in variants),
                    "n_suggestion": variants[0]["n_suggestion"],
                }
                for (sexe, suggestion), variants in groups.items()
            ]
            group_list.sort(key=lambda g: (-len(g["variants"]), -g["n_suggestion"], g["suggestion"]))
            paginator = Paginator(group_list, group_page_size)
            page_obj = paginator.get_page(request.GET.get("page"))
            page_suspects = [v for g in page_obj.object_list for v in g["variants"]]
        else:
            paginator = Paginator(selected, PAGE_SIZE)
            page_obj = paginator.get_page(request.GET.get("page"))
            page_suspects = list(page_obj.object_list)

        occurrences = _load_occurrences(con, page_suspects)
        for s in page_suspects:
            s["occurrences"] = occurrences.get((s["sexe"], s["prenom"]), [])
            for occ in s["occurrences"]:
                occ["decision"] = line_decisions.get((occ["id_hash"], s["sexe"], s["prenom"]))
            # Pré-cochage (vue groupée) : décision existante si elle existe, sinon confiance.
            if s["decision"] is not None:
                s["prechecked"] = s["decision"].decision == "accepte"
            else:
                s["prechecked"] = s["confiance"] >= PRECHECK_MIN and not s["n_autre_sexe"]
            s["tooltip"] = "\n".join(
                f'{o["nom"]} — {o["prenoms"]} — né(e) le '
                f'{o["date_naissance"]:%d/%m/%Y}' if o["date_naissance"] else f'{o["nom"]} — {o["prenoms"]}'
                for o in s["occurrences"]
            )

    query = request.GET.copy()
    query.pop("page", None)
    context.update(
        {
            "page_obj": page_obj,
            "total_selected": len(selected),
            "total_groups": paginator.count if mode == "groupe" else None,
            "query_string": query.urlencode(),
            "current_url": request.get_full_path(),
        }
    )
    return render(request, "prenoms/validation_list.html", context)


def _clean_correction(value: str, fallback: str) -> str:
    value = (value or "").strip().upper()
    value = re.sub(r"\s+", " ", value)
    return value or fallback


@login_required(login_url="login")
@require_POST
def validation_decide(request):
    """Toutes les actions de la page passent par ce formulaire unique :
    - "accept::M|PRENOM" / "refuse::M|PRENOM" / "reset::M|PRENOM" : un prénom ;
    - "accept_sel" / "refuse_sel" : les prénoms cochés ;
    - "line_accept::HASH::M|PRENOM" / "line_refuse::..." / "line_reset::..." : une ligne."""
    action = request.POST.get("do", "")
    next_url = request.POST.get("next") or "prenoms:validation_list"

    def parse_key(key):
        sexe, _, prenom = key.partition("|")
        if sexe not in ("M", "F") or not prenom:
            return None
        return sexe, prenom

    def correction_for(key, suggestion):
        raw = request.POST.get(f"corr::{key}", "")
        value = _clean_correction(raw, suggestion)
        if not CORRECTION_RE.match(value):
            raise ValueError(f"Correction invalide pour {key.split('|', 1)[1]} : « {raw} ».")
        return value

    try:
        verb, _, rest = action.partition("::")
        if verb in ("accept", "refuse", "reset", "accept_sel", "refuse_sel"):
            keys = request.POST.getlist("sel") if verb.endswith("_sel") else [rest]
            if not keys:
                messages.warning(request, "Aucun prénom coché.")
                return redirect(next_url)
            decision = "accepte" if verb.startswith("accept") else "refuse"
            done = 0
            for key in keys:
                parsed = parse_key(key)
                if not parsed:
                    continue
                sexe, prenom = parsed
                if verb == "reset":
                    oublier(sexe, prenom)
                    PrenomDecision.objects.filter(sexe=sexe, prenom=prenom).delete()
                    done += 1
                    continue
                suggestion = request.POST.get(f"sugg::{key}", "")
                confiance = request.POST.get(f"conf::{key}") or None
                PrenomDecision.objects.update_or_create(
                    sexe=sexe,
                    prenom=prenom,
                    defaults={
                        "decision": decision,
                        "correction": correction_for(key, suggestion) if decision == "accepte" else "",
                        "suggestion": suggestion,
                        "confiance": int(confiance) if confiance else None,
                        "decided_by": request.user,
                    },
                )
                done += 1
            label = {"accepte": "acceptée(s)", "refuse": "refusée(s)"}[decision] if verb != "reset" else "remise(s) en attente"
            messages.success(request, f"{done} correction(s) {label}.")
        elif verb in ("group_accept", "group_split", "page_accept", "page_split"):
            # Vue groupée : chaque groupe envoie la liste de ses variantes ("all::<groupe>"),
            # les variantes cochées ("g::<groupe>") et sa correction ("gcorr::<groupe>").
            # *_accept : accepte les cochées ; *_split : accepte les cochées ET refuse les autres.
            group_keys = request.POST.getlist("groups") if verb.startswith("page_") else [rest]
            accepted = refused = 0
            for gkey in group_keys:
                sexe, _, suggestion = gkey.partition("|")
                if sexe not in ("M", "F") or not suggestion:
                    continue
                correction = _clean_correction(request.POST.get(f"gcorr::{gkey}", ""), suggestion)
                if not CORRECTION_RE.match(correction):
                    raise ValueError(f"Correction invalide pour le groupe {suggestion} : « {correction} ».")
                checked = set(request.POST.getlist(f"g::{gkey}"))
                for prenom in request.POST.getlist(f"all::{gkey}"):
                    vkey = f"{sexe}|{prenom}"
                    if prenom in checked:
                        decision = "accepte"
                    elif verb.endswith("_split"):
                        decision = "refuse"
                    else:
                        continue
                    confiance = request.POST.get(f"conf::{vkey}") or None
                    PrenomDecision.objects.update_or_create(
                        sexe=sexe,
                        prenom=prenom,
                        defaults={
                            "decision": decision,
                            "correction": correction if decision == "accepte" else "",
                            "suggestion": suggestion,
                            "confiance": int(confiance) if confiance else None,
                            "decided_by": request.user,
                        },
                    )
                    if decision == "accepte":
                        accepted += 1
                    else:
                        refused += 1
            if accepted or refused:
                messages.success(
                    request,
                    f"{accepted} variante(s) acceptée(s)"
                    + (f", {refused} refusée(s)" if refused else "")
                    + f" sur {len(group_keys)} prénom(s) corrigé(s).",
                )
            else:
                messages.warning(request, "Aucune variante cochée.")
        elif verb in ("line_accept", "line_refuse", "line_reset"):
            id_hash, _, key = rest.partition("::")
            parsed = parse_key(key)
            if not parsed or not id_hash:
                raise ValueError("Ligne inconnue.")
            sexe, prenom = parsed
            if verb == "line_reset":
                PrenomDecisionLigne.objects.filter(id_hash=id_hash, sexe=sexe, prenom=prenom).delete()
                messages.success(request, f"Exception supprimée pour {prenom} sur cette ligne.")
            else:
                decision = "accepte" if verb == "line_accept" else "refuse"
                suggestion = request.POST.get(f"sugg::{key}", "")
                PrenomDecisionLigne.objects.update_or_create(
                    id_hash=id_hash,
                    sexe=sexe,
                    prenom=prenom,
                    defaults={
                        "decision": decision,
                        "correction": correction_for(key, suggestion) if decision == "accepte" else "",
                        "decided_by": request.user,
                    },
                )
                messages.success(
                    request,
                    f"{prenom} : correction {'acceptée' if decision == 'accepte' else 'refusée'} "
                    "pour cette ligne uniquement.",
                )
        else:
            messages.error(request, "Action inconnue.")
    except ValueError as exc:
        messages.error(request, str(exc))

    return redirect(next_url)
