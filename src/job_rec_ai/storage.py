"""Stockage DuckDB : toutes les requêtes SQL du projet vivent ici.

Le reste du code ne parle qu'à ces fonctions, jamais directement à DuckDB. Le jour où l'app
multi-utilisateurs arrive (M7-M8), passer à Postgres ne touchera que ce fichier.

Trois couches (vocabulaire « médaillon » des data engineers) :
- bronze : les réponses JSON brutes des ATS, en fichiers dans data/raw/ (voir pipeline) ;
- silver : la table `jobs`, une ligne par offre, nettoyée et classée ;
- gold : les vues et agrégats pour l'analyse (`jobs_view`, `stats`).
"""

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb

DEFAULT_DB = Path("data/jobs.duckdb")

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    company        VARCHAR PRIMARY KEY,
    sector         VARCHAR,
    canton         VARCHAR,
    careers_url    VARCHAR,
    ats            VARCHAR,
    board          VARCHAR,
    publisher_type VARCHAR,      -- employeur | agence
    blocked        VARCHAR       -- pourquoi on ne collecte pas (NULL : rien ne l'interdit)
);
ALTER TABLE companies ADD COLUMN IF NOT EXISTS publisher_type VARCHAR;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS blocked VARCHAR;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS domain VARCHAR;  -- copie de companies.csv

-- Le domaine web de chaque employeur, pour son logo dans DoxAI (voir domains.py). Une ligne
-- par nom normalisé (domains.company_key). domain NULL : la recherche n'a rien trouvé de sûr
-- (revérifié après 30 jours). Écrite par la résolution, lue seulement par l'API.
CREATE TABLE IF NOT EXISTS company_domains (
    company_key VARCHAR PRIMARY KEY,
    company     VARCHAR NOT NULL,      -- le nom tel que vu (config, override ou offre)
    domain      VARCHAR,
    origin      VARCHAR NOT NULL,      -- override | config | search
    checked_at  TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    url             VARCHAR PRIMARY KEY,   -- clé naturelle : une offre = une URL
    title           VARCHAR NOT NULL,
    company         VARCHAR NOT NULL,
    location        VARCHAR,
    canton          VARCHAR,
    description     VARCHAR,
    language        VARCHAR,
    posted_at       DATE,
    source          VARCHAR,
    source_id       VARCHAR,
    employment_type VARCHAR,
    family          VARCHAR,
    family_keyword  VARCHAR,
    seniority       VARCHAR,
    workload_min    INTEGER,
    workload_max    INTEGER,
    first_seen      TIMESTAMP NOT NULL,    -- première collecte où l'offre est apparue
    last_seen       TIMESTAMP NOT NULL,    -- dernière collecte où elle était encore en ligne
    active          BOOLEAN NOT NULL
);
-- Colonnes ajoutées après coup : ALTER pour les bases existantes (CREATE IF NOT EXISTS ne
-- touche pas une table déjà là). Le classement déclaré par l'ATS, en texte brut.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS category VARCHAR;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS level VARCHAR;
-- L'annonce en Markdown, structure gardée (titres, listes) : pour la page d'une offre.
-- NULL tant que ni une collecte ni `backfill-markdown` ne l'a remplie ; `description` reste
-- le texte brut que lit le moteur.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS description_markdown VARCHAR;
-- La langue que l'ATS déclare pour l'annonce (« de-DE », « fr »), brute ; `language` est la
-- langue retenue (text.resolve_language : le texte d'abord, cette déclaration à défaut).
-- Gardée pour que `rederive` et `backfill-language` puissent la recalculer sans réseau.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS declared_language VARCHAR;

CREATE TABLE IF NOT EXISTS crawl_runs (
    started_at TIMESTAMP,
    company    VARCHAR,
    ats        VARCHAR,
    status     VARCHAR,      -- ok | suspect | error | skipped
    fetched    INTEGER,      -- offres brutes rapportées par l'ATS (déjà filtrées par lieu)
    loaded     INTEGER,      -- offres valides chargées en base
    error      VARCHAR
);

-- Une ligne par collecte (crawl_runs : une par entreprise). finished_at reste NULL tant que la
-- collecte n'est pas allée au bout : une ligne sans fin = un processus tué en route (Ctrl-C,
-- redémarrage, timeout du timer), le seul échec que le try/except par entreprise ne voit pas.
CREATE TABLE IF NOT EXISTS crawls (
    started_at  TIMESTAMP PRIMARY KEY,
    planned     VARCHAR[],   -- les entreprises prévues, dans l'ordre de passage
    finished_at TIMESTAMP
);

