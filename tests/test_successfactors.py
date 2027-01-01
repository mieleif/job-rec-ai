"""SuccessFactors : faux site carrière (les deux générations de pages), puis vraie fixture."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY, successfactors
from job_rec_ai.connectors.successfactors import location_from_url
from job_rec_ai.geo import is_target
from job_rec_ai.http import PoliteClient

SITE = "https://jobs.acme.example"
FIXTURE = Path(__file__).parent / "fixtures" / "successfactors.json"

# Ancienne génération : lieu et date en microdonnées
CLASSIC = """<html><head><script>track()</script></head><body><nav>gabarit</nav>
<span itemprop="jobLocation"><span itemprop="address">
<meta itemprop="streetAddress" content="Meyrin, CH"></span></span>
<meta itemprop="datePosted" content="Tue Nov 03 02:00:00 UTC 2026">
<span itemprop="title">Ingénieur de données</span>
<span itemprop="description"><p>Vous développerez nos <b>pipelines</b>.</p></span>
</body></html>"""
# Génération récente : titre et description (en plusieurs blocs) seulement
RECENT = """<html><body><nav>gabarit</nav>
<span itemprop="title">Contrôleur de gestion</span>
<span itemprop="description"><p>Et si votre carrière continuait ici ?</p></span>
<div>Bloc sans microdonnées</div>
<span itemprop="description"><p>Vos missions : le budget.</p></span>
</body></html>"""
ABROAD = CLASSIC.replace("Meyrin, CH", "Paris, FR").replace("Ingénieur de données", "Analyste")

PAGES = {
    "/job/Meyrin-Ingenieur-de-donnees/101/": CLASSIC,
    "/job/Lausanne-Controleur-de-gestion/102/": RECENT,
    "/job/Paris-Analyste/103/": ABROAD,
    # Siège à Vevey, titre qui nomme un pays : le pré-filtre ne doit pas l'écarter
    "/job/Vevey-Country-Manager-France/105/": CLASSIC.replace("Meyrin, CH", "Vevey, CH"),
}
# Encore dans le sitemap mais retirée : 404
GONE = "/job/Lausanne-Poste-pourvu/104/"
SITEMAP = "<urlset>" + "".join(
    f"<url><loc>{SITE}{path}</loc><lastmod>2026-10-31</lastmod></url>" for path in [*PAGES, GONE]
) + "</urlset>"


@pytest.fixture
def requested():
    return []


@pytest.fixture
def sf_client(sleeps, requested):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        requested.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /services/\n")
        if path == "/sitemap.xml":
            return httpx.Response(200, text=SITEMAP)
        if path not in PAGES:
            return httpx.Response(404)
        page = PAGES[path]
        return httpx.Response(page) if isinstance(page, int) else httpx.Response(200, text=page)

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        yield client


def test_successfactors_fetch_et_parse(sf_client):
    connector = REGISTRY["successfactors"]
    payload = connector.fetch(SITE, "Acme", sf_client, keep=is_target)
    # sans Paris (hors cible) ni l'annonce retirée (404), qui ne fait pas échouer les autres
    assert [p["url"].rsplit("/", 2)[1] for p in payload["postings"]] == ["101", "102", "105"]
    assert "gabarit" not in payload["postings"][0]["html"]  # seules les microdonnées archivées

    classic, recent, _ = connector.parse(payload)
    assert (classic.title, classic.location, classic.posted_at) == (
        "Ingénieur de données", "Meyrin, CH", date(2026, 11, 3))
    assert classic.source_id == "101" and "pipelines" in classic.description
    # Récente : lieu tiré de l'URL, date du sitemap, description recollée bloc par bloc
    assert (recent.location, recent.posted_at) == ("Lausanne", date(2026, 10, 31))
    assert recent.description == "Et si votre carrière continuait ici ? Vos missions : le budget."


def test_gros_sitemap_prefiltre_sur_l_url(sf_client, requested, monkeypatch):
    monkeypatch.setattr(successfactors, "FULL_SCAN_MAX", 2)  # 5 annonces : « gros » sitemap
    payload = REGISTRY["successfactors"].fetch(SITE, "Acme", sf_client, keep=is_target)
    assert "/job/Paris-Analyste/103/" not in requested  # écartée sans être téléchargée
    assert any(p["url"].endswith("/105/") for p in payload["postings"])  # Vevey…France gardée


def test_site_en_panne_fait_echouer_l_employeur(sf_client, monkeypatch):
    monkeypatch.setitem(PAGES, "/job/Meyrin-Ingenieur-de-donnees/101/", 503)  # 503 persistant
    with pytest.raises(httpx.HTTPStatusError):  # remonte : pas d'expiration massive sur panne
        REGISTRY["successfactors"].fetch(SITE, "Acme", sf_client, keep=is_target)


@pytest.mark.parametrize(("value", "expected"), [
    ("Tue Nov 03 02:00:00 UTC 2026", date(2026, 11, 3)),
    ("Tue Nov 03 02:00:00 CET 2026", date(2026, 11, 3)),
    ("Sun Mar 29 03:00:00 CEST 2026", date(2026, 3, 29)),
    ("2026-10-31", date(2026, 10, 31)),
    (None, None),
])
def test_posted_on(value, expected):
    assert successfactors.posted_on(value) == expected


@pytest.mark.parametrize(("path", "title", "location"), [
    ("Lausanne-Responsable-Private-Banking-&-Advisory/1", "Responsable Private Banking & Advisory",
     "Lausanne"),
    # l'URL tronque la fin du titre : « Genè » pour « Genève »
    ("Le-Grand-Saconnex-Stagiaire-graphiste-Gen%C3%A8/137", "Stagiaire graphiste Genève",
     "Le Grand Saconnex"),
    ("Geneva-%28GVA%29-AI-Learning-Associate-33886/1", "AI Learning Associate", "Geneva GVA"),
    ("CDD-Charg%C3%A9-e-conduite/1", "CDD Chargé·e conduite", ""),  # pas de lieu dans l'URL
])
def test_location_from_url(path, title, location):
    assert location_from_url(f"{SITE}/job/{path}/", title) == location


def test_successfactors_parse_vraie_fixture():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    jobs = REGISTRY["successfactors"].parse(payload)
    assert len(jobs) == len(payload["postings"])  # aucune offre réelle rejetée
    assert all(is_target(j.location) and len(j.description) > 1000 for j in jobs)
    # La langue déclarée par l'annonce (attribut lang de la description), pas par le site
    assert {j.language for j in jobs} == {"fr-FR"}


def test_langue_declaree_par_l_annonce():
    page = ('<span itemprop="title" lang="it-IT">Venditore</span>'
            '<span itemprop="description" lang="de-DE"><p>Verkäufer:in Food</p></span>')
    assert successfactors.declared_language(successfactors.JobPostingPage(page)) == "de-DE"
    title_only = '<span itemprop="title" lang="it-IT">Venditore</span>'
    assert successfactors.declared_language(
        successfactors.JobPostingPage(title_only)) == "it-IT"
    assert successfactors.declared_language(successfactors.JobPostingPage(RECENT)) is None


def test_titre_hors_microdonnees(sleeps):
    """L'UIT n'a pas d'itemprop="title" : le titre vient de og:title, gardé à part."""
    page = ('<html><head><meta property="og:title" content="Roster - Interprète"></head><body>'
            '<span itemprop="description"><p>Interprétation</p></span></body></html>')

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<url><loc>{SITE}/job/Geneva-Roster-Interprete/7/"
                                            "</loc></url>")
        return httpx.Response(200, text=page) if "/job/" in request.url.path else (
            httpx.Response(404))

    connector = REGISTRY["successfactors"]
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = connector.fetch(SITE, "UIT", client, keep=is_target)
    (job,) = connector.parse(payload)
    assert (job.title, job.location) == ("Roster - Interprète", "Geneva")


