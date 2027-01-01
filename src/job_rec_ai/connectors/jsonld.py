"""Connecteur générique pour les sites carrière « maison » balisés en JSON-LD.

Certains gros employeurs n'ont pas d'ATS commun et publient leurs offres sur leur propre
site (l'État de Genève). Écrire un scraper par site irait contre le principe « un
connecteur par ATS » ; mais quand le site balise ses annonces en schema.org JobPosting
(pour Google for Jobs), un seul connecteur suffit pour tous :
    GET <board>            la page qui liste les offres (liens vers <board>/<offre>)
    GET <board>/<offre>    l'annonce, avec son <script type="application/ld+json">
On archive le JSON-LD lui-même : c'est exactement ce que lit parse().

Le fragment du board (jamais envoyé au serveur) décrit les sites qui s'écartent de ce schéma,
plusieurs réglages séparés par « & » :
    #jobs=/fr/job/|/de/job/   chemins des annonces, quand elles ne sont pas sous la liste
                              (softgarden : /job/<id>/… ; Radancy : /en/job/…), ou leur
                              adresse complète si elles vivent sur un autre site (les hôpitaux
                              soleurois : https://jobs.so-h.ch/offene-stellen/)
    #match=-j\\d*\\.html$       expression régulière que doit contenir le chemin des annonces,
                              quand aucun préfixe ne les distingue (rexx systems les met à la
                              racine : /Physiotherapeutin-de-j433.html) ;
                              ni « + » (lu comme une espace) ni « | » (qui sépare les valeurs)
    #drop=lang                paramètres d'URL à retirer en plus de ceux de suivi : la même
                              annonce sous une autre langue d'interface (Michael Page)
    #sitemaps=jobdetails      le board est un index de sitemaps : lire ceux dont l'URL
                              contient ce texte, qui ne listent que des annonces (Randstad)
    #pages=/jobs/             le board est un sitemap simple, qui mêle annonces et autres
                              pages : garder celles sous ces chemins (Teamtailor)
    #more=/de/sitemap.xml     avec « pages », d'autres sitemaps du même site à lire aussi
                              (Teamtailor en a un par langue, chacun avec ses annonces)
"""

import html
import logging
import re
from collections.abc import Collection
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    get_html_or_skip,
    page_workload,
    parse_date,
    with_workload,
)
from job_rec_ai.connectors.schema_org import json_ld_job_posting
from job_rec_ai.families import workload
from job_rec_ai.geo import canton_of
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown, join_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html, normalize

MAX_PAGES = 60  # pages de liste suivies via rel="next" (Michael Page : 26 pages de 20)
log = logging.getLogger(__name__)
# Paramètres de suivi, pas d'identité : l'URL d'une offre est sa clé en base. softgarden ajoute
# « jobDbPVId » (un identifiant de publication) : s'il change, la même offre aurait une autre URL
_TRACKING = re.compile(r"^(utm_\w+|jobdbpvid|gclid|fbclid|trk|src)$", re.I)
# Radancy et d'autres annoncent leur nombre de pages : de quoi voir une pagination non suivie
_TOTAL_PAGES = re.compile(r'data-total-pages="(\d+)"')
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


def canonical_url(url: str, drop: Collection[str] = ()) -> str:
    """L'URL sans fragment, ni paramètres de suivi, ni ceux de `drop` (les autres, comme la
    langue, restent : chez softgarden, elle fait partie de l'adresse)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not _TRACKING.match(k) and k not in drop]
    return urlunsplit(parts._replace(query=urlencode(query), fragment=""))
# Champs texte de JobPosting : certains sites y répartissent l'annonce, dans cet ordre de lecture
_TEXT_FIELDS = ("description", "responsibilities", "qualifications", "experienceRequirements",
                "educationRequirements", "skills", "jobBenefits")


# Gabarit jamais rempli : l'hôpital de Glaris publie « xx » à la place de chaque texte
_PLACEHOLDER = re.compile(r"(?:x+\s*)*", re.I)
_HTML_LANG = re.compile(r"<html[^>]*\blang=[\"']([a-z]{2})")


def _texts(job: dict) -> list[str]:
    return [job[f] for f in _TEXT_FIELDS if isinstance(job.get(f), str)
            and not _PLACEHOLDER.fullmatch(clean_html(job[f]))]


def split_board(board: str) -> tuple[str, dict[str, list[str]]]:
    """« <liste>#jobs=/a/|/b/&drop=lang » → (liste, {"jobs": ["/a/", "/b/"], "drop": ["lang"]})."""
    url, _, fragment = board.partition("#")
    return url, {key: value.split("|") for key, value in parse_qsl(fragment)}