-- Canton : celui du lieu de l'offre ; pour un site maison seulement (source jsonld : l'État de
-- Genève, dont les adresses n'ont pas de ville, « Place du Bourg-de-Four 1 »), à défaut celui
-- de l'employeur. De même pour Umantis et Solique, dont le lieu n'est pas un champ fiable. Pas
-- pour les autres ATS : une multinationale publie aussi hors de son canton. Ni
-- pour une agence : le poste est chez un client (Michael Page : « Schweiz » sans ville).
-- La table jobs garde le canton déduit du lieu seul.
CREATE OR REPLACE VIEW jobs_view AS
SELECT j.* REPLACE (CASE WHEN j.source IN ('jsonld', 'umantis', 'solique')
                              AND coalesce(c.publisher_type, 'employeur') <> 'agence'
                         THEN coalesce(j.canton, c.canton)
                         ELSE j.canton END AS canton), c.sector,
       coalesce(c.publisher_type, 'employeur') AS publisher_type
FROM jobs j LEFT JOIN companies c USING (company);
"""

LOCK_RETRIES, LOCK_WAIT = 10, 3.0  # secondes


def connect(path: Path | str = DEFAULT_DB) -> duckdb.DuckDBPyConnection:
    """Connexion en écriture. Si un autre processus tient le fichier (l'API qui relit la
    base, quelques secondes), on réessaie au lieu d'abandonner la collecte."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(LOCK_RETRIES):
        try:
            con = duckdb.connect(str(path))
            break
        except duckdb.IOException as e:
            if "lock" not in str(e).lower() or attempt == LOCK_RETRIES - 1:
                raise
            time.sleep(LOCK_WAIT)
    con.execute(SCHEMA)
    return con


def _upsert(con, table: str, key: str, rows: list[dict], keep: tuple[str, ...] = ()) -> None:
    """INSERT … ON CONFLICT en UNE requête pour tout le lot (ensembliste).

    Les lignes Python sont d'abord chargées d'un bloc dans une table temporaire
    (`unnest` d'une liste de structs), puis fusionnées : ~100x plus rapide qu'un
    `executemany`, qui exécute une requête par ligne. Les colonnes viennent des clés des
    lignes : une colonne inconnue de la table fait échouer bruyamment, au lieu d'être
    ignorée en silence. `keep` : colonnes jamais écrasées en cas de conflit.
    """
    if not rows:
        return
    columns = list(rows[0])
    con.execute("CREATE OR REPLACE TEMP TABLE _staging AS SELECT unnest($rows, max_depth := 2)",
                {"rows": rows})
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c != key and c not in keep)
    con.execute(f"""INSERT INTO {table} ({", ".join(columns)})
                    SELECT {", ".join(columns)} FROM _staging
                    ON CONFLICT ({key}) DO UPDATE SET {updates}""")
    con.execute("DROP TABLE _staging")


def upsert_companies(con, companies: list[dict]) -> None:
    _upsert(con, "companies", "company", companies)


def upsert_jobs(con, rows: list[dict], seen_at: datetime) -> None:
    """Insère les nouvelles offres, met à jour les existantes : relancer = zéro doublon.

    first_seen n'est jamais écrasé : c'est la mémoire de la date d'apparition.
    """
    stamps = {"first_seen": seen_at, "last_seen": seen_at, "active": True}
    _upsert(con, "jobs", "url", [{**row, **stamps} for row in rows], keep=("first_seen",))


def expiration_preview(con, company: str, source: str, seen_at: datetime) -> tuple[int, int]:
    """(offres qu'expire_missing désactiverait, offres actives) : à regarder avant d'expirer."""
    return con.execute(
        """SELECT count(*) FILTER (last_seen < ?), count(*) FROM jobs
           WHERE company = ? AND source = ? AND active""",
        [seen_at, company, source],
    ).fetchone()


def expire_missing(con, company: str, source: str, seen_at: datetime) -> int:
    """Désactive les offres de l'entreprise absentes de la collecte `seen_at`.

    À n'appeler qu'après une collecte RÉUSSIE de l'entreprise : si l'ATS a planté à
    mi-chemin, l'absence d'une offre ne prouve pas qu'elle a été retirée.
    """
    # DuckDB renvoie le nombre de lignes modifiées comme résultat de l'UPDATE
    (count,) = con.execute(
        """UPDATE jobs SET active = FALSE
           WHERE company = ? AND source = ? AND active AND last_seen < ?""",
        [company, source, seen_at],
    ).fetchone()
    return count


