"""Solique : annonces avec JSON-LD, annonces sans balisage, puis vraie fixture."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY
from job_rec_ai.geo import is_target
from job_rec_ai.http import PoliteClient

FIXTURE = Path(__file__).parent / "fixtures" / "solique.json"
SITE = "https://live.solique.example"


def ld(city, country="CH"):
    job = {"@type": "JobPosting", "title": "Allrounder", "description": "<p>Lager</p>",
           "datePosted": "2026-12-14", "identifier": {"value": "77"},
           "jobLocation": {"address": {"addressLocality": city, "addressCountry": country}}}
    return f'<script type="application/ld+json">{json.dumps(job)}</script>'


PLAIN = """<html><head><title>x</title></head><body><nav>menu</nav><div class="main">
<h1>Lehrstelle Betriebsunterhalt</h1><img alt="Arbeitsort"> <p>Wila</p>
<div class="tasks"><ul><li>Deine <b>Aufgaben</b></li></ul></div>
<div class="contact-container">Erika Muster, 044 000 00 00</div>
<div class="more-jobs-container">Weitere Stellen</div></div></body></html>"""
PAGES = {"1": ld("Zürich"), "2": PLAIN, "3": ld("Wien", "AT"), "4": "<html><body>x</body></html>",
         "5": ld("Wien", "AT")}


def crawl(pages, sleeps):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/sitemap-acme.xml":
            return httpx.Response(200, text=f"<url><loc>{SITE}/acme/de/</loc></url>" + "".join(
                f"<url><loc>{SITE}/acme/job/details/{n}</loc><lastmod>2026-12-25</lastmod></url>"
                for n in [*pages, "404"]))
        page = pages.get(path.rsplit("/", 1)[-1])
        return httpx.Response(200, text=page) if page else httpx.Response(404)

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        return REGISTRY["solique"].fetch(f"{SITE}/acme", "Acme", client, keep=is_target)


def test_avec_et_sans_json_ld(sleeps):
    payload = crawl(PAGES, sleeps)  # sans Vienne, ni la page vide, ni l'annonce retirée
    marked, plain = REGISTRY["solique"].parse(payload)
    assert (marked.title, marked.location, marked.source_id) == ("Allrounder", "Zürich, CH", "77")
    assert (plain.title, plain.location, plain.posted_at, plain.source_id) == (
        "Lehrstelle Betriebsunterhalt", "Wila", date(2026, 12, 25), "2")
    assert "Deine Aufgaben" in plain.description
    assert "Muster" not in json.dumps(payload)  # contact du recruteur : jamais archivé
    assert "Weitere Stellen" not in plain.description


def test_gabarit_avec_bloc_job_location(sleeps):
    page = ("<div id='main'><div class='job-location'><a>Regensdorf</a></div><h1>Aufseher:in</h1>"
            "<div>Pensum 80 - 100%</div>"
            "<div>Aufgaben</div></div>")
    [job] = REGISTRY["solique"].parse(crawl({"1": page}, sleeps))
    assert (job.title, job.location) == ("Aufseher:in 80-100%", "Regensdorf")
    assert "Aufgaben" in job.description


def test_json_ld_sans_texte(sleeps):
    page = ld("Zürich") + "<div id='main'><h1>Allrounder</h1><p>Aufgaben im Lager</p></div>"
    [job] = REGISTRY["solique"].parse(crawl({"1": page}, sleeps))
    assert "Aufgaben im Lager" in job.description and job.location == "Zürich, CH"


def test_page_de_liste_sans_sitemap():
    def handler(request: httpx.Request) -> httpx.Response:
        listing = '<a href="job/details/1">x</a><a href="job/details/1">x</a>'
        pages = {"/robots.txt": "", "/acme/de/internet/": listing,
                 "/acme/de/internet/job/details/1": PLAIN}
        return httpx.Response(200, text=pages[request.url.path])

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda s: None) as client:
        payload = REGISTRY["solique"].fetch(f"{SITE}/acme/de/internet/", "Acme", client, is_target)
    [job] = REGISTRY["solique"].parse(payload)
    assert (job.title, job.posted_at) == ("Lehrstelle Betriebsunterhalt", None)


def test_gabarit_inconnu_est_une_erreur(sleeps):
    with pytest.raises(ValueError, match="1 annonces illisibles"):
        crawl({"4": PAGES["4"]}, sleeps)


def test_parse_vraie_fixture():
    jobs = REGISTRY["solique"].parse(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert len(jobs) == 4 and all(len(j.description) > 200 for j in jobs)
    assert all("Jetzt bewerben" not in j.title and j.posted_at for j in jobs)


def test_annonces_toutes_refusees_est_une_erreur(sleeps):
    with pytest.raises(ValueError, match="annonces illisibles"):  # et non une collecte vide
        crawl({}, sleeps)


def test_une_annonce_sans_titre_n_arrete_pas_les_autres(sleeps):
    untitled = ld("Zürich").replace('"title": "Allrounder", ', "")
    [job] = REGISTRY["solique"].parse(crawl({"1": untitled, "2": ld("Zürich")}, sleeps))
    assert job.title == "Allrounder"
