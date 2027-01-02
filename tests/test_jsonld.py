"""JSON-LD : faux site maison (liste paginée + annonces balisées), extraction du JobPosting."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY
from job_rec_ai.connectors.jsonld import listed_links
from job_rec_ai.connectors.schema_org import json_ld_job_posting
from job_rec_ai.geo import is_target
from job_rec_ai.http import PoliteClient

FIXTURE = Path(__file__).parent / "fixtures" / "jsonld.json"
SITE = "https://www.etat.example"
BOARD = f"{SITE}/emplois/offres"


def ad(title, locality=None, extra=""):
    job = {"@context": "https://schema.org/", "@type": "JobPosting", "title": title,
           "description": "<p>Vous l&#039;aimerez : <b>Python</b>.</p>",
           "datePosted": "2026-10-20", "employmentType": ["FULL_TIME", "PART_TIME"],
           "identifier": {"@type": "PropertyValue", "value": "REF-1"}}
    if locality:
        job["jobLocation"] = {"@type": "Place", "address": {"addressLocality": locality,
                                                           "addressCountry": "CH"}}
    return (f'<html><head><script type="application/ld+json">{json.dumps(job)}</script>'
            f"</head><body>{extra}</body></html>")


PAGES = {
    "/emplois/offres": '<a href="/emplois/offres/1">Analyste</a><a href="/emplois/offres/2#x">'
                       'Juriste</a><a href="/autre/page">Hors sujet</a>'
                       '<a rel="next" href="/emplois/offres?page=2">Suivant</a>',
    "/emplois/offres?page=2": '<a href="/emplois/offres/3">Zurich</a>'
                              '<a href="/emplois/offres/4">Pas une annonce</a>'
                              '<a href="/emplois/offres/5">Retirée</a>'  # 404 : ignorée
                              '<a href="/emplois/offres/6">Alpnach</a>'
                              '<a href="/emplois/offres/7">Suisse</a>',
    "/emplois/offres/1": ad("Analyste de données", "Genève"),
    "/emplois/offres/2": ad("Juriste"),  # sans lieu : gardée
    "/emplois/offres/3": ad("Huissier", "Place du  Bourg-de-Four 1​&amp;#160;"),
    "/emplois/offres/4": "<html><body>Page d'information</body></html>",
    # employeur multi-sites (CSEM) : les sites alémaniques sont également gardés,
    # un simple nom de pays ne situe rien et reste
    "/emplois/offres/6": ad("Ingénieur·e", "Alpnach"),
    "/emplois/offres/7": ad("Chercheur·se", "Switzerland"),
}


@pytest.fixture
def site_client(sleeps):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        key = request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
        return httpx.Response(200, text=PAGES[key]) if key in PAGES else httpx.Response(404)

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        yield client


def test_jsonld_fetch_et_parse(site_client):
    connector = REGISTRY["jsonld"]
    payload = connector.fetch(BOARD, "État", site_client, keep=is_target)
    # page 2 suivie via rel="next" ; la page sans JSON-LD ignorée ; filtre de lieu seulement
    # sur une ville nommée (Alpnach incluse ; sans lieu, rue ou pays seul : gardées)
    assert [p["url"].rsplit("/", 1)[1] for p in payload["postings"]] == ["1", "2", "3", "6", "7"]
    first, second, third, alpnach, _ = connector.parse(payload)
    assert (first.title, first.location, first.posted_at) == (
        "Analyste de données", "Genève, CH", date(2026, 10, 20))
    assert first.description == "Vous l'aimerez : Python."  # entités et balises nettoyées
    assert first.employment_type == "FULL_TIME, PART_TIME" and first.source_id == "REF-1"
    assert alpnach.location == "Alpnach, CH"
    assert second.location == ""  # pas de lieu publié : le canton viendra de l'employeur
    assert third.location == "Place du Bourg-de-Four 1, CH"  # entités et U+200B nettoyés


@pytest.mark.parametrize("html", [
    '<script type="application/ld+json">[{"@type": "WebSite"}, {"@type": "JobPosting", '
    '"title": "A"}]</script>',
    '<script type="application/ld+json">{"@graph": [{"@type": "BreadcrumbList"}, '
    '{"@type": "JobPosting", "title": "A"}]}</script>',
    # retour à la ligne brut dans une chaîne : JSON invalide au sens strict, toléré
    '<script type="application/ld+json">{"@type": "JobPosting", "title": "A\nB"}</script>',
    # guillemets simples, @type en liste
    "<script type='application/ld+json'>{\"@type\": [\"JobPosting\"], \"title\": \"A\"}</script>",
])
def test_json_ld_formes(html):
    assert json_ld_job_posting(html)["title"].startswith("A")


def test_json_ld_absent_ou_casse():
    assert json_ld_job_posting("<script type='text/javascript'>{}</script>") is None
    assert json_ld_job_posting('<script type="application/ld+json">{oops</script>') is None
    assert json_ld_job_posting('<script type="application/ld+json">"x"</script>') is None


def test_adresse_en_liste():
    from job_rec_ai.connectors.jsonld import location_text
    job = {"jobLocation": {"address": [{"addressLocality": "Genève"}, "Rue du Stand 46"]}}
    assert location_text(job) == "Genève / Rue du Stand 46"


def test_vraie_fixture_texte_propre():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    jobs = REGISTRY["jsonld"].parse(payload)
    assert len(jobs) == len(payload["postings"])
    for job in jobs:
        for text in (job.title, job.description, job.location):
            assert "&#" not in text and "&quot;" not in text and "\u200b" not in text



@pytest.mark.parametrize("address, expected", [
    ({"addressLocality": "Alpnach", "addressCountry": "CH"}, ["Alpnach, CH"]),
    ({"addressLocality": "-", "addressRegion": "Zürich"}, ["Zürich"]),  # Vaudoise
    ({"addressLocality": "-", "addressRegion": "-"}, []),
    ({"addressLocality": "Place du Bourg-de-Four 1"}, []),
    ({"addressLocality": "Switzerland"}, []),
])
def test_lieux_nommes(address, expected):
    from job_rec_ai.connectors.jsonld import named_localities
    assert named_localities({"jobLocation": {"address": address}}) == expected


def test_annonces_hors_de_la_liste(sleeps):
    """softgarden, Radancy : les annonces ne sont pas sous la liste ; « #jobs=<chemin> » le dit."""
    pages = {"/fr/vacancies": '<a href="../job/7/Conseiller?l=fr">A</a><a href="/aide">Aide</a>',
             "/job/7/Conseiller": ad("Conseiller", "Lausanne")}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return (httpx.Response(200, text=pages[request.url.path])
                if request.url.path in pages else httpx.Response(404))

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = REGISTRY["jsonld"].fetch(f"{SITE}/fr/vacancies#jobs=/job/", "Vaudoise",
                                           client, keep=is_target)
    assert [p["url"] for p in payload["postings"]] == [f"{SITE}/job/7/Conseiller?l=fr"]


