"""Hôpitaux cantonaux : faux sites pour Umantis, Hireserve (CHUV), Johdi (Jura) et Baden,
puis les vraies fixtures ; et les réglages du connecteur JSON-LD dont ils ont besoin."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY
from job_rec_ai.connectors.base import page_workload, with_workload
from job_rec_ai.geo import canton_of, is_target
from job_rec_ai.http import PoliteClient
from job_rec_ai.pipeline import enrich

FIXTURES = Path(__file__).parent / "fixtures"
SITE = "https://hopital.example"


def _client(sleeps, pages, requested=None):
    """Un faux site : {chemin avec requête: HTML ou JSON}, 404 pour le reste."""
    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.query.decode()
        path = request.url.path + (f"?{query}" if query else "")
        if requested is not None:
            requested.append(path)
        if path not in pages:
            return httpx.Response(404)
        page = pages[path]
        return httpx.Response(200, text=page) if isinstance(page, str) else httpx.Response(
            200, json=page)

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def _run(ats, board, sleeps, pages, requested=None):
    connector = REGISTRY[ats]
    with _client(sleeps, pages, requested) as client:
        payload = connector.fetch(board, "Hôpital", client, keep=is_target)
    return payload, connector.parse(payload)


# --- Umantis

def _row(key, title, *cells):
    return (f'<tr><td><a href="/Vacancies/{key}/Description/1">{title}</a>'
            + "".join(f"<span>{c}</span>" for c in cells)
            + f'<a href="/Vacancies/{key}/Application/New/1">Bewerben</a></td></tr>')


def _list(rows, following):
    return f'<table>{rows}</table><a data-pagination-next-href="{following}#top">weiter</a>'


UMANTIS = {
    "/Jobs/1": _list(_row(1, "Hebamme", "Bereich: Bern", "Lugano, CH", "online seit: 18.12.2026"),
                     "/Jobs/1?tc=p2"),
    # la dernière page renvoie à la première
    "/Jobs/1?tc=p2": _list(_row(3, "Arzt", "") + _row(4, "Praktikum", ""), "/Jobs/1"),
    "/Vacancies/1/Description/1":
        '<nav>menu</nav><div id="maincontent"><div class="showblock_textblock">Hebamme (60%-80%)'
        '<p>Geburten begleiten</p></div><div class="showblock_textblock">Anna Muster '
        '<a href="mailto:anna@hopital.example">Mail</a></div></div>',
    "/Vacancies/3/Description/1":
        '<meta property="article:published_time" content="02.11.2026 08:00"><header>Logo</header>'
        "<p>Visite machen</p><iframe src=\"https://www.google.com/maps/embed?pb=!1m2!2s"
        'Kantonsspital%20M%C3%BCnsterlingen!5e0"></iframe>',
    "/Vacancies/4/Description/1": "<p>Keine Details erfasst</p>",
}


def test_umantis(sleeps):
    requested = []
    payload, jobs = _run("umantis", f"{SITE}/Jobs/1", sleeps, UMANTIS, requested)
    hebamme, arzt = jobs  # l'annonce sans texte est écartée
    assert (hebamme.title, hebamme.location, hebamme.posted_at) == (
        "Hebamme 60-80%", "Lugano, CH", date(2026, 12, 18))
    assert "Geburten begleiten" in hebamme.description
    assert "menu" not in hebamme.description
    assert "anna" not in json.dumps(payload).lower()  # contact RH non archivé
    assert (arzt.location, arzt.posted_at) == ("Kantonsspital Münsterlingen", date(2026, 11, 2))
    assert arzt.description == "Visite machen"
    assert requested.count("/Jobs/1") == 2  # la boucle de pagination s'arrête


def test_umantis_liste_vide_erreur_explicite(sleeps):
    with pytest.raises(ValueError, match="aucune annonce"):
        _run("umantis", f"{SITE}/Jobs/1", sleeps, {"/Jobs/1": "<p>Wartung</p>"})


# --- Hireserve

def _chuv(key, place):
    return {"id": key, "title": "Infirmier·ère de l\x92unité", "refno": f"R{key}",
            "weblink": f"{SITE}/vacancy/{key}.html",
            "recruiter": {"name": "Anne Exemple"},
            "publication": {"internet": {"publish_date": "2026-12-20"}},
            "classifications": {
                "1": {"name": "Lieu", "values": [{"class_val": place}]},
                "2": {"name": "Taux d'activité", "values": [{"class_val": "80% - 100%"}]},
                "3": {"name": "Niveau", "values": [{"class_val": ""}]}}}


FEED = ("/utf8/ic_job_feeds.feed_engine?p_web_site_id=7&p_published_to=WWW&p_language=DEFAULT"
        "&p_direct=Y&p_format=MOBILE")


def test_hireserve(sleeps):
    pages = {FEED: json.dumps({"jobs": [_chuv(1, "Lausanne"), _chuv(2, "Paris, France")]}),
             "/vacancy/1.html": '<nav>menu</nav><div class="job_description"><h1>Infirmier</h1>'
                                "<p>Soigner</p><div class='links'>Postuler</div></div>"}
    payload, (job,) = _run("hireserve", f"{SITE}#site=7", sleeps, pages)
    assert (job.title, job.location, job.source_id, job.posted_at, job.description) == (
        "Infirmier·ère de l’unité 80-100%", "Lausanne, CH", "R1", date(2026, 12, 20), "Soigner")
    assert "Exemple" not in json.dumps(payload)


def test_hireserve_annonces_illisibles_erreur_explicite(sleeps):
    pages = {FEED: json.dumps({"jobs": [_chuv(1, "Lausanne")]}), "/vacancy/1.html": "<p>neuf</p>"}
    with pytest.raises(ValueError, match="aucune annonce lisible"):
        _run("hireserve", f"{SITE}#site=7", sleeps, pages)


# --- Johdi

def test_johdi(sleeps):
    api = "/api/company/cle/publicationFlows/web"
    offer = {"id": 5, "title": "Cuisinier", "city": "Delémont", "canton": "Jura",
             "slug": "cuisinier"}
    detail = offer | {"activity_from": 50, "activity_to": 80, "publication_date": "2026-12-01",
                      "introduction": "<p>Bienvenue</p>", "description": "<p>Cuisiner</p>",
                      "contact_name": "Anne Exemple"}
    pages = {"/emploi": '<div data-company-hash-key="cle" data-flow="web"></div>',
             f"{api}/offers/fr": [offer], f"{api}/offer/5/fr": detail}
    payload, (job,) = _run("johdi", f"{SITE}/emploi", sleeps, pages)
    assert (job.title, job.location, job.description) == (
        "Cuisinier 50-80%", "Delémont, Jura", "Bienvenue Cuisiner")
    assert str(job.url) == f"{SITE}/emploi#/offer/5/cuisinier"
    assert "Exemple" not in json.dumps(payload)


def test_johdi_sans_widget_erreur_explicite(sleeps):
    with pytest.raises(ValueError, match="widget"):
        _run("johdi", f"{SITE}/emploi", sleeps, {"/emploi": "<p>neuf</p>"})


# --- Baden

def _ksb_page(**fields):
    job = {"type": "node--job", "title": "Pflege 80%", "location": "Baden", "workday_id": "R1",
           "contacts": [{"name": "Anne Exemple"}]} | fields
    flight = json.dumps({"type": "node--job", "title": "Voisine"}, separators=(",", ":"))
    flight += json.dumps(job, separators=(",", ":"))
    return f"<script>self.__next_f.push({json.dumps([1, flight])})</script>"


KSB_SITEMAP = (f"<url><loc>{SITE}/jobs/pflege</loc><lastmod>2026-12-15T10:00:00Z</lastmod></url>"
               f"<url><loc>{SITE}/kontakt</loc></url>")


def test_ksb(sleeps):
    pages = {"/sitemap.xml": KSB_SITEMAP,
             "/jobs/pflege": _ksb_page(intro="<p>Hallo</p>", tasks="<p>Pflegen</p>", profile=None)}
    payload, (job,) = _run("ksb", f"{SITE}/sitemap.xml", sleeps, pages)
    assert (job.title, job.location, job.source_id, job.posted_at, job.description) == (
        "Pflege 80%", "Baden, CH", "R1", date(2026, 12, 15), "Hallo Pflegen")
    assert "Exemple" not in json.dumps(payload)


def test_ksb_site_change_erreur_explicite(sleeps):
    with pytest.raises(ValueError, match="aucune annonce lisible"):
        _run("ksb", f"{SITE}/sitemap.xml", sleeps,
             {"/sitemap.xml": KSB_SITEMAP, "/jobs/pflege": _ksb_page()})


# --- JSON-LD : rexx systems, hôpitaux soleurois

def _ld(title, city="Glarus", region="Glarus", text="<p>xx</p>xx", body=""):
    ld = {"@type": "JobPosting", "title": title, "description": text, "jobLocation": {
        "address": {"addressLocality": city, "addressRegion": region, "addressCountry": "CH"}}}
    return (f'<html lang="de"><script type="application/ld+json">{json.dumps(ld)}</script>'
            f"{body}</html>")


def test_jsonld_match_et_texte_jamais_rempli(sleeps):
    pages = {"/": '<a href="/Koch-de-j12.html">Koch</a><a href="/Koch-de-f12.html">Bewerben</a>',
             "/Koch-de-j12.html": _ld("Koch")}
    requested = []
    _, (job,) = _run("jsonld", SITE + r"/#match=-j\d*\.html$", sleeps, pages, requested)
    assert "/Koch-de-f12.html" not in requested
    assert job.description == ""  # « xx » n'est pas un texte
    assert enrich(job)["language"] == "de"  # celle de la page


def test_jsonld_annonces_sur_un_autre_site(sleeps):
    url = "https://jobs.example/offene-stellen/pflege/1"
    pages = {"/liste": f'<a href="{url}">Pflege</a><a href="/offene-stellen/x">x</a>',
             "/offene-stellen/pflege/1": _ld(
                 "Pflege", "Dornach", "Region Basel", "<p>Pflegen</p>",
                 "<span>Pensum</span> <span>40 - 100 %</span>")}
    board = f"{SITE}/liste#jobs=https://jobs.example/offene-stellen/"
    _, (job,) = _run("jsonld", board, sleeps, pages)
    assert (str(job.url), job.title, job.location) == (url, "Pflege 40-100%", "Dornach, CH")
    assert canton_of(job.location) == "SO"  # et non Bâle
    with pytest.raises(ValueError, match="aucune annonce"):
        _run("jsonld", board, sleeps, {"/liste": "<p>neuf</p>"})


@pytest.mark.parametrize("title, low, high, expected", [
    ("Hebamme", "60", "100", "Hebamme 60-100%"), ("Hebamme", 80, 80, "Hebamme 80%"),
    ("Hebamme", None, 50, "Hebamme 50%"), ("Hebamme 40%", 60, 100, "Hebamme 40%"),
    ("Hebamme", None, None, "Hebamme"), ("Hebamme", 0, 100, "Hebamme 100%"),
    ("Hebamme", "", "x", "Hebamme")])
def test_taux_ajoute_au_titre(title, low, high, expected):
    assert with_workload(title, low, high) == expected


def test_taux_lu_dans_le_texte():
    assert page_workload("Koch", "Wir suchen Koch (80%-100%) ab") == "80%-100%"
    assert page_workload("Koch", "Beschäftigungsgrad: 60 %") == "60 %"
    assert page_workload("Koch", "Wir sind zu 100% motiviert") is None


@pytest.mark.parametrize("place, canton", [
    ("Wil", "SG"), ("Wil, St. Gallen", "SG"), ("Wil AG", "AG")])
def test_wil(place, canton):
    assert canton_of(place) == canton


@pytest.mark.parametrize("ats, canton", [
    ("umantis", "TI"), ("hireserve", "VD"), ("johdi", "JU"), ("ksb", "AG")])
def test_vraies_fixtures(ats, canton):
    payload = json.loads((FIXTURES / f"{ats}.json").read_text(encoding="utf-8"))
    jobs = REGISTRY[ats].parse(payload)
    assert len(jobs) == len(payload["postings"])
    for job in jobs:
        assert canton_of(job.location) == canton
        assert len(job.description) > 300
        assert job.posted_at


def test_umantis_annonces_toutes_refusees(sleeps):
    pages = {"/Jobs/1": UMANTIS["/Jobs/1?tc=p2"]}  # la liste répond, aucune annonce
    with pytest.raises(ValueError, match="aucune des 2 annonces"):
        _run("umantis", f"{SITE}/Jobs/1", sleeps, pages)


def test_jsonld_une_annonce_sans_titre_n_arrete_pas_les_autres(sleeps):
    def page(title):
        ld = {"@type": "JobPosting", "description": "Texte", **title}
        return f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    pages = {"/jobs": '<a href="/jobs/1">a</a><a href="/jobs/2">b</a>',
             "/jobs/1": page({}), "/jobs/2": page({"title": "Arzt"})}
    _, jobs = _run("jsonld", f"{SITE}/jobs", sleeps, pages)
    assert [job.title for job in jobs] == ["Arzt"]
