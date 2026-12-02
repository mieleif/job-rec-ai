"""Le parcours d'une offre : ATS → JSON brut (bronze) → Job → enrichi → DuckDB (silver).

    fetch ──► data/raw/<date>/<ats>__<entreprise>.json.gz   (on garde TOUT, tel quel)
          └─► parse ─► enrich ─► dedupe ─► upsert ─► expire

Chaque entreprise est traitée isolément : si l'ATS de Rolex plante, Nestlé est quand même
collectée, et les offres de Rolex ne sont PAS expirées (une panne ne prouve rien).
"""

import gzip
import json
import logging
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_rec_ai import storage
from job_rec_ai.connectors import REGISTRY
from job_rec_ai.dedupe import dedupe
from job_rec_ai.families import classify
from job_rec_ai.geo import canton_of, is_target
from job_rec_ai.http import PoliteClient
from job_rec_ai.models import Job
from job_rec_ai.text import normalize, resolve_language

log = logging.getLogger(__name__)
RAW_DIR = Path("data/raw")

# Alerte d'expiration : une disparition massive ressemble plus à une panne (API modifiée,
# filtre cassé) qu'à des retraits d'offres. On s'aligne quand même sur la source (elle a
# raison jusqu'à preuve du contraire), mais on le signale. Si c'était une panne, les offres
# redeviendront actives à la collecte suivante, avec leur date d'apparition d'origine.
MAX_EXPIRE_SHARE = 0.5  # au-delà de la moitié des offres actives…
MIN_SUSPECT = 5         # …et d'au moins 5 offres (3 offres sur 4 chez une PME, c'est plausible)
# Une offre que plus aucune collecte n'a revue depuis ce délai est expirée, même si son
# employeur est en échec (choix du 02.12.2026 : 14 jours tolèrent quelques nuits de panne)
MAX_UNSEEN = timedelta(days=14)


def derive(title: str, location: str, description: str, category: str | None = None,
           level: str | None = None, declared_language: str | None = None) -> dict:
    """Les colonnes dérivées d'une offre : recalculables à volonté, sans re-télécharger.
    `declared_language` : la langue que l'ATS déclare (voir text.resolve_language)."""
    return {
        "language": resolve_language(declared_language, f"{title} {description}"),
        "canton": canton_of(location),
        **asdict(classify(title, description, category, level)),
    }


def enrich(job: Job) -> dict:
    """Job → ligne de la table jobs (champs du Job + colonnes dérivées).

    `Job.language` est la langue déclarée par l'ATS : gardée telle quelle dans
    `declared_language` ; `language` est celle qu'on retient (le texte d'abord)."""
    return {**job.model_dump(mode="json"), "declared_language": job.language,
            **derive(job.title, job.location, job.description, job.category, job.level,
                     job.language)}


def expiration_is_suspect(missing: int, active: int, loaded: int) -> bool:
    """Expirer `missing` offres sur `active` mérite-t-il une alerte ? (voir MAX_EXPIRE_SHARE)"""
    if missing == 0:
        return False
    if loaded == 0:  # l'ATS ne renvoie plus rien : le symptôme classique d'une API cassée
        return True
    return missing >= MIN_SUSPECT and missing > MAX_EXPIRE_SHARE * active


@dataclass
class Ingested:
    loaded: int   # offres valides chargées
    expired: int  # offres désactivées car absentes de cette collecte
    suspect: bool  # disparition massive : expirée quand même, mais à vérifier


def ingest(con, payload: dict) -> Ingested:
    """Charge le payload brut d'UNE entreprise : upsert puis expiration de ses offres
    absentes (signalée si elle semble suspecte). Un payload est un instantané complet de
    l'entreprise à `fetched_at` : c'est ce qui rend le bronze rejouable."""
    seen_at = datetime.fromisoformat(payload["fetched_at"]).replace(tzinfo=None)
    company, source = payload["company"], payload["ats"]
    jobs = dedupe(REGISTRY[source].parse(payload))
    storage.upsert_jobs(con, [enrich(j) for j in jobs], seen_at)
    missing, active = storage.expiration_preview(con, company, source, seen_at)
    suspect = expiration_is_suspect(missing, active, len(jobs))
    if suspect:
        log.warning("%s : %d offres sur %d ont disparu d'un coup", company, missing, active)
    return Ingested(len(jobs), storage.expire_missing(con, company, source, seen_at), suspect)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize(name)).strip("-")