def expire_stale(con, before: datetime) -> list[tuple[str, int]]:
    """Désactive les offres que plus aucune collecte n'a revues depuis `before`.

    Le filet de sécurité de expire_missing : un employeur dont la collecte échoue chaque
    nuit (Workday bloqué par Cloudflare depuis le VPS, 16.11.2026) n'expire jamais ses offres,
    et des annonces peut-être fermées restaient servies à DoxAI. Renvoie (entreprise, nombre).
    """
    return con.execute(
        """WITH stale AS (UPDATE jobs SET active = FALSE
                          WHERE active AND last_seen < ? RETURNING company)
           SELECT company, count(*) FROM stale GROUP BY company ORDER BY 2 DESC, 1""",
        [before],
    ).fetchall()


def deactivate(con, urls: list[str]) -> None:
    """Désactive ces offres (sorties du périmètre après un changement de règles)."""
    if urls:
        con.execute("UPDATE jobs SET active = FALSE WHERE url IN (SELECT unnest(?))", [urls])


def log_run(con, **run) -> None:
    con.execute(
        """INSERT INTO crawl_runs VALUES ($started_at, $company, $ats, $status, $fetched,
                                          $loaded, $error)""",
        {"fetched": None, "loaded": None, "error": None, **run},
    )


def start_crawl(con, started_at: datetime, planned: list[str]) -> None:
    con.execute("INSERT INTO crawls VALUES (?, ?, NULL)", [started_at, planned])


def finish_crawl(con, started_at: datetime) -> None:
    con.execute("UPDATE crawls SET finished_at = ? WHERE started_at = ?",
                [datetime.now(UTC).replace(tzinfo=None), started_at])


@dataclass
class Interrupted:
    started_at: datetime
    done: list[str]          # entreprises traitées (ok, erreur ou ignorées)
    missing: list[str]       # jamais atteintes, et pas recollectées depuis
    in_progress: str | None  # celle en cours au moment de l'arrêt (si toujours pas recollectée)


def interrupted_crawl(con) -> Interrupted | None:
    """La dernière collecte arrêtée en route, tant que des entreprises qu'elle n'a pas
    atteintes n'ont pas été recollectées depuis (None sinon).

    Une collecte partielle qui finit (`crawl --company Coop`) ne doit pas effacer l'alerte :
    elle ne rattrape que les entreprises qu'elle couvre.
    """
    last = con.execute("SELECT started_at, planned FROM crawls WHERE finished_at IS NULL "
                       "ORDER BY started_at DESC LIMIT 1").fetchone()
    if last is None:
        return None
    started_at, planned = last
    logged = {name for (name,) in con.execute(
        "SELECT company FROM crawl_runs WHERE started_at = ?", [started_at]).fetchall()}
    since = {name for (name,) in con.execute(
        "SELECT DISTINCT company FROM crawl_runs WHERE started_at > ?", [started_at]).fetchall()}
    unreached = [n for n in planned if n not in logged]
    missing = [n for n in unreached if n not in since]
    if not missing:
        return None
    in_progress = unreached[0] if unreached[0] in missing else None
    return Interrupted(started_at, [n for n in planned if n in logged], missing, in_progress)


def verified_companies(con) -> set[str]:
    """Entreprises dont au moins une collecte a réussi : leur board est donc le bon."""
    return {name for (name,) in con.execute(
        "SELECT DISTINCT company FROM crawl_runs WHERE status = 'ok'").fetchall()}


def update_derived(con, rows: list[dict]) -> None:
    """Réécrit les colonnes dérivées (clés des lignes, hors url) en une seule requête."""
    if not rows:
        return
    columns = [c for c in rows[0] if c != "url"]
    con.execute("CREATE OR REPLACE TEMP TABLE _staging AS SELECT unnest($rows, max_depth := 2)",
                {"rows": rows})
    con.execute(f"""UPDATE jobs SET {", ".join(f"{c} = s.{c}" for c in columns)}
                    FROM _staging s WHERE jobs.url = s.url""")
    con.execute("DROP TABLE _staging")


def update_markdown(con, rows: list[dict]) -> int:
    """Écrit description_markdown ({url, description_markdown}) des offres déjà en base, et
    seulement cette colonne ; renvoie le nombre d'offres touchées (une URL inconnue est
    ignorée : rien n'est inséré)."""
    if not rows:
        return 0
    con.execute("CREATE OR REPLACE TEMP TABLE _staging AS SELECT unnest($rows, max_depth := 2)",
                {"rows": rows})
    (count,) = con.execute("""UPDATE jobs SET description_markdown = s.description_markdown
                              FROM _staging s WHERE jobs.url = s.url""").fetchone()
    con.execute("DROP TABLE _staging")
    return count