@pytest.mark.parametrize("url, expected", [
    # softgarden : identifiant de publication retiré, langue gardée
    ("https://v.softgarden.io/job/7/Conseiller?jobDbPVId=289&l=fr#top",
     "https://v.softgarden.io/job/7/Conseiller?l=fr"),
    ("https://x.ch/emplois/1?utm_source=li&utm_medium=social", "https://x.ch/emplois/1"),
    ("https://x.ch/emplois/1", "https://x.ch/emplois/1"),
])
def test_url_canonique(url, expected):
    from job_rec_ai.connectors.jsonld import canonical_url
    assert canonical_url(url) == expected


def test_code_de_canton_nu():
    from job_rec_ai.connectors.jsonld import named_localities
    places = named_localities({"jobLocation": {"address": {"addressLocality": "-",
                                                           "addressRegion": "FR"}}})
    assert places == ["(FR)"] and is_target(places[0])  # Fribourg, pas le code pays
    zurich = named_localities({"jobLocation": {"address": {"addressRegion": "ZH"}}})
    assert is_target(zurich[0])


def test_pagination_non_suivie_signalee(sleeps, caplog):
    page = '<div data-total-pages="3"></div><a href="/emplois/1">A</a>'

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404) if request.url.path == "/robots.txt" else (
            httpx.Response(200, text=page))

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        assert listed_links(client, f"{SITE}/emplois") == [f"{SITE}/emplois/1"]
    assert "3 pages annoncées, 1 lues" in caplog.text


@pytest.mark.parametrize("city, country, expected", [
    ("Comune sconosciuto", "CH", True), ("Lugano", "CH", True),
    ("Zurich", "Germany", False), ("Geneva", "United States", False),
])
def test_filtre_jsonld_conserve_le_pays(city, country, expected, site_client, monkeypatch):
    page = ad("Analyste", city).replace('"addressCountry": "CH"',
                                         f'"addressCountry": "{country}"')
    monkeypatch.setitem(PAGES, "/emplois/offres/1", page)
    payload = REGISTRY["jsonld"].fetch(BOARD, "État", site_client, keep=is_target)
    assert any(p["url"].endswith("/1") for p in payload["postings"]) is expected