def job_links(html: str, page_url: str, board: str) -> tuple[list[str], str | None]:
    """Les liens vers les annonces, et la page suivante éventuelle. Par défaut une annonce est
    un niveau sous la liste ; avec « #jobs=<chemin> », tout lien sous ce chemin du même site ;
    avec « #match=<regex> », tout lien du même site dont le chemin la contient."""
    soup = BeautifulSoup(html, "html.parser")
    list_url, options = split_board(board)
    jobs_prefixes = tuple(urljoin(list_url, path) for path in options.get("jobs", ()))
    pattern = re.compile("|".join(options["match"])) if "match" in options else None
    prefix = list_url.rstrip("/") + "/"
    site = urljoin(list_url, "/")
    links = []
    for a in soup.find_all("a", href=True):
        url = canonical_url(urljoin(page_url, a["href"]), options.get("drop", ()))
        if jobs_prefixes:
            ok = url.startswith(jobs_prefixes)
        elif pattern:
            ok = url.startswith(site) and bool(pattern.search(urlsplit(url).path))
        else:
            rest = url.removeprefix(prefix)
            ok = rest != url and rest.strip("/") and "/" not in rest.strip("/")
        if ok and url not in links:
            links.append(url)
    following = soup.find(["a", "link"], rel="next", href=True)
    return links, urljoin(page_url, following["href"]) if following else None


def sitemap_links(client: PoliteClient, index_url: str, names: Collection[str]) -> list[str]:
    """Les annonces d'un index de sitemaps : toutes les URL des sitemaps dont l'adresse
    contient un des `names`. Aucun sitemap ou aucune annonce : erreur, car une collecte vide
    expirerait toutes les offres."""
    chosen = [url for url in _LOC.findall(client.get_html(index_url))
              if any(name in url for name in names)]
    links = dict.fromkeys(canonical_url(html.unescape(url)) for sitemap in chosen
                          for url in _LOC.findall(client.get_html(html.unescape(sitemap))))
    if not links:
        raise ValueError(f"aucune annonce dans {index_url} (sitemaps {', '.join(names)})")
    return list(links)


def sitemap_pages(client: PoliteClient, sitemap_url: str, paths: Collection[str],
                  more: Collection[str] = ()) -> list[str]:
    """Les annonces d'un sitemap simple, et des sitemaps `more` du même site : leurs URL sous
    un des `paths`. Aucune : erreur."""
    links = dict.fromkeys(canonical_url(html.unescape(url))
                          for sitemap in (sitemap_url, *(urljoin(sitemap_url, m) for m in more))
                          for url in _LOC.findall(client.get_html(sitemap))
                          if urlsplit(html.unescape(url)).path.startswith(tuple(paths)))
    if not links:
        raise ValueError(f"aucune annonce dans {sitemap_url} (chemins {', '.join(paths)})")
    return list(links)


def listed_links(client: PoliteClient, board: str) -> list[str]:
    """Toutes les annonces listées sous le board, en suivant les pages rel="next"."""
    page_url, options = split_board(board)
    if "sitemaps" in options:
        return sitemap_links(client, page_url, options["sitemaps"])
    if "pages" in options:
        return sitemap_pages(client, page_url, options["pages"], options.get("more", ()))
    links = []
    announced = visited = 0
    for _ in range(MAX_PAGES):
        html = client.get_html(page_url)
        visited += 1
        announced = max([announced, *map(int, _TOTAL_PAGES.findall(html))])
        found, following = job_links(html, page_url, board)
        links += [url for url in found if url not in links]
        if not following or following == page_url:
            break
        page_url = following
    else:  # sorti sans « break » : il restait une page suivante
        log.warning("%s : arrêt après %d pages, il en reste", board, MAX_PAGES)
    if announced > visited:  # pagination en JavaScript : des annonces ne sont pas vues
        log.warning("%s : %d pages annoncées, %d lues", board, announced, visited)
    # Liens reconnus à leur forme ou sur un autre site : aucun lien veut dire que le site a
    # changé, et une collecte vide expirerait toutes les offres
    if not links and ("match" in options
                      or any("://" in path for path in options.get("jobs", ()))):
        raise ValueError(f"aucune annonce dans {board}")
    return links


def _clean(text: str) -> str:
    """Entités parfois échappées deux fois (« &amp;#160; »), espaces invisibles (U+200B)."""
    text = html.unescape(html.unescape(text)).replace("\u200b", " ")
    return re.sub(r"\s+", " ", text).strip()


