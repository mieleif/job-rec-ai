"""Connecteur du Kantonsspital Baden : le site de l'hôpital, et non son Workday.

Les candidatures passent par Workday, que nous savons lire, mais Workday répond à notre
serveur par un défi anti-robot (PROGRESS.md, 02.12.2026). L'hôpital publie les mêmes annonces
sur son propre site, dont le robots.txt autorise les robots et annonce un sitemap :
    GET https://www.kantonsspitalbaden.ch/sitemap.xml       toutes les pages, dont /jobs/<titre>
    GET https://www.kantonsspitalbaden.ch/jobs/<titre>      l'annonce
Le site est un Next.js : l'annonce est lue dans les données transmises à React, comme chez
Academic Work. Plus aucune annonce lisible : erreur, pas une collecte vide.
"""

import html
import json
import logging
import re

from job_rec_ai.connectors.academicwork import flight_data, resolve, text_rows
from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    get_html_or_skip,
    parse_date,
)
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown, join_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

log = logging.getLogger(__name__)
_ENTRY = re.compile(r"<loc>\s*([^<\s]+/jobs/[^<\s]+)\s*</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?")
_DECODER = json.JSONDecoder()
_TEXT = ("intro", "tasks", "profile")
# Ce que lit parse : les contacts RH de la page ne sont pas archivés
_ARCHIVED = ("title", "location", "workday_id", *_TEXT)


def read_job(page: str) -> dict | None:
    """L'annonce de la page ; None si elle n'en porte pas. Les autres objets « node--job »
    sont des résumés d'annonces voisines, sans texte."""
    flight = flight_data(page)
    for match in re.finditer(r'\{"type":"node--job"', flight):
        try:
            job, _ = _DECODER.raw_decode(flight, match.start())
        except json.JSONDecodeError:
            continue
        if "tasks" in job:
            kept = {key: job.get(key) for key in _ARCHIVED}
            kept["group"] = (job.get("job_group") or {}).get("name")
            return resolve(kept, text_rows(flight))
    return None


class KsbConnector:
    name = "ksb"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        postings, readable = [], 0
        for url, lastmod in _ENTRY.findall(client.get_html(board)):
            url = html.unescape(url)
            page = get_html_or_skip(client, url)
            job = read_job(page) if page else None
            if job is None:
                continue
            readable += 1
            if keep(job["location"]):
                postings.append({"url": url, "lastmod": lastmod, **job})
        if not readable:
            raise ValueError(f"aucune annonce lisible dans {board}")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(job: dict) -> dict:
            return {
                "title": job["title"],
                "url": job["url"],
                "location": f"{job['location']}, CH",
                "description": " ".join(clean_html(job[k]) for k in _TEXT if job.get(k)),
                "description_markdown": join_markdown(html_to_markdown(job[k])
                                                      for k in _TEXT if job.get(k)),
                # Pas de date de publication sur la page : la dernière modification
                "posted_at": parse_date(job["lastmod"]),
                "source_id": job.get("workday_id"),
                "category": job.get("group"),
            }

        return build_jobs(payload, to_fields)