def save_raw(payload: dict, raw_dir: Path) -> Path:
    """data/raw/<jour>/<ats>__<entreprise>__<hhmmss>.json.gz : un fichier par collecte.

    L'heure est dans le nom pour que deux collectes du même jour ne s'écrasent pas, et en
    suffixe pour que le tri alphabétique (celui de replay) reste chronologique par entreprise.
    """
    day, clock = payload["fetched_at"][:10], payload["fetched_at"][11:19].replace(":", "")
    path = raw_dir / day / f"{payload['ats']}__{_slug(payload['company'])}__{clock}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return path


def skip_reason(company: dict) -> str | None:
    """Pourquoi on ne peut pas collecter cette entreprise (None : on peut)."""
    if company.get("blocked"):
        return f"exclue : {company['blocked']}"
    if company["ats"] and company["ats"] not in REGISTRY:
        return f"pas de connecteur « {company['ats']} »"
    if not company["ats"] or not company["board"]:
        return "ATS ou board inconnu"
    return None


def fetch_company(company: dict, client: PoliteClient) -> dict:
    """Rapporte le payload brut d'une entreprise, limité à la Suisse."""
    return REGISTRY[company["ats"]].fetch(company["board"], company["company"], client,
                                          keep=is_target)


@dataclass
class CrawlReport:
    ok: list[tuple[str, int, int]] = field(default_factory=list)  # (entreprise, chargées, expirées)
    suspect: list[tuple[str, int]] = field(default_factory=list)  # (entreprise, expirées)
    errors: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    stale: list[tuple[str, int]] = field(default_factory=list)  # (entreprise, expirées)


def crawl(con, companies: list[dict], client: PoliteClient, raw_dir: Path = RAW_DIR,
          only: list[str] | None = None) -> CrawlReport:
    started = datetime.now(UTC).replace(tzinfo=None)
    wanted = {normalize(n) for n in only} if only else None
    storage.upsert_companies(con, companies)
    report = CrawlReport()
    planned = [c for c in companies if not wanted or normalize(c["company"]) in wanted]
    storage.start_crawl(con, started, [c["company"] for c in planned])
    for company in planned:
        name, ats = company["company"], company["ats"]
        reason = skip_reason(company)
        if reason:
            report.skipped.append((name, reason))
            storage.log_run(con, started_at=started, company=name, ats=ats, status="skipped",
                            error=reason)
            continue
        try:
            log.info("collecte %s (%s)", name, ats)
            payload = fetch_company(company, client)
            save_raw(payload, raw_dir)
            result = ingest(con, payload)
        except Exception as exc:  # une entreprise en échec ne doit pas arrêter les autres
            log.exception("échec %s", name)
            error = f"{type(exc).__name__}: {exc}"
            report.errors.append((name, error))
            storage.log_run(con, started_at=started, company=name, ats=ats, status="error",
                            error=error[:500])
            continue
        report.ok.append((name, result.loaded, result.expired))
        if result.suspect:
            report.suspect.append((name, result.expired))
        storage.log_run(con, started_at=started, company=name, ats=ats,
                        status="suspect" if result.suspect else "ok",
                        fetched=len(payload["postings"]), loaded=result.loaded,
                        error=f"{result.expired} offres disparues d'un coup"
                        if result.suspect else None)
    # Une collecte partielle ne dit rien des autres employeurs ; une collecte sans AUCUN
    # succès (réseau du VPS coupé, après un arrêt de plus de 14 jours) ne prouve rien non
    # plus, et viderait tout le catalogue d'un coup.
    if not wanted and report.ok:
        report.stale = storage.expire_stale(con, started - MAX_UNSEEN)
    elif not wanted:
        log.warning("aucune entreprise collectée : expiration à %d jours suspendue",
                    MAX_UNSEEN.days)
    storage.finish_crawl(con, started)  # pas dans un finally : un arrêt doit rester visible
    return report