def location_text(job: dict) -> str:
    """jobLocation (un lieu ou une liste) → « Genève, GE, CH »."""
    places = job.get("jobLocation") or []
    texts = []
    for place in places if isinstance(places, list) else [places]:
        addresses = place.get("address", {}) if isinstance(place, dict) else {}
        # schema.org autorise une adresse texte, un objet, ou une liste des deux
        for address in addresses if isinstance(addresses, list) else [addresses]:
            if isinstance(address, str):
                texts.append(_clean(address))
            elif isinstance(address, dict):
                parts = (address.get("addressLocality"), address.get("addressRegion"),
                         address.get("addressCountry"))
                parts = [_clean(p.get("name", "") if isinstance(p, dict) else p or "")
                         for p in parts]
                # « Region Basel » pour Dornach (SO) : une région de portail d'emploi, qui
                # contredit le canton de la ville ; on l'ôte quand la ville suffit
                if parts[1].startswith("Region ") and canton_of(f"{parts[0]}, {parts[2]}"):
                    parts[1] = ""
                texts.append(", ".join(p for p in parts if p))
    return " / ".join(t for t in texts if t)


# Une « ville » qui n'est qu'un pays ne situe rien (CSEM : addressLocality « Switzerland »)
_COUNTRY_ONLY = {"switzerland", "suisse", "schweiz", "svizzera", "ch"}


def _is_place_name(text: str) -> bool:
    """Un vrai nom de lieu : ni un simple pays, ni une rue (un numéro : « Place du
    Bourg-de-Four 1 »), ni un tiret (Vaudoise : « - »)."""
    return (bool(text) and normalize(text) not in _COUNTRY_ONLY
            and not any(c.isdigit() for c in text) and any(c.isalpha() for c in text))


def named_localities(job: dict) -> list[str]:
    """Les lieux donnés en champ structuré : la ville (addressLocality), à défaut la région
    (Vaudoise : « -, Zürich, Schweiz »), avec le pays et la région pour le filtre.
    Vide pour une adresse texte : rien n'y est nommé."""
    places = job.get("jobLocation") or []
    found = []
    for place in places if isinstance(places, list) else [places]:
        addresses = place.get("address", {}) if isinstance(place, dict) else {}
        for address in addresses if isinstance(addresses, list) else [addresses]:
            if not isinstance(address, dict):
                continue
            for field in ("addressLocality", "addressRegion"):
                value = address.get(field)
                value = _clean(value.get("name", "") if isinstance(value, dict) else value or "")
                if re.fullmatch(r"[A-Z]{2}", value):  # code de canton nu : geo le veut entre ()
                    value = f"({value})"
                if _is_place_name(value):
                    context = [value]
                    for key in ("addressRegion", "addressCountry"):
                        part = address.get(key) or ""
                        part = part.get("name", "") if isinstance(part, dict) else part
                        if part and key != field:
                            context.append(_clean(part))
                    found.append(", ".join(context))
                    break
    return found


def job_fields(posting: dict) -> dict:
    """{"url", "ld": le JobPosting, éventuels "workload" et "lang"} → les champs de Job."""
    job = posting["ld"]
    kind = job.get("employmentType")
    identifier = job.get("identifier")
    if isinstance(identifier, dict):
        identifier = identifier.get("value")
    return {
        "title": with_workload(_clean(job["title"]),
                               *workload(posting.get("workload") or "")),
        "url": posting["url"],
        "location": location_text(job),
        # clean_html décode une fois ; _clean rattrape les entités échappées deux fois
        "description": _clean(" ".join(map(clean_html, _texts(job)))),
        "description_markdown": join_markdown(map(html_to_markdown, _texts(job))),
        "posted_at": parse_date(job.get("datePosted")),
        "source_id": str(identifier or urlsplit(posting["url"]).path.rstrip("/")
                         .rsplit("/", 1)[-1]),
        "language": posting.get("lang"),
        "employment_type": ", ".join(kind) if isinstance(kind, list) else kind,
    }


class JsonLdConnector:
    name = "jsonld"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        # Filtre de lieu (keep) seulement quand l'annonce NOMME sa ville (addressLocality) :
        # un employeur multi-sites peut aussi publier hors de Suisse.
        # Une adresse texte sans ville (État de Genève : « Place du
        # Bourg-de-Four 1 ») est gardée : le canton viendra de l'employeur (vue jobs_view).
        postings = []
        for url in listed_links(client, board):
            page = get_html_or_skip(client, url)  # retirée entre la liste et l'annonce : None
            job = json_ld_job_posting(page) if page else None
            if job is None:  # page liée mais qui n'est pas une annonce
                continue
            places = named_localities(job)
            if not places or any(keep(place) for place in places):
                # Sans titre, parse écarte cette annonce seule : ne pas échouer ici pour toutes
                rate = page_workload(_clean(job.get("title") or ""), clean_html(page))
                posting = {"url": url, "ld": job, "workload": rate}
                if not _texts(job):  # rien d'où deviner la langue : celle de la page
                    posting["lang"] = (_HTML_LANG.search(page) or [None, None])[1]
                postings.append(posting)
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        return build_jobs(payload, job_fields)
