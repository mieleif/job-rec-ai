"""Avature (TotalEnergies) : faux site au gabarit réel, puis vraie fixture."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from job_rec_ai.connectors import REGISTRY
from job_rec_ai.connectors.avature import read_advert
from job_rec_ai.geo import is_target
from job_rec_ai.http import PoliteClient

FIXTURE = Path(__file__).parent / "fixtures" / "avature.json"
SITE = "https://jobs.avature.example"
LIST, JOB = "/fr_FR/careers/SearchJobs/", "/fr_FR/careers/JobDetail"
BOARD = f"{SITE}{LIST}?3834=%5B41579%5D&jobRecordsPerPage=2"
CHANGED = "aucune annonce|illisibles|1 annonces listées sur 2"
ROBOTS = "User-agent: *\nAllow: /$\nAllow: /careers\nAllow: /*/careers\nDisallow: /"


def _result(path, title, posted="24-12-2026"):
    return (f'<div class="article article--result"><h3><a class="link" href="{SITE}{JOB}/{path}">'
            f'\n {title}\n</a></h3><ul><li class="list-item-jobCreationDate">{posted}</li></ul>'
            f'<a href="{SITE}/fr_FR/careers/ApplicationMethods?jobId=1">Postuler</a></div>')


def _list(*results, following=None, total=None):
    link = (f'<a class="paginationNextLink" href="{BOARD.replace("&", "&amp;")}'
            f'&amp;jobOffset={following}">Suiv</a>' if following else "")
    legend = (f'<div class="list-controls__text__legend" aria-label="{total} résultats">1-2</div>'
              if total else "")
    return f"<html><body>{legend}{''.join(results)}{link}</body></html>"


def _field(value, label=None):
    label = f'<dt class="article__content__view__field__label">\n{label} </dt>' if label else ""
    return (f'<dl class="article__content__view__field ">{label}'
            f'<dd class="article__content__view__field__value">\n{value}\n</dd></dl>')


def _block(*fields, title=None):
    title = (f'<h3 class="article__header__text__title title"><strong>{title}</strong></h3>'
             if title else "")
    return f'<div class="article article--details ">{title}{"".join(fields)}</div>'


def _job(city="GENEVE", country="Suisse", labels=("Pays", "Ville", "Type de contrat", "Domaine")):
    values = (country, city, "CDI", "IT, Digital &amp; Data")
    return "<html><main>" + _block(
        *(_field(v, label) for v, label in zip(values, labels, strict=True)),
        _field("<div>Area</div>"), _field("Minimum 3 ans", "Expérience"),
    ) + _block(_field("<p>We need <b>you</b>.</p>"), _field("<p>Suite.</p>"), title="Contexte"
    ) + _block(_field("<ul><li>Python &amp; SQL</li></ul>"), title="Profil"
    ) + ('<div class="section__about">' + _block(_field("<p>Rejoindre le groupe</p>"))
         + "</div></main></html>")


def _client(sleeps, pages, requested=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        key = request.url.path
        if offset := request.url.params.get("jobOffset"):
            key += f"?{offset}"
        if requested is not None:
            requested.append(key)
        return httpx.Response(200, text=pages[key]) if key in pages else httpx.Response(404)

    return PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_avature_fetch_et_parse(sleeps):
    pages = {
        LIST: _list(_result("Engineer/1", "Data &amp; AI Engineer"),
                    _result("Paris/2", "Trader"), following=2, total=3),
        # La liste bouge pendant la lecture : l'offre 2 revient en page 2
        f"{LIST}?2": _list(_result("Paris/2", "Trader"), _result("Gone/3", "Retirée")),
        f"{JOB}/Engineer/1": _job(),
        f"{JOB}/Paris/2": _job("PARIS", "France"),
    }
    connector, requested = REGISTRY["avature"], []
    with _client(sleeps, pages, requested) as client:
        payload = connector.fetch(BOARD, "TotalEnergies", client, keep=is_target)
    assert requested == [LIST, f"{LIST}?2", f"{JOB}/Engineer/1", f"{JOB}/Paris/2",
                         f"{JOB}/Gone/3"]

    (job,) = connector.parse(payload)  # Paris écarté, offre 3 retirée (404)
    assert (job.title, job.company, job.location, job.source_id) == (
        "Data & AI Engineer", "TotalEnergies", "Geneve, Suisse", "1")
    assert str(job.url) == f"{SITE}{JOB}/Engineer/1"
    assert job.posted_at == date(2026, 12, 24)
    assert (job.employment_type, job.category) == ("CDI", "IT, Digital & Data")
    # ni « Area » (sans libellé), ni la présentation du groupe en pied de page
    assert job.description_markdown == (
        "## Contexte\n\nWe need **you**.\n\nSuite.\n\n## Profil\n\n- Python & SQL\n\n"
        "Expérience : Minimum 3 ans")


def test_avature_libelles_anglais():
    advert = read_advert(_job("Geneva", "Switzerland",
                              ("Country", "City", "Type of contract", "Domain")))
    payload = {"ats": "avature", "company": "TotalEnergies", "board": BOARD, "postings": [
        {"url": f"{SITE}/en_US/careers/JobDetail/X/9", "title": "X", "posted": "?", **advert}]}
    (job,) = REGISTRY["avature"].parse(payload)
    assert (job.location, job.employment_type, job.posted_at) == (
        "Geneva, Switzerland", "CDI", None)


@pytest.mark.parametrize("pages", [
    {LIST: "<html>nouveau site</html>"},
    {LIST: _list(_result("Engineer/1", "X")), f"{JOB}/Engineer/1": "<html>nouveau site</html>"},
    {LIST: _list(_result("Engineer/1", "X")),  # libellés de lieu renommés : tout serait filtré
     f"{JOB}/Engineer/1": _job(labels=("Land", "Ort", "Vertrag", "Bereich"))},
    {LIST: _list(_result("Engineer/1", "X"), _result("New/2", "Y")),  # nouveau gabarit partiel
     f"{JOB}/Engineer/1": _job(), f"{JOB}/New/2": "<html>nouveau</html>"},
    {LIST: _list(_result("Engineer/1", "X"), following=2),  # page 2 en maintenance
     f"{LIST}?2": "<html>maintenance</html>", f"{JOB}/Engineer/1": _job()},
    {LIST: _list(_result("Engineer/1", "X"), total=2),  # lien « suivant » renommé
     f"{JOB}/Engineer/1": _job()},
])
def test_avature_site_change_erreur_explicite(sleeps, pages):
    # Une collecte vide expirerait toutes les offres de l'employeur
    with _client(sleeps, pages) as client, pytest.raises(ValueError, match=CHANGED):
        REGISTRY["avature"].fetch(BOARD, "TotalEnergies", client, keep=is_target)


def test_avature_annonce_isolee_illisible_toleree(sleeps):
    pages = {LIST: _list(*(_result(f"J/{i}", f"Job {i}") for i in range(1, 7))),
             **{f"{JOB}/J/{i}": _job() for i in range(1, 6)}, f"{JOB}/J/6": "<html></html>"}
    with _client(sleeps, pages) as client:
        payload = REGISTRY["avature"].fetch(BOARD, "TotalEnergies", client, keep=is_target)
    assert len(payload["postings"]) == 5


def test_avature_liste_trop_longue(sleeps, monkeypatch):
    monkeypatch.setattr("job_rec_ai.connectors.avature.MAX_PAGES", 1)
    with (_client(sleeps, {LIST: _list(_result("E/1", "X"), following=2)}) as client,
          pytest.raises(ValueError, match="liste incomplète")):
        REGISTRY["avature"].fetch(BOARD, "TotalEnergies", client, keep=is_target)


def test_avature_champs_nus_libelles_et_sans_titre():
    facts = _block(_field("Suisse", "Pays"), _field("GENEVE", "Ville"))
    advert = read_advert(facts + _block(_field("Une intro.")) + _block(
        _field("We need you"), _field("Python required"), _field("Lyon", "Ville"), title="Profil"))
    assert advert["facts"] == [["Pays", "Suisse"], ["Ville", "GENEVE"]]  # pas Lyon
    payload = {"ats": "avature", "company": "TotalEnergies", "board": BOARD, "postings": [
        {"url": f"{SITE}{JOB}/X/9", "title": "X", "posted": "", **advert}]}
    (job,) = REGISTRY["avature"].parse(payload)
    assert job.description_markdown == (
        "Une intro.\n\n## Profil\n\nWe need you\n\nPython required\n\nVille : Lyon")
    assert "you Python" in job.description


def test_avature_parse_vraie_fixture():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    jobs = REGISTRY["avature"].parse(payload)
    assert len(jobs) == len(payload["postings"]) == 5
    for job in jobs:
        assert len(job.description) > 500 and job.posted_at and is_target(job.location)
        assert job.description_markdown.count("## ") >= 3
        assert job.employment_type and job.category