def test_lieu_commune_et_canton_en_microdonnees(sleeps):
    """Coop : la commune (inconnue de geo) et le canton à part ; le titre ne se retrouve
    pas dans l'URL (« Collaboratrice/Collaborateur » y devient un seul mot)."""
    page = ('<span itemprop="addressLocality">Aclens</span>'
            '<span itemprop="addressRegion">Vaud</span>'
            '<span itemprop="title">Collaboratrice/Collaborateur Vente</span>'
            '<span itemprop="description"><p>Vente</p></span>')

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<url><loc>{SITE}/job/Aclens-CollaboratriceCollab"
                                            "orateur-Vente-Vaud/8/</loc></url>")
        return httpx.Response(200, text=page) if "/job/" in request.url.path else (
            httpx.Response(404))

    connector = REGISTRY["successfactors"]
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = connector.fetch(SITE, "Coop", client, keep=is_target)
    (job,) = connector.parse(payload)
    assert job.location == "Aclens, Vaud"


def test_canton_seul_en_microdonnees_l_url_d_abord():
    from job_rec_ai.connectors.schema_org import JobPostingPage
    from job_rec_ai.connectors.successfactors import location_of
    page = JobPostingPage('<span itemprop="addressRegion">CH</span>')
    assert location_of(page, f"{SITE}/job/Lausanne-Analyste/9/", "Analyste") == "Lausanne"


