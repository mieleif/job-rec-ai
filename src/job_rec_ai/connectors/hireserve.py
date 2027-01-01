"""Connecteur Hireserve : l'ATS derrière recrutement.chuv.ch.

La page d'accueil du site carrière remplit sa liste avec un flux JSON :
    GET <site>/utf8/ic_job_feeds.feed_engine?p_web_site_id=<n>&…   toutes les offres
    GET <site>/vacancy/<titre>-<id>.html                           l'annonce
Le flux donne le lieu, le contrat et le taux sous forme de « classifications » nommées, mais
pas le texte. Il donne aussi le nom, l'e-mail et le téléphone du recruteur : on ne les
archive pas. Le board porte le numéro du site : https://recrutement.chuv.ch#site=5352.
"""

import json
import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    get_html_or_skip,
    parse_date,
    with_workload,
)
from job_rec_ai.families import workload
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

# Dans la page : l'encadré des classifications (déjà dans le flux), les boutons
_NOISE = "h1, .job_classifications, .links, script, style, img"


def _cp1252(text: str) -> str:
    """Les apostrophes et tirets de Word, annoncés en ISO-8859-1 (« l\\x92unité » → « l’unité »)."""
    return re.sub(r"[\x80-\x9f]", lambda c: c[0].encode("latin-1").decode("cp1252", "ignore"), text)


def facts_of(job: dict) -> dict[str, str]:
    """{« Lieu »: « Lausanne », « Taux d'activité »: « 80% »…} des classifications remplies."""
    facts = {}
    for item in (job.get("classifications") or {}).values():
        values = [(v.get("class_val") or "").strip() for v in item.get("values") or []]
        if any(values):
            facts[item["name"]] = ", ".join(v for v in values if v)
    return facts


def advert_html(page: str) -> str | None:
    advert = BeautifulSoup(_cp1252(page), "html.parser").select_one(".job_description")
    if advert is None:
        return None
    for tag in advert.select(_NOISE):
        tag.decompose()
    return str(advert)


class HireserveConnector:
    name = "hireserve"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        parts = urlsplit(board)
        site_id = parse_qs(parts.fragment)["site"][0]
        feed = client.get_html(
            f"{parts.scheme}://{parts.netloc}/utf8/ic_job_feeds.feed_engine",
            params={"p_web_site_id": site_id, "p_published_to": "WWW", "p_language": "DEFAULT",
                    "p_direct": "Y", "p_format": "MOBILE"})
        jobs = json.loads(feed, strict=False)["jobs"]  # retours à la ligne bruts
        postings, readable = [], 0
        for job in jobs:
            facts = facts_of(job)
            if not keep(facts.get("Lieu")):
                continue
            page = get_html_or_skip(client, job["weblink"])
            html = advert_html(page) if page else None
            if html is None:
                continue
            readable += 1
            published = ((job.get("publication") or {}).get("internet") or {}).get("publish_date")
            postings.append({"id": job["id"], "refno": job.get("refno"),
                             "title": _cp1252(job["title"]), "url": job["weblink"],
                             "facts": facts, "published": published,
                             "html": html})
        if not readable:
            raise ValueError(f"aucune annonce lisible sur {board} ({len(jobs)} dans le flux)")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(posting: dict) -> dict:
            facts = posting["facts"]
            low, high = workload(facts.get("Taux d'activité") or "")
            return {
                "title": with_workload(posting["title"], low, high),
                "url": posting["url"],
                "location": f"{facts['Lieu']}, CH",
                "description": clean_html(posting["html"]),
                "description_markdown": html_to_markdown(posting["html"]),
                "posted_at": parse_date(posting["published"]),
                "source_id": posting.get("refno") or str(posting["id"]),
                "employment_type": facts.get("Type de contrat"),
                "category": facts.get("Catégorie professionnelle"),
            }

        return build_jobs(payload, to_fields)
