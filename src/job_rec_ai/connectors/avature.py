"""Connecteur Avature : le site carrière hébergé de TotalEnergies (et de HSBC, Takeda…).

Ni API publique ni balisage JobPosting : on lit le gabarit HTML standard d'Avature.
    GET <board>                          la recherche, filtrée par pays dans son URL
    GET <board>&jobOffset=20             les pages suivantes (lien « paginationNextLink »)
    GET …/JobDetail/<titre>/<id>         l'annonce : des encadrés « article--details »
Le premier encadré, sans titre, donne les faits (pays, ville, contrat…) ; les suivants sont les
sections de l'annonce. La date de publication n'est que dans la liste.
Les libellés suivent la langue de l'interface, fixée par l'URL du board (fr_FR, en_US).
Un gabarit peut changer : plus aucune annonce lisible = erreur, pas une collecte vide qui
expirerait toutes les offres.
"""

import logging
import re
from datetime import date, datetime
from html import escape
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from job_rec_ai.connectors.base import LocationFilter, build_jobs, envelope, get_html_or_skip
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html, normalize

MAX_PAGES = 60
log = logging.getLogger(__name__)

# Libellés des faits qui ont leur propre champ dans Job, en français et en anglais
_LABELS = {"pays": "country", "country": "country", "ville": "city", "city": "city",
           "type de contrat": "contract", "type of contract": "contract",
           "domaine": "domain", "domain": "domain"}
_JOB_PATH = re.compile(r"/JobDetail/(?:[^/]+/)?(\d+)/?$")


def _text(tag: Tag | None) -> str:
    return tag.get_text(" ", strip=True) if tag else ""


def read_list(html: str, page_url: str) -> tuple[list[dict], str | None]:
    """Les offres d'une page de résultats (url, title, posted), et la page suivante éventuelle."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for article in soup.select(".article--result"):
        link = article.select_one("h3 a[href]")
        if link and _JOB_PATH.search(urlsplit(link["href"]).path):
            rows.append({"url": urljoin(page_url, link["href"]), "title": _text(link),
                         "posted": _text(article.select_one(".list-item-jobCreationDate"))})
    following = soup.select_one("a.paginationNextLink[href]")
    return rows, urljoin(page_url, following["href"]) if following else None


def read_advert(html: str) -> dict | None:
    """{"facts": [[libellé, valeur]], "sections": [[titre, HTML]]} ; None si rien de lisible."""
    facts, sections = [], []
    for article in BeautifulSoup(html, "html.parser").select(".article--details"):
        # Le pied de page présente l'entreprise, pareil partout et en français même quand
        # l'annonce est en anglais : il fausserait la langue et la recherche
        if article.find_parent(class_="section__about"):
            continue
        heading = _text(article.select_one(".article__header__text__title"))
        for entry in article.select(".article__content__view__field"):
            label = _text(entry.select_one(".article__content__view__field__label"))
            value = entry.select_one(".article__content__view__field__value")
            if value is None or not _text(value):
                continue
            if heading:
                sections.append([heading, value.decode_contents().strip()])
                heading = ""  # un titre ne sert qu'une fois
            elif label:
                facts.append([label, _text(value)])
            elif sections:  # la suite, sans titre, de la section précédente
                sections[-1][1] += value.decode_contents().strip()
    return {"facts": facts, "sections": sections} if facts and sections else None


def _facts(advert: dict) -> tuple[dict[str, str], list[list[str]]]:
    """Les faits qui ont leur champ dans Job, et les autres (expérience, société…)."""
    known, others = {}, []
    for label, value in advert["facts"]:
        if key := _LABELS.get(normalize(label)):
            known[key] = value
        else:
            others.append([label, value])
    return known, others


def _location(advert: dict) -> str:
    """« GENEVE » + « Suisse » → « Geneve, Suisse »."""
    known, _ = _facts(advert)
    city = known.get("city", "")
    return ", ".join(p for p in (city.title() if city.isupper() else city,
                                 known.get("country")) if p)


def _date(text: str | None) -> date | None:
    """« 24-12-2026 » → date ; None si illisible."""
    try:
        return datetime.strptime(text or "", "%d-%m-%Y").date()
    except ValueError:
        return None


class AvatureConnector:
    name = "avature"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        rows, page_url, visited = {}, board, set()
        while page_url and page_url not in visited:
            if len(visited) == MAX_PAGES:
                log.warning("%s : arrêt après %d pages, il en reste", board, MAX_PAGES)
                break
            visited.add(page_url)
            found, page_url = read_list(client.get_html(page_url), page_url)
            for row in found:
                rows.setdefault(row["url"], row)
        if not rows:
            raise ValueError(f"aucune annonce dans {board}")

        postings, readable = [], 0
        for row in rows.values():
            page = get_html_or_skip(client, row["url"])  # retirée depuis la liste : None
            advert = read_advert(page) if page else None
            # Sans lieu, tout serait filtré sans bruit (libellés changés ?) : illisible
            if advert is None or not _location(advert):
                if page:
                    log.warning("pas d'annonce lisible dans %s", row["url"])
                continue
            readable += 1
            if keep(_location(advert)):
                postings.append({**row, **advert})
        if not readable:
            raise ValueError(f"aucune annonce lisible depuis {board} : le site a changé ?")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(posting: dict) -> dict:
            known, others = _facts(posting)
            content = "".join(f"<h2>{escape(title)}</h2>{body}"
                              for title, body in posting["sections"])
            if others:
                # Un paragraphe, pas une liste : elle se collerait aux puces du profil
                lines = "<br>".join(f"{escape(label)} : {escape(value)}"
                                    for label, value in others)
                content += f"<p>{lines}</p>"
            return {
                "title": posting["title"],
                "url": posting["url"],
                "location": _location(posting),
                "description": clean_html(content),
                "description_markdown": html_to_markdown(content),
                "posted_at": _date(posting.get("posted")),
                "source_id": _JOB_PATH.search(urlsplit(posting["url"]).path).group(1),
                "employment_type": known.get("contract"),
                "category": known.get("domain"),
            }

        return build_jobs(payload, to_fields)
