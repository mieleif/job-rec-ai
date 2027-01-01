"""Connecteur Prospective (prospective.ch) : l'ATS suisse derrière jobs.helvetia.com.

Le site carrière est une application JavaScript qui interroge une API publique :
    GET https://ohws.prospective.ch/public/v1/medium/<medium>/jobs?lang=fr&limit=200&offset=N
    → {"total": 156, "jobs": [{"id", "viewkey", "title", "szas": {...}, "attributes": {...}}]}
Les champs « sza_* » sont structurés : ville, NPA, pays, introduction, tâches, exigences,
domaine d'activité, taux… Le texte reste dans la langue de l'annonce (lang ne traduit que
les libellés). L'annonce publique vit à https://ohws.prospective.ch/public/v1/jobs/<viewkey>.
La date de publication est `start_date`, le début de la mise en ligne. Le board est l'URL du
« medium » (le canal de publication : Helvetia Suisse = 1005736). Pour le trouver : c'est le
numéro « careercenter/<id> » du HTML de la page d'accueil du site carrière ou de sa page
/jobabo (pas le numéro « directlink » des annonces). Chez certains clients l'API répond 400
(CSS, canton de Berne) : leurs annonces sont balisées en JSON-LD, le connecteur jsonld les lit.
"""

from html import unescape
from itertools import zip_longest

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    paginate,
    parse_date,
    with_workload,
)
from job_rec_ai.geo import is_switzerland
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown, join_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

PAGE_SIZE = 200
MAX_PAGES = 20
JOB_PAGE = "https://ohws.prospective.ch/public/v1/jobs"
# Les blocs de texte de l'annonce, dans l'ordre de lecture
_TEXT = ("sza_introduction", "sza_tasks", "sza_requirements", "sza_offer",
         "sza_company_profil")


def _place(szas: dict, field: str) -> str:
    """« Rheinfelden, CH-4310 » : le NPA situe aussi une commune inconnue de geo. Plusieurs
    sites sont séparés par « ; » (« Bruderholz;Liestal », « 4101;4410 »)."""
    swiss = is_switzerland(szas.get(f"{field}.country"))
    cities = (szas.get(f"{field}.city") or "").split(";")
    codes = (szas.get(f"{field}.zip") or "").split(";")
    places = []
    for city, code in zip_longest(cities, codes, fillvalue=""):
        city, code = city.strip(), code.strip()
        places.append(", ".join(p for p in (city, f"CH-{code}" if code and swiss else code) if p))
    return " / ".join(p for p in places if p)


def location_of(szas: dict) -> str:
    """Le lieu de l'annonce, à défaut le lieu de travail (« sza_workplace ») : l'hôpital
    universitaire de Bâle ne remplit que le second."""
    return _place(szas, "sza_location") or _place(szas, "sza_workplace")


def _fetch_jobs(client: PoliteClient, board: str) -> list[dict]:
    def page(offset: int) -> tuple[list, int]:
        data = client.get_json(f"{board.rstrip('/')}/jobs",
                               params={"lang": "fr", "limit": PAGE_SIZE, "offset": offset})
        return data.get("jobs", []), data.get("total", 0)

    return list(paginate(page, PAGE_SIZE, MAX_PAGES))


def _texts(szas: dict) -> list[str]:
    return [szas[k] for k in _TEXT if szas.get(k)]


def texts_by_reference(client: PoliteClient, board: str) -> dict[str, list[str]]:
    """{code de référence: blocs de texte HTML} du medium, pour un employeur dont le site
    carrière ne publie que les titres (Coop). Le code est celui de son ATS : même annonce."""
    found = {}
    for job in _fetch_jobs(client, board):
        szas = job.get("szas") or {}
        if (code := szas.get("sza_reference_code")) and (texts := _texts(szas)):
            found[str(code).strip()] = texts
    return found


class ProspectiveConnector:
    name = "prospective"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        postings = [job for job in _fetch_jobs(client, board)
                    if keep(location_of(job.get("szas") or {}))]
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(job: dict) -> dict:
            szas = job.get("szas") or {}
            return {
                # Titres parfois échappés (V-ZUG : « Umbau &amp; Retouren »)
                "title": with_workload(unescape(szas.get("sza_title") or job["title"]),
                                       szas.get("sza_pensum.min"), szas.get("sza_pensum.max")),
                "url": f"{JOB_PAGE}/{job['viewkey']}",
                "location": location_of(szas),
                "description": " ".join(map(clean_html, _texts(szas))),
                "description_markdown": join_markdown(map(html_to_markdown, _texts(szas))),
                # La langue de l'annonce (lang=fr de la requête ne traduit que les libellés)
                "language": job.get("language"),
                "posted_at": parse_date(job.get("start_date")),
                "source_id": str(job["id"]),
                "employment_type": szas.get("sza_pensum"),
                "category": szas.get("sza_field_of_activity"),
                "level": szas.get("sza_role"),
            }

        return build_jobs(payload, to_fields)