def save_domains(con, rows: list[dict]) -> None:
    """Écrit (ou remplace) des lignes de company_domains."""
    _upsert(con, "company_domains", "company_key", rows)


def domain_cache(con) -> dict[str, dict]:
    """company_domains en entier : {clé : {company, domain, origin, checked_at}}."""
    cursor = con.execute("SELECT company_key, company, domain, origin, checked_at "
                         "FROM company_domains")
    return {key: {"company": company, "domain": domain, "origin": origin, "checked_at": checked}
            for key, company, domain, origin, checked in cursor.fetchall()}


def delete_domains(con, keys: list[str]) -> None:
    if keys:
        con.execute("DELETE FROM company_domains WHERE company_key IN (SELECT unnest(?))",
                    [keys])


def active_companies(con) -> list[str]:
    """Les entreprises qui ont au moins une offre active (celles dont DoxAI montre le logo)."""
    return [name for (name,) in con.execute(
        "SELECT DISTINCT company FROM jobs WHERE active ORDER BY company").fetchall()]


def company_domains(con) -> dict[str, str]:
    """{clé : domaine} pour l'API, en lecture seule : vide tant qu'aucune résolution n'a créé
    la table (base d'avant cette version)."""
    exists = con.execute("SELECT count(*) FROM duckdb_tables() "
                         "WHERE table_name = 'company_domains'").fetchone()[0]
    if not exists:
        return {}
    return dict(con.execute("SELECT company_key, domain FROM company_domains "
                            "WHERE domain IS NOT NULL").fetchall())


# --- lecture : facettes, tri, agrégats ------------------------------------------------------

SORTS = {
    "recent": "posted_at DESC NULLS LAST, first_seen DESC",
    "new": "first_seen DESC",
    "company": "company, title",
    "title": "title",
}
FACETS = ("company", "sector", "canton", "family", "seniority", "language", "source",
          "publisher_type")


def search(con, *, text: str | None = None, since: date | None = None,
           min_workload: int | None = None, include_inactive: bool = False,
           sort: str = "recent", limit: int = 20, **facets) -> list[dict]:
    """Filtre par facettes (égalité exacte, insensible à la casse) et trie.

    search(con, canton="GE", family="Data & IA", sort="recent")
    """
    where, params = [], []
    if not include_inactive:
        where.append("active")
    for name, value in facets.items():
        if name not in FACETS:
            raise ValueError(f"facette inconnue : {name} (possibles : {', '.join(FACETS)})")
        if value is not None:
            where.append(f"lower({name}) = lower(?)")
            params.append(value)
    if text:
        where.append("(title ILIKE ? OR description ILIKE ?)")
        params += [f"%{text}%"] * 2
    if since:
        where.append("coalesce(posted_at, CAST(first_seen AS DATE)) >= ?")
        params.append(since)
    if min_workload is not None:
        # Une offre sans taux affiché est supposée à 100 %
        where.append("coalesce(workload_max, 100) >= ?")
        params.append(min_workload)
    if sort not in SORTS:
        raise ValueError(f"tri inconnu : {sort} (possibles : {', '.join(SORTS)})")
    sql = f"""SELECT title, company, sector, publisher_type, location, canton, family,
                     seniority, language, posted_at, workload_min, workload_max, url
              FROM jobs_view {"WHERE " + " AND ".join(where) if where else ""}
              ORDER BY {SORTS[sort]} LIMIT ?"""
    cursor = con.execute(sql, [*params, limit])
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def totals(con) -> tuple[int, int]:
    """(offres actives, offres vues au total)."""
    return con.execute("SELECT count(*) FILTER (active), count(*) FROM jobs").fetchone()


def counts(con, facet: str, limit: int | None = 20) -> list[tuple[str, int]]:
    """Nombre d'offres actives par valeur d'une facette, du plus fréquent au plus rare."""
    if facet not in FACETS:
        raise ValueError(f"facette inconnue : {facet}")
    return con.execute(
        f"""SELECT coalesce({facet}, '(inconnu)') AS value, count(*) AS n
            FROM jobs_view WHERE active GROUP BY ALL ORDER BY n DESC, value LIMIT ?""",
        [limit],
    ).fetchall()


EXCERPT = 320  # caractères de description montrés dans l'explorateur