def replay(con, raw_dir: Path = RAW_DIR) -> int:
    """Reconstruit la base à partir de toutes les réponses brutes archivées, dans l'ordre."""
    total = 0
    for path in sorted(raw_dir.glob("*/*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            total += ingest(con, json.load(f)).loaded
    return total


def latest_archives(raw_dir: Path = RAW_DIR) -> list[Path]:
    """La dernière réponse brute archivée de chaque entreprise (une par ATS et entreprise).

    Noms : <jour>/<ats>__<entreprise>__<hhmmss>.json.gz (sans heure avant le 30.10.2026)."""
    latest: dict[tuple[str, str], tuple[tuple[str, str], Path]] = {}
    for path in raw_dir.glob("*/*.json.gz"):
        parts = path.name.removesuffix(".json.gz").split("__")
        when = (path.parent.name, parts[2] if len(parts) > 2 else "")
        key = (parts[0], parts[1] if len(parts) > 1 else "")
        if key not in latest or when > latest[key][0]:
            latest[key] = (when, path)
    return sorted(path for _, path in latest.values())


def backfill_markdown(con, raw_dir: Path = RAW_DIR) -> tuple[int, int]:
    """Remplit description_markdown des offres en base depuis les archives brutes, sans
    réseau : la dernière réponse de chaque entreprise est re-parsée (le parseur produit le
    Markdown), et seule cette colonne est écrite. Rien n'est inséré, expiré ni recalculé :
    sans danger pour la base, et rejouable. Renvoie (archives lues, offres mises à jour).

    Les offres actives viennent toutes de la dernière collecte réussie de leur entreprise
    (une collecte en échec n'archive rien et n'expire rien) : elles sont donc couvertes."""
    archives, updated = latest_archives(raw_dir), 0
    for path in archives:
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                payload = json.load(f)
            jobs = dedupe(REGISTRY[payload["ats"]].parse(payload))
        except Exception:  # une archive illisible ne doit pas bloquer les autres
            log.exception("archive ignorée : %s", path)
            continue
        updated += storage.update_markdown(
            con, [{"url": str(j.url), "description_markdown": j.description_markdown}
                  for j in jobs])
    return len(archives), updated


@dataclass
class Relabeled:
    archives: int        # archives brutes relues (la dernière de chaque entreprise)
    jobs: int            # offres en base
    changes: Counter     # (source, langue en base, langue recalculée) → nombre d'offres


def backfill_language(con, raw_dir: Path = RAW_DIR, dry_run: bool = False) -> Relabeled:
    """Recalcule `language` de toutes les offres en base, sans réseau ni collecte :
    1. la langue déclarée par l'ATS est relue dans la dernière archive brute de chaque
       entreprise (les offres collectées avant ce champ n'en ont pas encore) ;
    2. la langue est recalculée depuis le titre et la description en base
       (text.resolve_language).
    Seules `language` et `declared_language` sont écrites, et seulement là où elles changent :
    rejouable (un second passage ne change rien). `dry_run` : rien n'est écrit, seul le
    décompte des changements est rendu."""
    archives, declared = latest_archives(raw_dir), {}
    for path in archives:
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                payload = json.load(f)
            jobs = dedupe(REGISTRY[payload["ats"]].parse(payload))
        except Exception:  # une archive illisible ne doit pas bloquer les autres
            log.exception("archive ignorée : %s", path)
            continue
        declared.update({str(j.url): j.language for j in jobs if j.language})
    stored, rows, changes = storage.jobs_for_language(con), [], Counter()
    for job in stored:
        tag = declared.get(job["url"], job["declared_language"])
        language = resolve_language(tag, f"{job['title']} {job['description'] or ''}")
        if (language, tag) != (job["language"], job["declared_language"]):
            rows.append({"url": job["url"], "language": language, "declared_language": tag})
        if language != job["language"]:
            changes[(job["source"], job["language"], language)] += 1
    if not dry_run:
        storage.update_derived(con, rows)
    return Relabeled(len(archives), len(stored), changes)


@dataclass
class Rederived:
    recalculated: int
    out_of_scope: int  # offres auparavant situées en Suisse, désormais hors périmètre


def rederive(con) -> Rederived:
    """Recalcule langue, canton, famille, séniorité et taux pour toutes les offres (après
    un changement de règles), sans rien re-télécharger.

    Une offre dont le lieu n’est plus reconnu en Suisse sort du périmètre : la prochaine
    collecte la filtrerait (keep=is_target) puis l'expirerait ; on la désactive dès maintenant.
    Les offres sans canton dès le départ (JSON-LD sans ville, canton de l'employeur)
    ne sont pas touchées.
    """
    rows, out = [], []
    for fields in storage.jobs_for_derivation(con):
        url, before = fields.pop("url"), fields.pop("canton")
        derived = derive(**fields)
        rows.append({"url": url, **derived})
        if before and not is_target(fields["location"]):
            out.append(url)
    storage.update_derived(con, rows)
    storage.deactivate(con, out)
    return Rederived(len(rows), len(out))


@dataclass
class SnapshotDiff:
    new: list[Job]
    updated: list[Job]
    expired: list[Job]


def diff_snapshots(old: list[Job], new: list[Job]) -> SnapshotDiff:
    """Compare deux collectes. Clé = URL ; « modifiée » = titre ou description changés."""
    before = {str(j.url): j for j in old}
    after = {str(j.url): j for j in new}
    return SnapshotDiff(
        new=[j for url, j in after.items() if url not in before],
        updated=[j for url, j in after.items() if url in before
                 and (j.title, j.description) != (before[url].title, before[url].description)],
        expired=[j for url, j in before.items() if url not in after],
    )