def test_champs_de_la_fiche_coop(sleeps):
    """Coop : pas de description, mais des champs « libellé : valeur » hors microdonnées,
    qui donnent la famille et le niveau quand le titre ne dit rien."""
    page = ('<span itemprop="addressLocality">Crissier</span>'
            '<span itemprop="addressRegion">Vaud</span>'
            '<span itemprop="title" data-careersite-propertyid="title">'
            'Collaboratrice / Collaborateur</span>'
            '<span itemprop="description" data-careersite-propertyid="description">'
            'Collaboratrice / Collaborateur</span>'
            '<div><span class="joblayouttoken-label">Poste: </span>'
            '<span data-careersite-propertyid="customfield3">Apprentie / Apprenti </span></div>'
            '<div><span class="joblayouttoken-label">Spécialisation professionnelle: </span>'
            '<span data-careersite-propertyid="shifttype">Vente Food</span></div>'
            '<div><span class="joblayouttoken-label">Taux d\'occupation: </span>'
            '<span data-careersite-propertyid="facility">80 - 100%</span></div>')

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<url><loc>{SITE}/job/Crissier-Bouchere-Boucher-"
                                            "Vaud/9/</loc></url>")
        return httpx.Response(200, text=page)

    connector = REGISTRY["successfactors"]
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = connector.fetch(SITE, "Coop", client, keep=is_target)
    assert payload["postings"][0]["details"] == {
        "Poste": "Apprentie / Apprenti", "Spécialisation professionnelle": "Vente Food",
        "Taux d'occupation": "80 - 100%"}
    (job,) = connector.parse(payload)
    assert (job.category, job.level) == ("Vente Food", "Apprentie / Apprenti")

    from job_rec_ai.families import classify
    c = classify(job.title, job.description, job.category, job.level)
    assert (c.family, c.seniority) == ("Vente & Relation client", "Stage / Apprentissage")


@pytest.mark.parametrize("region, expected", [
    ("Neuc", "Neuchâtel"), ("Vala", "Valais"), ("Frib", "Fribourg"), ("Vaud", "Vaud"),
    ("Bern", "Bern"), ("CH", "CH"), (None, None),
])
def test_canton_tronque_par_coop(region, expected):
    assert successfactors.full_region(region) == expected


def test_lieu_avec_canton_tronque():
    from job_rec_ai.connectors.schema_org import JobPostingPage
    from job_rec_ai.connectors.successfactors import location_of
    from job_rec_ai.geo import canton_of
    page = JobPostingPage('<span itemprop="addressLocality">Colombier</span>'
                          '<span itemprop="addressRegion">Neuc</span>')
    location = location_of(page, f"{SITE}/job/Colombier-Vendeur/9/", "Vendeur")
    assert (location, canton_of(location)) == ("Colombier, Neuchâtel", "NE")


@pytest.mark.parametrize("slug, expected", [
    ("Colombier-Assistant-du-commerce-de-detail-AFP-Neuc", True),
    ("Fully-Stage-d'orientation-professionnelle-Vala", True),
    ("Lausanne-Vendeur-Vaud", True),
    ("Basel-Verkaufer-Base", True), ("Thun-Verkaufer-Bern", True),
    # Mediclinic : ville tronquée, NPA en fin d'URL ; une année n'est pas un NPA
    ("Hirslanden-Clinique-Cecil-Secretaire-medicale-Laus-1003", False),
    # canton tronqué ou en code, suivi du NPA (Implenia, Holcim)
    ("Hirslanden-Klinik-Hirslanden-Pflegefachperson-Zuri-8032", True),
    ("Rümlang-Zimmermann-EFZ-Züri-8153", True), ("Untervaz-Baumaschinenführerin-GR-7", True),
    ("Würenlingen-Mechanikerin-AG-5303", True), ("Essen-Projektleiter-Hochbau-45134", False),
    ("Graduate-Programme-Audit-2026", False),
])
def test_prefiltre_canton_tronque(slug, expected):
    assert successfactors.worth_fetching(slug) == expected