def active_jobs(con) -> list[dict]:
    """Les offres actives, prêtes pour l'explorateur : facettes, dates, extrait de description."""
    cursor = con.execute(
        """SELECT title, company, publisher_type, sector, location, canton, family, seniority,
                  language, workload_min, workload_max, employment_type, url,
                  CAST(posted_at AS VARCHAR) AS posted_at,
                  CAST(CAST(first_seen AS DATE) AS VARCHAR) AS first_seen,
                  left(coalesce(description, ''), ?) AS excerpt
           FROM jobs_view WHERE active
           ORDER BY coalesce(posted_at, CAST(first_seen AS DATE)) DESC, company, title""",
        [EXCERPT],
    )
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def jobs_for_ranking(con, include: list[str] = ()) -> list[dict]:
    """Les offres actives avec leur texte complet : le corpus du moteur de recommandation.

    `include` : des URL à garder même expirées (les offres d'un jeu d'évaluation : une offre
    jugée qui disparaît fausserait la comparaison d'un jour à l'autre)."""
    cursor = con.execute(
        """SELECT url, title, company, publisher_type, canton, family, seniority, language,
                  workload_min, workload_max, CAST(posted_at AS VARCHAR) AS posted_at,
                  coalesce(description, '') AS description
           FROM jobs_view WHERE active OR list_contains(?, url) ORDER BY url""",
        [list(include)])
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _has_column(con, table: str, column: str) -> bool:
    return con.execute("SELECT count(*) FROM duckdb_columns() WHERE table_name = ? "
                       "AND column_name = ?", [table, column]).fetchone()[0] > 0


def jobs_for_api(con) -> list[dict]:
    """Les offres actives pour l'API : le corpus du moteur (mêmes offres, même ordre que
    `jobs_for_ranking`, donc le même classement) et ce qu'affiche la page d'une offre.

    L'API ouvre la base en lecture seule : elle ne peut pas la migrer. Tant que la collecte
    (ou `backfill-markdown`) n'a pas ajouté la colonne description_markdown, elle vaut NULL.
    `first_seen_at` : la première collecte où l'offre est apparue, à la seconde (UTC, ISO 8601),
    pour le filtre `first_seen_after` de /recommend (les alertes de DoxAI)."""
    markdown = ("description_markdown" if _has_column(con, "jobs_view", "description_markdown")
                else "NULL")
    cursor = con.execute(
        f"""SELECT url, title, company, publisher_type, location, canton, family, seniority,
                   category, language, source, employment_type, workload_min, workload_max,
                   CAST(posted_at AS VARCHAR) AS posted_at,
                   CAST(CAST(first_seen AS DATE) AS VARCHAR) AS first_seen,
                   strftime(first_seen, '%Y-%m-%dT%H:%M:%SZ') AS first_seen_at,
                   coalesce(description, '') AS description,
                   {markdown} AS description_markdown
            FROM jobs_view WHERE active ORDER BY url""")
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def jobs_for_derivation(con) -> list[dict]:
    """Les champs dont dépendent les colonnes dérivées, nommés (pas de couplage à l'ordre)."""
    cursor = con.execute(
        "SELECT url, title, location, description, category, level, declared_language, canton "
        "FROM jobs")
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def jobs_for_language(con) -> list[dict]:
    """Ce dont dépend la langue d'une offre, et la langue en base (toutes les offres)."""
    cursor = con.execute("SELECT url, source, title, description, language, declared_language "
                         "FROM jobs ORDER BY url")
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


# --- contrôles qualité ----------------------------------------------------------------------

SHORT_DESCRIPTION = 300  # caractères : en dessous, l'annonce est probablement tronquée


def quality(con) -> list[dict]:
    """Par source : nombre d'offres actives et part de chaque anomalie (entre 0 et 1).

    Une part élevée sur UNE source signale en général un parseur cassé (l'ATS a changé
    son format), pas un problème du marché.
    """
    cursor = con.execute(
        """SELECT source,
                  count(*)                                               AS active,
                  avg((coalesce(description, '') = '')::INT)             AS empty_description,
                  avg((coalesce(length(description), 0) < ?)::INT)       AS short_description,
                  avg((posted_at IS NULL)::INT)                          AS no_date,
                  avg((canton IS NULL)::INT)                             AS no_canton,
                  avg((coalesce(language, 'other') = 'other')::INT)      AS other_language
           FROM jobs_view WHERE active GROUP BY source ORDER BY source""",  # comme stats
        [SHORT_DESCRIPTION],
    )
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def failing_companies(con) -> list[tuple[str, str, str, str | None]]:
    """Entreprises dont la DERNIÈRE collecte a échoué ou semble suspecte.

    (entreprise, ats, statut, message), triées par entreprise.
    """
    return con.execute(
        """SELECT company, ats, status, error FROM crawl_runs
           WHERE status <> 'skipped'
           QUALIFY row_number() OVER (PARTITION BY company ORDER BY started_at DESC) = 1
                   AND status IN ('error', 'suspect')
           ORDER BY company"""
    ).fetchall()
