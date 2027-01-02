"""Connecteur Johdi Suite : l'ATS jurassien derrière les offres de l'Hôpital du Jura.

Le site de l'employeur intègre un widget, dont la page porte la clé du client
(data-company-hash-key) et le canal de publication (data-flow). Le widget interroge :
    GET https://ats.johdisuite.ch/api/company/<clé>/publicationFlows/<canal>/offers/fr
    GET https://ats.johdisuite.ch/api/company/<clé>/publicationFlows/<canal>/offer/<id>/fr
Le board est la page de l'employeur : la clé y est relue à chaque collecte. Une annonce n'a pas
de page à elle : son adresse est celle du widget (<board>#/offer/<id>/<slug>).
"""

from bs4 import BeautifulSoup

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    parse_date,
    with_workload,
)
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown, join_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html

API = "https://ats.johdisuite.ch/api/company"
# Ce que lit parse : ni le nom ni le téléphone du contact ne sont archivés
_ARCHIVED = ("id", "title", "contract_type", "work_place", "city", "activity_from",
             "activity_to", "publication_date", "introduction", "description")
_TEXT = ("introduction", "description")


class JohdiConnector:
    name = "johdi"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        widget = BeautifulSoup(client.get_html(board), "html.parser").find(
            attrs={"data-company-hash-key": True})
        if widget is None:
            raise ValueError(f"pas de widget Johdi dans {board}")
        api = (f"{API}/{widget['data-company-hash-key']}/publicationFlows/"
               f"{widget.get('data-flow') or 'web'}")
        postings = []
        for offer in client.get_json(f"{api}/offers/fr"):
            place = ", ".join(p for p in (offer.get("city") or offer.get("work_place"),
                                          offer.get("canton")) if p)
            if keep(place):
                detail = client.get_json(f"{api}/offer/{offer['id']}/fr")
                postings.append({key: detail.get(key) for key in _ARCHIVED}
                                | {"slug": offer["slug"], "place": place})
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(offer: dict) -> dict:
            return {
                "title": with_workload(offer["title"], offer["activity_from"],
                                       offer["activity_to"]),
                "url": f"{payload['board']}#/offer/{offer['id']}/{offer['slug']}",
                "location": offer["place"],
                "description": " ".join(clean_html(offer[k]) for k in _TEXT if offer.get(k)),
                "description_markdown": join_markdown(html_to_markdown(offer[k])
                                                      for k in _TEXT if offer.get(k)),
                "posted_at": parse_date(offer["publication_date"]),
                "source_id": str(offer["id"]),
                "employment_type": offer.get("contract_type"),
            }

        return build_jobs(payload, to_fields)
