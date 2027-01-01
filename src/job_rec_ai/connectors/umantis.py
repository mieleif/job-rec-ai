"""Connecteur Umantis (Abacus Umantis) : l'ATS de nombreux employeurs suisses alémaniques.

Chaque client a son site (recruitingapp-<n>.umantis.com, ou son propre domaine), sans API
publique ni JSON-LD ; on lit le HTML :
    GET <board>                            la liste, par pages de 10 (le lien de la page
                                           suivante est dans data-pagination-next-href)
    GET /Vacancies/<id>/Description/<n>    l'annonce
La page d'une annonce est un gabarit choisi par le client : le texte est pris dans les blocs
standard d'Umantis quand ils existent, sinon dans le corps de la page débarrassé du gabarit.
Le lieu n'a pas de champ fixe non plus : il se lit dans la ligne de la liste (« Lugano, CH »),
ou dans la carte Google de l'annonce. À défaut, l'offre est gardée sans lieu : le canton
vient de l'employeur (vue jobs_view).
"""

import logging
import re
from urllib.parse import unquote_plus, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    get_html_or_skip,
    page_workload,
    with_workload,
)
from job_rec_ai.families import workload
from job_rec_ai.geo import canton_of
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

log = logging.getLogger(__name__)
MAX_PAGES = 100  # 1 000 offres
_AD = re.compile(r"^/Vacancies/(\d+)/Description/\d+$")
# « online seit: 18.12.2026 », « Online da: 30.12.2026 » (la langue est celle du site)
_ONLINE = re.compile(r"online\s+(?:seit|da|depuis|since)\s*:?\s*(\d{2})\.(\d{2})\.(\d{4})", re.I)
_DATE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_MAP_PLACE = re.compile(r"!2s([^!]+)")  # le nom du lieu dans une carte Google intégrée
_EMPTY = "Keine Details erfasst"  # une annonce listée mais jamais rédigée
_NOISE = ["script", "style", "noscript", "nav", "header", "footer", "form", "iframe", "button"]


def _iso(match: re.Match | None) -> str | None:
    return "-".join(reversed(match.groups())) if match else None


def list_page(html: str, page_url: str) -> tuple[dict[str, dict], str | None]:
    """({id: {url, title, location, posted}}, URL de la page suivante) d'une page de liste."""
    soup = BeautifulSoup(html, "html.parser")
    ads = {}
    for link in soup.find_all("a", href=True):
        url = urljoin(page_url, link["href"])
        match, title = _AD.match(urlsplit(url).path), link.get_text(" ", strip=True)
        if not match or not title or match.group(1) in ads:
            continue  # le deuxième lien de la ligne est le bouton « postuler »
        row = link.find_parent("tr") or link.parent
        texts = [t.strip(" |\xa0") for t in row.stripped_strings]
        # « Domaine : … » n'est pas un lieu ; le plus précis est écrit en dernier
        places = [t for t in texts if t != title and ":" not in t and canton_of(t)]
        ads[match.group(1)] = {"url": url, "title": title,
                               "location": places[-1] if places else "",
                               "posted": _iso(_ONLINE.search(" ".join(texts)))}
    following = soup.find(attrs={"data-pagination-next-href": True})
    target = following["data-pagination-next-href"].split("#")[0] if following else ""
    return ads, urljoin(page_url, target) if target else None


def listed_ads(client: PoliteClient, board: str) -> dict[str, dict]:
    ads, page_url = {}, board
    for _ in range(MAX_PAGES):
        found, following = list_page(client.get_html(page_url), board)
        new = {key: ad for key, ad in found.items() if key not in ads}
        ads |= new
        # après la dernière page, Umantis ressert la première
        if not new or not following:
            break
        page_url = following
    else:
        log.warning("%s : arrêt après %d pages, il en reste", board, MAX_PAGES)
    return ads


def _advert(soup: BeautifulSoup) -> list[Tag]:
    """Les morceaux de page qui portent le texte de l'annonce."""
    blocks = soup.select("#maincontent .showblock_textblock")
    if blocks:  # gabarit standard ; le bloc « Kontakt » (nom, e-mail) n'est pas archivé
        return [b for b in blocks if not b.select_one("a[href^='mailto:']")
                and not _ONLINE.search(b.get_text(" ", strip=True))]
    body = soup.body or soup
    for contact in body.select("#contact, .contact-card__content"):
        contact.decompose()
    return [body]


def read_ad(html: str) -> dict:
    """{html, place, posted} d'une page d'annonce."""
    soup = BeautifulSoup(html, "html.parser")
    published = soup.find("meta", attrs={"property": "article:published_time"})
    posted = _iso(_DATE.search(published.get("content", ""))) if published else None
    posted = posted or _iso(_ONLINE.search(soup.get_text(" ", strip=True)))
    maps = (_MAP_PLACE.search(unquote_plus(frame["src"]))
            for frame in soup.find_all("iframe", src=True) if "google.com/maps" in frame["src"])
    place = next((m.group(1) for m in maps if m), "")
    for tag in soup.find_all(_NOISE):
        tag.decompose()
    return {"html": "\n".join(map(str, _advert(soup))), "place": place, "posted": posted}


class UmantisConnector:
    name = "umantis"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        ads = listed_ads(client, board)
        if not ads:  # une collecte vide expirerait toutes les offres de l'employeur
            raise ValueError(f"aucune annonce dans {board}")
        postings, tried, readable = [], 0, 0
        for key, ad in ads.items():
            if ad["location"] and not keep(ad["location"]):
                continue
            tried += 1
            page = get_html_or_skip(client, ad["url"])
            if page is None:
                continue
            readable += 1
            detail = read_ad(page)
            if _EMPTY in detail["html"]:
                continue
            location = ", ".join(p for p in (detail["place"], ad["location"]) if p)
            postings.append({"id": key, "url": ad["url"], "title": ad["title"],
                             "location": location, "posted": ad["posted"] or detail["posted"],
                             "html": detail["html"]})
        if tried and not readable:  # toutes refusées : même raison que la liste vide
            raise ValueError(f"aucune des {tried} annonces de {board} n'est lisible")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(posting: dict) -> dict:
            description = clean_html(posting["html"])
            rate = page_workload(posting["title"], description)
            return {
                "title": with_workload(posting["title"], *workload(rate or "")),
                "url": posting["url"],
                "location": posting["location"],
                "description": description,
                "description_markdown": html_to_markdown(posting["html"]),
                "posted_at": posting["posted"],
                "source_id": posting["id"],
            }

        return build_jobs(payload, to_fields)
