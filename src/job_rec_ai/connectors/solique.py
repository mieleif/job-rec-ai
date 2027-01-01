"""Connecteur Solique (live.solique.ch) : l'ATS suisse du canton de Zurich, d'ISS, de Manor…

    GET <site>/sitemap-<client>.xml            toutes les annonces, avec <lastmod>
    GET <site>/<client>/job/details/<id>       l'annonce
Beaucoup d'annonces portent un JobPosting en JSON-LD : on le lit comme le connecteur jsonld.
Mais certains modèles de page n'en ont pas (canton de Zurich, 01.01.2027 : deux annonces sur
trois). Pour celles-là : titre dans <h1>, lieu (icône « Arbeitsort » ou .job-location) s'il y est,
texte dans le bloc principal. Sans lieu, le canton vient de l'employeur (vue jobs_view).
Le board est l'adresse du client : https://live.solique.ch/ktzh. Les clients de l'ancienne
génération n'ont pas de sitemap (404) : le board est alors leur page de liste, qui contient
toutes les annonces, sans date : https://live.solique.ch/KSW/de/internet/.
"""

import html
import re
from urllib.parse import urljoin, urlsplit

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
from job_rec_ai.connectors.jsonld import job_fields, named_localities
from job_rec_ai.connectors.schema_org import json_ld_job_posting
from job_rec_ai.families import workload
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

_ENTRY = re.compile(r"<loc>([^<]+/job/details/[^<]+)</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?")
_LINK = re.compile(r'href="([^"]*job/details/[^"]+)"')
# Ce qui n'est pas l'annonce : boutons, partage, autres offres, et le contact nominatif du
# recruteur, qu'on n'archive pas
_NOISE = ("script, style, noscript, nav, header, footer, form, iframe, h1, [class*=footer], "
          "[class*=more-jobs], [class*=share], [class*=modal], [class*=contact]")
_SHORT = 200  # caractères : en dessous, ce n'est pas le texte d'une annonce
# Le bloc principal selon le modèle ; .wrapper-mobile le répète
_BODY = "#main, .main, #wrapper, .wrapper, .content"


def page_fields(raw: str) -> dict | None:
    """Une annonce sans JSON-LD → {"title", "location", "body"} ; None si ce n'en est pas une."""
    soup = BeautifulSoup(raw, "html.parser")
    heading = soup.find("h1")
    marker = soup.select_one("img[alt=Arbeitsort], .job-location")
    place = marker.find_next(string=re.compile(r"\w")) if marker else None
    title = heading.get_text(" ", strip=True) if heading else ""
    location = place.strip() if place else ""
    for tag in soup.select(_NOISE):
        tag.decompose()
    body = soup.select_one(_BODY)
    if not title or body is None or not body.get_text(strip=True):
        return None
    return {"title": title, "location": location, "body": str(body)}


def texts(body: str) -> dict:
    return {"description": clean_html(body), "description_markdown": html_to_markdown(body)}


class SoliqueConnector:
    name = "solique"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        parts = urlsplit(board)
        account = parts.path.strip("/")
        if "/" in account:  # page de liste
            source = board
            links = _LINK.findall(client.get_html(source))
            entries = [(urljoin(source, link), "") for link in dict.fromkeys(links)]
        else:
            source = f"{parts.scheme}://{parts.netloc}/sitemap-{account}.xml"
            entries = _ENTRY.findall(client.get_html(source))
        if not entries:
            raise ValueError(f"aucune annonce dans {source}")
        postings, readable, unreadable = [], 0, 0
        for url, lastmod in entries:
            url = html.unescape(url)
            raw = get_html_or_skip(client, url)  # retirée mais encore dans le sitemap : None
            if raw is None:
                continue
            if job := json_ld_job_posting(raw):
                readable += 1
                places = named_localities(job)
                if not places or any(keep(place) for place in places):
                    posting = {"url": url, "ld": job,
                               "workload": page_workload(job.get("title") or "", clean_html(raw))}
                    # Parfois la « description » du JSON-LD n'est que le titre : texte de la page
                    if (len(job.get("description") or "") < _SHORT
                            and (page := page_fields(raw))):
                        posting["body"] = page["body"]
                    postings.append(posting)
            elif page := page_fields(raw):
                readable += 1
                # Commune inconnue de geo : gardée quand même, le client n'est pas filtrable
                # autrement et ses annonces sans balisage sont toutes en Suisse
                postings.append({"url": url, "lastmod": lastmod, **page,
                                 "workload": page_workload(page["title"], clean_html(raw))})
            else:
                unreadable += 1
        # Un gabarit inconnu ferait expirer en silence des offres en ligne : plutôt une erreur
        if not readable or unreadable * 5 > len(entries):
            raise ValueError(f"{unreadable} annonces illisibles sur {len(entries)} dans {source}")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(posting: dict) -> dict:
            if "ld" in posting:
                fields = job_fields(posting)
                if "body" in posting:
                    fields |= texts(posting["body"])
                return fields
            return {
                "title": with_workload(posting["title"],
                                       *workload(posting.get("workload") or "")),
                "url": posting["url"],
                "location": posting["location"],
                **texts(posting["body"]),
                "posted_at": parse_date(posting["lastmod"]),
                "source_id": urlsplit(posting["url"]).path.rsplit("/", 1)[-1],
            }

        return build_jobs(payload, to_fields)