def _site(sleeps, pages):
    """Faux site : {chemin avec paramètres: page}, 404 pour le reste."""
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.raw_path.decode()
        return httpx.Response(200, text=pages[key]) if key in pages else httpx.Response(404)

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_plusieurs_chemins_et_langue_retiree(sleeps):
    """Michael Page : un chemin par langue d'annonce, et « ?lang= » selon la langue de la liste."""
    pages = {"/fr/jobs": '<a href="/fr/job-detail/a/ref/1">A</a>'
                         '<a href="/de/job-detail/b/ref/2?lang=fr">B</a>'
                         '<a href="/fr/job-apply/a/ref/1">Postuler</a>'
                         '<a rel="next" href="/fr/jobs?page=1">Suivant</a>',
             "/fr/jobs?page=1": '<a href="/de/job-detail/b/ref/2">B</a>'}
    with _site(sleeps, pages) as client:
        links = listed_links(
            client, f"{SITE}/fr/jobs#jobs=/fr/job-detail/|/de/job-detail/&drop=lang")
    assert links == [f"{SITE}/fr/job-detail/a/ref/1", f"{SITE}/de/job-detail/b/ref/2"]


def test_index_de_sitemaps(sleeps):
    """Randstad : seuls les sitemaps d'annonces sont lus, pas ceux des pages de liste."""
    def sitemap(*paths):
        return "<urlset>" + "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in paths)

    board = f"{SITE}/sitemap.xml#sitemaps=jobdetails"
    pages = {"/sitemap.xml": sitemap("/s/de/joblistings.xml", "/s/de/jobdetails.xml",
                                     "/s/en/jobdetails.xml"),
             "/s/de/jobdetails.xml": sitemap("/jobs/a_bern_1/"),
             "/s/en/jobdetails.xml": sitemap("/en/jobs/b_genf_2/", "/en/jobs/retiree_3/"),
             "/jobs/a_bern_1/": ad("Analyste", "Bern"), "/en/jobs/b_genf_2/": ad("Juriste", "Genf")}
    with _site(sleeps, pages) as client:
        payload = REGISTRY["jsonld"].fetch(board, "Agence", client, keep=is_target)
    assert [p["url"] for p in payload["postings"]] == [
        f"{SITE}/jobs/a_bern_1/", f"{SITE}/en/jobs/b_genf_2/"]


@pytest.mark.parametrize("pages", [
    {"/sitemap.xml": "<loc>https://www.etat.example/s/pages.xml</loc>"},  # sitemap renommé
    {"/sitemap.xml": "<loc>https://www.etat.example/s/jobdetails.xml</loc>",
     "/s/jobdetails.xml": "<urlset></urlset>"},
])
def test_index_de_sitemaps_vide_erreur_explicite(sleeps, pages):
    with _site(sleeps, pages) as client, pytest.raises(ValueError, match="aucune annonce"):
        listed_links(client, f"{SITE}/sitemap.xml#sitemaps=jobdetails")


def test_liste_trop_longue_signalee(sleeps, caplog, monkeypatch):
    monkeypatch.setattr("job_rec_ai.connectors.jsonld.MAX_PAGES", 2)
    pages = {f"/emplois{q}": f'<a href="/emplois/{n}">x</a><a rel="next" href="?page={n}">S</a>'
             for n, q in enumerate(("", "?page=1", "?page=2"), start=1)}
    with _site(sleeps, pages) as client:
        assert len(listed_links(client, f"{SITE}/emplois")) == 2
    assert "arrêt après 2 pages" in caplog.text


def _serve(pages, sleeps):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        return httpx.Response(200, text=pages[url]) if url in pages else httpx.Response(404)
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_annonces_sur_un_autre_hote(sleeps):
    """Canton de Berne : la liste et les annonces n'ont pas le même hôte."""
    listing = "https://liste.example/center/1/?limit=1000"
    page = ('<a href="https://offres.example/stellen/a/1">A</a>'
            '<a href="https://ailleurs.example/stellen/b/2">B</a>')
    with _serve({listing: page}, sleeps) as client:
        assert listed_links(client, f"{listing}#jobs=https://offres.example/") == [
            "https://offres.example/stellen/a/1"]


def test_sitemap_simple_par_langue(sleeps):
    """Teamtailor : un sitemap par langue, qui mêle annonces et autres pages."""
    def urls(*paths):
        return "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in paths)
    pages = {f"{SITE}/sitemap.xml": urls("/jobs", "/people/1-x", "/jobs/1-a"),
             f"{SITE}/de/sitemap.xml": urls("/jobs/1-a", "/de/jobs/2-b")}
    board = f"{SITE}/sitemap.xml#pages=/jobs/|/de/jobs/&more=/de/sitemap.xml"
    with _serve(pages, sleeps) as client:
        assert listed_links(client, board) == [f"{SITE}/jobs/1-a", f"{SITE}/de/jobs/2-b"]
        with pytest.raises(ValueError, match="aucune annonce"):  # jamais une collecte vide
            listed_links(client, f"{SITE}/sitemap.xml#pages=/emplois/")