def test_board_avec_chemin(sleeps, monkeypatch):
    """Mediclinic : un sitemap pour plusieurs marques ; le board /Hirslanden ne lit que les
    siennes (l'Afrique du Sud n'est même pas téléchargée)."""
    monkeypatch.setattr(successfactors, "FULL_SCAN_MAX", 0)
    sitemap = (f"<url><loc>{SITE}/Hirslanden/job/Cecil-Secretaire-Laus-1003/1/</loc></url>"
               f"<url><loc>{SITE}/SouthernAfrica/job/Morningside-Nurse-Sand-2196/2/</loc></url>")
    page = ('<span itemprop="addressLocality">Clinique Cecil</span>'
            '<span itemprop="addressRegion">Laus</span><span itemprop="postalCode">1003</span>'
            '<span itemprop="addressCountry">Schweiz</span>'
            '<span itemprop="title">Secrétaire</span>')
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=sitemap)
        return httpx.Response(200, text=page) if "/job/" in request.url.path else (
            httpx.Response(404))

    connector = REGISTRY["successfactors"]
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = connector.fetch(f"{SITE}/Hirslanden", "Hirslanden", client, keep=is_target)
    assert not any("SouthernAfrica" in p for p in asked)
    (job,) = connector.parse(payload)
    # « Schweiz » suffit pour préfixer le NPA : la ville tronquée est quand même située
    assert job.location == "Clinique Cecil, CH-1003 Laus"


@pytest.mark.parametrize("city", ["Zürich", "Basel", "Lugano", "Visp", "St. Gallen"])
def test_gros_sitemap_garde_toute_la_suisse(city, sf_client, requested, monkeypatch):
    path = f"/job/{city}-Ingenieur/106/"
    monkeypatch.setitem(PAGES, path, CLASSIC.replace("Meyrin, CH", f"{city}, CH"))
    monkeypatch.setattr(successfactors, "FULL_SCAN_MAX", 1)
    monkeypatch.setitem(globals(), "SITEMAP", SITEMAP.replace(
        "</urlset>", f"<url><loc>{SITE}{path}</loc></url></urlset>"))
    jobs = REGISTRY["successfactors"].fetch(SITE, "Acme", sf_client, keep=is_target)
    assert any(p["url"] == f"{SITE}{path}" for p in jobs["postings"])


@pytest.mark.parametrize("slug", [
    "Brisbane-Consultant-QLD-4000", "Debrecen-Analyst-Debrecen-4021",
    "Limassol-Senior-Auditor-4003", "Sydney-Consultant-NSW-2000",
])
def test_code_postal_etranger_ne_suffit_pas(slug):
    assert not successfactors.worth_fetching(slug)


def test_npa_seul_sur_board_suisse():
    slug = "Hirslanden-Clinique-Cecil-Secretaire-medicale-Laus-1003"
    assert not successfactors.worth_fetching(slug)
    assert successfactors.worth_fetching(slug, allow_postal=True)


