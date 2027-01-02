"""Academic Work : faux site (sitemap + pages Next.js), puis vraie fixture."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY
from job_rec_ai.connectors.academicwork import read_advert, text_rows
from job_rec_ai.geo import is_target
from job_rec_ai.http import PoliteClient

FIXTURE = Path(__file__).parent / "fixtures" / "academicwork.json"
SITE = "https://www.aw.example"
BOARD = f"{SITE}/sitemap.xml"
# Un texte long est rangé à part, avec sa longueur en OCTETS : les accents comptent double
LONG_TEXT = ("- Maîtrise de **Python** &amp; SQL\n- Intérêt pour l'IA"
             "\n\n## Notre processus\n\nDeux tests.")


def _advert(ad_id="ABC123", city="Genève", country="CH", **changes):
    return {
        "shortAdvertId": ad_id, "advertTitle": "Analyste IA à 80%", "language": "fr",
        "publishTimestamp": "2026-12-10T07:18:06.764Z",
        "advertText": {
            "leadIn": "Tu aimes l'IA ?", "clientInformation": None,
            "yourNewWorkplace": {"title": "A propos du rôle", "text": "Une banque privée."},
            "workTasks": {"title": "Tâches", "text": "- Analyser  \r\n- Documenter"},
            "requirements": {"title": "Nous cherchons", "text": "$56"}},
        "locations": [{"city": city, "country": country}], "locationCity": city,
        "jobCategory": {"label": "Développement"}, "role": {"label": "Ingénieur en IA"},
        "jobType": {"label": "Mission"}, "workExtent": {"label": "Temps partiel"},
        "summary": {"startDate": {"title": "Date de début", "text": "1. Februar"},
                    "other": None},
        "owningCm": {"name": "Camille Recruteur", "email": "camille@aw.example"},
        **changes}


def _page(advert, long_text=LONG_TEXT):
    """Une page Next.js : les données React en morceaux, coupés n'importe où."""
    flight = ('1:"$Sreact.fragment"\n'
              f"56:T{len(long_text.encode()):x},{long_text}"  # pas de retour à la ligne ensuite
              # une annonce voisine, en résumé : pas de texte, ne doit pas être prise
              '57:["$","$L9",null,{"advert":{"shortAdvertId":"VOISIN"}}]\n'
              f'58:["$","$L55",null,{{"advert":{json.dumps(advert, ensure_ascii=False)}}}]\n')
    cut = flight.index("advertTitle") + 5
    pushes = "".join(f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>"
                     for part in (flight[:cut], flight[cut:]))
    return f"<html><script>self.__next_f.push([0])</script>{pushes}</html>"


def _sitemap(*paths):
    return "<urlset>" + "".join(f"<url>\n<loc>{SITE}{p}</loc>\n</url>" for p in paths) + "</urlset>"


def _client(sleeps, pages, requested=None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-Agent: *\nAllow: /\nDisallow: /api/\n")
        if requested is not None:
            requested.append(path)
        return httpx.Response(200, text=pages[path]) if path in pages else httpx.Response(404)

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_academicwork_fetch_et_parse(sleeps):
    pages = {
        "/sitemap.xml": _sitemap("/entreprises", "/offres-emploi/j/analyste/ABC123",
                                 "/de/offene-stellenangebote/j/analyste/ABC123",  # traduction
                                 "/offres-emploi/j/lyon/LYO001", "/offres-emploi/j/retiree/GONE01"),
        "/offres-emploi/j/analyste/ABC123": _page(_advert()),
        "/offres-emploi/j/lyon/LYO001": _page(_advert("LYO001", "Lyon", "FR")),
    }  # GONE01 : 404, encore dans le sitemap
    connector, requested = REGISTRY["academicwork"], []
    with _client(sleeps, pages, requested) as client:
        payload = connector.fetch(BOARD, "Academic Work", client, keep=is_target)
    # ni la page « entreprises », ni la traduction d'une annonce déjà vue
    assert requested == ["/sitemap.xml", "/offres-emploi/j/analyste/ABC123",
                         "/offres-emploi/j/lyon/LYO001", "/offres-emploi/j/retiree/GONE01"]
    assert "camille" not in json.dumps(payload).lower()  # contact du recruteur non archivé

    (job,) = connector.parse(payload)  # Lyon écarté
    assert (job.title, job.company, job.location, job.source_id, job.language) == (
        "Analyste IA à 80%", "Academic Work", "Genève, CH", "ABC123", "fr")
    assert str(job.url) == f"{SITE}/offres-emploi/j/analyste/ABC123"
    assert job.posted_at == date(2026, 12, 10)
    assert job.employment_type == "Temps partiel, Mission"
    assert job.category == "Développement / Ingénieur en IA"
    assert job.description_markdown == (
        "Tu aimes l'IA ?\n\n## A propos du rôle\n\nUne banque privée.\n\n"
        "## Tâches\n\n- Analyser\n- Documenter\n\n"
        "## Nous cherchons\n\n- Maîtrise de **Python** & SQL\n- Intérêt pour l'IA\n\n"
        "## Notre processus\n\nDeux tests.\n\n- Date de début : 1. Februar")
    assert "Maîtrise de Python & SQL" in job.description  # ni ** ni &amp; pour BM25


def test_academicwork_texte_long_en_octets():
    # Deux textes de suite, sans retour à la ligne entre eux : seule la longueur les sépare
    assert text_rows("a:T3,é\n" + 'b:T5,c:T1,d:["x"]\n') == {"a": "é\n", "b": "c:T1,"}


def test_academicwork_reference_inconnue_et_dollar():
    advert = _advert(advertTitle="$$ Trader", locationCity="$99:props:city")
    read = read_advert(_page(advert))
    assert read["advertTitle"] == "$ Trader"  # React double un « $ » initial
    assert read["locationCity"] is None


def test_academicwork_lieux():
    connector = REGISTRY["academicwork"]

    def location(**changes):
        payload = {"ats": "academicwork", "company": "Academic Work", "board": BOARD, "postings": [
            {"url": f"{SITE}/j/x/ABC123", "advert": _advert(**changes)}]}
        return connector.parse(payload)[0].location

    places = [{"city": c, "country": "CH"} for c in ("Zurich", "Zürich ", "Kloten")]
    assert location(locations=places) == "Zürich, CH / Kloten, CH"
    assert location(locations=[], locationCity="Carouge GE") == "Carouge GE, CH"


@pytest.mark.parametrize("pages", [
    {"/sitemap.xml": _sitemap("/entreprises")},  # plus aucune annonce listée
    {"/sitemap.xml": _sitemap("/offres-emploi/j/analyste/ABC123"),
     "/offres-emploi/j/analyste/ABC123": "<html>nouveau site</html>"},
])
def test_academicwork_site_change_erreur_explicite(sleeps, pages):
    # Une collecte vide expirerait toutes les offres de l'agence
    with _client(sleeps, pages) as client, pytest.raises(ValueError, match="aucune annonce"):
        REGISTRY["academicwork"].fetch(BOARD, "Academic Work", client, keep=is_target)


def test_academicwork_parse_vraie_fixture():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    jobs = REGISTRY["academicwork"].parse(payload)
    assert len(jobs) == len(payload["postings"]) == 5
    assert {j.language for j in jobs} == {"fr", "de", "en"}
    for job in jobs:
        assert len(job.description) > 500 and job.posted_at and is_target(job.location)
        assert job.description_markdown.count("\n## ") >= 3
        assert "**" not in job.description and "\\" not in job.description_markdown
    assert "owningCm" not in FIXTURE.read_text(encoding="utf-8")