def _client(pages, sleeps, asked=None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if asked is not None:
            asked.append(path)
        return httpx.Response(200, text=pages[path]) if path in pages else httpx.Response(404)
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_flux_rss_a_la_place_du_sitemap(sleeps):
    """Schindler, tl : le flux donne le lieu, l'étranger n'est pas téléchargé."""
    items = "".join(f"<item><title>x</title><link>{SITE}/Dual/job/{slug}/{n}/</link>"
                    f"<g:location>{place}</g:location></item>"
                    for n, slug, place in [(1, "Ebikon-Monteur", "Ebikon, Luzern, CH"),
                                           (2, "Hertford-Engineer", "Hertford, England, GB")])
    asked = []
    pages = {"/sitemap.xml": f'<rss version="2.0"><channel>{items}</channel></rss>',
             "/Dual/job/Ebikon-Monteur/1/": CLASSIC.replace("Meyrin, CH", "Ebikon, CH")}
    with _client(pages, sleeps, asked) as client:
        payload = REGISTRY["successfactors"].fetch(SITE, "Acme", client, keep=is_target)
    (job,) = REGISTRY["successfactors"].parse(payload)
    assert (job.location, job.source_id) == ("Ebikon, CH", "1")
    assert "/Dual/job/Hertford-Engineer/2/" not in asked


def test_texte_hors_microdonnees(sleeps):
    """ZKB : la description balisée n'est qu'un en-tête, le texte est dans le bloc voisin."""
    page = ('<div class="joblayouttoken"><span lang="de-DE" itemprop="description">'
            "<h1>Berater:in Bau/Immobilien - Aargau</h1></span></div>"
            '<div class="joblayouttoken"><span lang="de-DE"><p>Deine <b>Aufgaben</b></p></span>'
            '</div><meta property="og:title" content="Berater:in Bau/Immobilien - Aargau">')
    path = "/job/Zürich-Beraterin-BauImmobilien-Aargau/7/"
    from urllib.parse import quote
    pages = {"/sitemap.xml": f"<url><loc>{SITE}{quote(path)}</loc></url>", path: page}
    with _client(pages, sleeps) as client:
        payload = REGISTRY["successfactors"].fetch(SITE, "ZKB", client, keep=is_target)
    (job,) = REGISTRY["successfactors"].parse(payload)
    assert job.location == "Zürich" and job.description.endswith("Deine Aufgaben")
    assert "**Aufgaben**" in job.description_markdown


TEXTS = "https://texts.example/medium/1"


def _coop(codes, sleeps):
    """Deux annonces réduites à leur titre, et un medium Prospective avec ces codes."""
    page = ('<span itemprop="addressLocality">Chur</span><h1 itemprop="title">Verkäufer:in</h1>'
            '<span itemprop="description">Verkäufer:in</span><div>'
            '<span class="joblayouttoken-label">Referenzcode:</span>'
            '<span data-careersite-propertyid="adcode">{}</span></div>')
    texts = [{"szas": {"sza_reference_code": code, "sza_tasks": "<ul><li>Kunden beraten</li></ul>",
                       "sza_contact": "Erika Muster"}} for code in codes]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/medium/1/jobs":
            return httpx.Response(200, json={"jobs": texts, "total": len(texts)})
        if path == "/sitemap.xml":
            return httpx.Response(200, text="".join(
                f"<url><loc>{SITE}/job/Chur-Verk/{n}/</loc></url>" for n in (1, 2)))
        return httpx.Response(200, text=page.format(path.split("/")[-2]))

    connector = REGISTRY["successfactors"]
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = connector.fetch(f"{SITE}#texts={TEXTS}", "Coop", client, keep=is_target)
    return payload, connector.parse(payload)


def test_texte_pris_chez_prospective_par_code_de_reference(sleeps):
    payload, (with_text, title_only) = _coop(["1"], sleeps)
    assert with_text.description == "Verkäufer:in Kunden beraten"
    assert "- Kunden beraten" in with_text.description_markdown
    assert str(with_text.url) == f"{SITE}/job/Chur-Verk/1/"  # l'adresse ne change pas
    assert title_only.description == "Verkäufer:in"
    assert "Muster" not in str(payload)


def test_aucun_code_commun_est_une_erreur(sleeps):
    with pytest.raises(ValueError, match="aucun texte"):
        _coop(["999"], sleeps)


def test_annonce_bien_balisee_inchangee():
    from job_rec_ai.connectors.schema_org import JobPostingPage
    long = "Vos missions. " * 40
    page = (f'<div class="joblayouttoken"><span lang="fr" itemprop="description">{long}</span>'
            '</div><div class="joblayouttoken"><span lang="fr">Autre bloc</span></div>')
    assert successfactors.unmarked_texts(JobPostingPage(page)) == []


@pytest.mark.parametrize("slug", [
    "Reiden-Baumaschinenmechaniker-Erdbewegung-(mw)", "Daillens-Apprenti(e)-mécanicien(ne)",
    "Nussbaumen-Group-Internal-Auditor-(mwd)", "Subingen-Bauführerin-Subingen-(CH)-4553"])
def test_prefiltre_garde_les_sites_suisses_des_multinationales(slug):
    """Liebherr et Losinger Marazzi n'écrivent que la commune : sans elle, offre perdue."""
    assert successfactors.worth_fetching(slug)


@pytest.mark.parametrize("slug, title, address, kept", [
    ("Freiburg-Polier-79108", "Polier", "", False),     # Fribourg-en-Brisgau (Implenia)
    ("Freiburg-Polierin-1700", "Polierin", "", True),   # Fribourg (Losinger Marazzi)
    ("Freiburg-Polier-79108", "Polier 79108", "", True),  # une référence, pas un code postal
    ("Freiburg-Polier-79108", "Polier", '<meta itemprop="streetAddress" content="Fribourg, CH">',
     True),
])
def test_code_postal_etranger_dans_l_url(slug, title, address, kept, sleeps):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<url><loc>{SITE}/job/{slug}/1/</loc></url>")
        return httpx.Response(200, text=f'<span itemprop="title">{title}</span>{address}')

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append) as client:
        payload = REGISTRY["successfactors"].fetch(SITE, "Acme", client, keep=is_target)
    assert bool(payload["postings"]) == kept
