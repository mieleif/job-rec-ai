from datetime import datetime, timedelta

import pytest

from job_rec_ai import pipeline, storage
from job_rec_ai.models import Job

COMPANIES = [
    {"company": "Acme", "sector": "Industrie", "canton": "GE", "careers_url": None,
     "ats": "workday", "board": "https://acme.wd3.myworkdayjobs.com/Acme_Careers"},
    {"company": "Acme Recherche", "sector": "Recherche", "canton": "GE", "careers_url": None,
     "ats": "smartrecruiters", "board": "ACME"},
    {"company": "Panne SA", "sector": "Banque", "canton": "GE", "careers_url": None,
     "ats": "workday", "board": "https://panne.wd1.myworkdayjobs.com/Careers"},
    {"company": "Inconnue SA", "sector": "Banque", "canton": "GE", "careers_url": None,
     "ats": "icims", "board": None},
]


@pytest.fixture
def con():
    c = storage.connect(":memory:")
    yield c
    c.close()


def _count(con, where="TRUE"):
    return con.execute(f"SELECT count(*) FROM jobs WHERE {where}").fetchone()[0]


def test_crawl_isole_les_pannes(con, client, tmp_path):
    report = pipeline.crawl(con, [dict(c) for c in COMPANIES], client, raw_dir=tmp_path)
    assert [name for name, *_ in report.ok] == ["Acme", "Acme Recherche"]
    assert [name for name, _ in report.errors] == ["Panne SA"]
    assert report.skipped == [("Inconnue SA", "pas de connecteur « icims »")]
    assert _count(con) == 6
    assert len(list(tmp_path.glob("*/*.json.gz"))) == 2  # bronze archivé


def test_crawl_idempotent(con, client, tmp_path):
    companies = [dict(c) for c in COMPANIES[:2]]
    pipeline.crawl(con, companies, client, raw_dir=tmp_path)
    first = con.execute("SELECT url, first_seen FROM jobs ORDER BY url").fetchall()
    pipeline.crawl(con, companies, client, raw_dir=tmp_path)
    second = con.execute("SELECT url, first_seen FROM jobs ORDER BY url").fetchall()
    assert first == second  # mêmes offres, et first_seen n'a pas bougé


def test_enrichissement(con, client, tmp_path):
    pipeline.crawl(con, [dict(c) for c in COMPANIES[:2]], client, raw_dir=tmp_path)
    row = storage.search(con, company="acme recherche", text="données")[0]
    assert row["canton"] == "GE" and row["language"] == "fr"
    assert row["family"] == "Data & IA" and row["sector"] == "Recherche"
    compta = storage.search(con, text="comptable")[0]
    assert (compta["canton"], compta["workload_min"], compta["workload_max"]) == ("ZH", 80, 100)


def _job(n, title="Data Engineer"):
    return Job(title=title, company="Acme", url=f"https://acme.example/jobs/{n}",
               location="Genève", description="Pipelines.", source="workday")


@pytest.mark.parametrize("source", ["jsonld", "umantis", "solique"])
def test_canton_de_repli_celui_de_l_employeur(con, source):
    storage.upsert_companies(con, [{**COMPANIES[0], "company": "Acme"}])  # Acme : GE
    sans_ville = {"location": "Place du Bourg-de-Four 1"}
    maison = _job(1).model_copy(update={**sans_ville, "source": source})
    ats = _job(2, "Analyste").model_copy(update=sans_ville)  # source workday
    storage.upsert_jobs(con, [pipeline.enrich(maison), pipeline.enrich(ats)],
                        datetime(2026, 10, 1))
    assert con.execute("SELECT count(*) FROM jobs WHERE canton IS NULL").fetchone() == (2,)
    # gold : repli pour le site maison seulement (une multinationale publie hors de son canton)
    assert [r["title"] for r in storage.search(con, canton="GE")] == ["Data Engineer"]


def test_expiration_seulement_apres_succes(con):
    t1, t2 = datetime(2026, 10, 1), datetime(2026, 10, 2)
    storage.upsert_jobs(con, [pipeline.enrich(_job(1)), pipeline.enrich(_job(2))], t1)
    storage.upsert_jobs(con, [pipeline.enrich(_job(2))], t2)
    assert storage.expire_missing(con, "Acme", "workday", t2) == 1
    assert _count(con, "active") == 1
    # L'offre 1 réapparaît : elle redevient active, avec sa date d'apparition d'origine
    storage.upsert_jobs(con, [pipeline.enrich(_job(1))], datetime(2026, 10, 3))
    assert con.execute("SELECT active, first_seen FROM jobs WHERE url LIKE '%/1'").fetchone() \
        == (True, t1)


def test_search_facettes_et_tri(con):
    rows = [pipeline.enrich(_job(1, "Data Engineer")), pipeline.enrich(_job(2, "Comptable")),
            pipeline.enrich(_job(3, "Stagiaire Data"))]
    storage.upsert_jobs(con, rows, datetime(2026, 10, 1))
    assert {r["title"] for r in storage.search(con, family="data & ia")} == \
        {"Data Engineer", "Stagiaire Data"}
    assert [r["title"] for r in storage.search(con, seniority="Stage / Apprentissage")] == \
        ["Stagiaire Data"]
    assert [r["title"] for r in storage.search(con, sort="title")] == \
        ["Comptable", "Data Engineer", "Stagiaire Data"]
    with pytest.raises(ValueError):
        storage.search(con, salaire="100k")
    assert dict(storage.counts(con, "family"))["Data & IA"] == 2


def test_replay_reconstruit_la_base(con, client, tmp_path):
    pipeline.crawl(con, [dict(c) for c in COMPANIES[:2]], client, raw_dir=tmp_path)
    fresh = storage.connect(":memory:")
    assert pipeline.replay(fresh, raw_dir=tmp_path) == 6
    assert _count(fresh) == 6


def test_rederive(con):
    storage.upsert_jobs(con, [pipeline.enrich(_job(1, "Data Engineer"))], datetime(2026, 10, 1))
    con.execute("UPDATE jobs SET family = 'Autre', canton = NULL")
    assert pipeline.rederive(con) == pipeline.Rederived(recalculated=1, out_of_scope=0)
    assert storage.counts(con, "family") == [("Data & IA", 1)]
    assert storage.counts(con, "canton") == [("GE", 1)]


def test_rederive_desactive_les_offres_sorties_du_perimetre(con):
    """Une ancienne attribution erronée de canton ne doit pas garder une offre étrangère."""
    abroad = _job(2, "Data Analyst").model_copy(update={"location": "Paris, France"})
    storage.upsert_jobs(con, [pipeline.enrich(j) for j in (_job(1, "Data Engineer"), abroad)],
                        datetime(2026, 10, 1))
    con.execute("UPDATE jobs SET canton = 'VS' WHERE location LIKE 'Paris%'")  # anciennes règles
    assert pipeline.rederive(con).out_of_scope == 1
    assert storage.counts(con, "canton") == [("GE", 1)]


def _posting(i):
    """Une offre brute minimale, au format Greenhouse (le plus simple des ATS couverts)."""
    return {"id": i, "title": f"Analyste {i}", "location": {"name": "Genève"},
            "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{i}"}


def test_replay_rejoue_aussi_les_expirations(con, tmp_path):
    def payload(day, ids):
        return {"ats": "greenhouse", "company": "Acme", "board": "ACME",
                "fetched_at": f"2026-10-0{day}T06:00:00+00:00",
                "postings": [_posting(i)
                             for i in ids]}

    pipeline.save_raw(payload(1, ["1", "2"]), tmp_path)
    pipeline.save_raw(payload(2, ["2"]), tmp_path)  # l'offre 1 a disparu le 2 octobre
    assert pipeline.replay(con, raw_dir=tmp_path) == 3
    assert storage.totals(con) == (1, 2)


def test_boards_verifies_par_les_collectes(con, client, tmp_path):
    pipeline.crawl(con, [dict(c) for c in COMPANIES], client, raw_dir=tmp_path)
    assert storage.verified_companies(con) == {"Acme", "Acme Recherche"}


def _payload(ids, at="2026-10-02T06:00:00+00:00"):
    return {"ats": "greenhouse", "company": "Acme", "board": "ACME", "fetched_at": at,
            "postings": [_posting(i)
                         for i in ids]}


def test_alerte_collecte_vide(con):
    pipeline.ingest(con, _payload(["1", "2"], at="2026-10-01T06:00:00+00:00"))
    result = pipeline.ingest(con, _payload([]))  # l'ATS ne renvoie plus rien
    assert (result.loaded, result.expired, result.suspect) == (0, 2, True)
    assert _count(con, "active") == 0  # on s'aligne quand même sur la source


def test_alerte_disparition_massive_puis_retour(con):
    ids = [str(i) for i in range(10)]
    pipeline.ingest(con, _payload(ids, at="2026-10-01T06:00:00+00:00"))
    result = pipeline.ingest(con, _payload(ids[:3]))  # 7 sur 10 : suspect
    assert (result.expired, result.suspect) == (7, True)
    # C'était une panne : tout revient le lendemain, avec la date d'apparition d'origine
    result = pipeline.ingest(con, _payload(ids, at="2026-10-03T06:00:00+00:00"))
    assert (result.expired, result.suspect) == (0, False)
    assert _count(con, "active AND first_seen = TIMESTAMP '2026-10-01 06:00:00'") == 10


@pytest.mark.parametrize(("missing", "active", "loaded", "suspect"), [
    (0, 10, 10, False),  # rien ne disparaît
    (2, 10, 8, False),   # retraits ordinaires
    (6, 10, 4, True),    # plus de la moitié, et au moins MIN_SUSPECT
    (3, 4, 1, False),    # petite entreprise : 3 sur 4 reste plausible
    (3, 3, 0, True),     # plus rien du tout : toujours suspect
])
def test_expiration_is_suspect(missing, active, loaded, suspect):
    assert pipeline.expiration_is_suspect(missing, active, loaded) is suspect


def test_bronze_une_archive_par_collecte(tmp_path):
    pipeline.save_raw(_payload(["1"], at="2026-10-02T06:00:00+00:00"), tmp_path)
    pipeline.save_raw(_payload(["1"], at="2026-10-02T18:30:05+00:00"), tmp_path)
    names = sorted(p.name for p in tmp_path.glob("*/*.json.gz"))
    assert names == ["greenhouse__acme__060000.json.gz",
                     "greenhouse__acme__183005.json.gz"]


def test_crawl_signale_les_suspects(con, client, tmp_path, monkeypatch):
    # Deux collectes à heures fixes (le vrai fetch horodate à la seconde : trop serré ici)
    payloads = iter([_payload(["1", "2"], at="2026-10-01T06:00:00+00:00"), _payload([])])
    monkeypatch.setattr(pipeline, "fetch_company", lambda company, client: next(payloads))
    # Collectes datées d'octobre mais lancées aujourd'hui : sans ça, MAX_UNSEEN les expirerait
    monkeypatch.setattr(pipeline, "MAX_UNSEEN", timedelta(days=3650))
    companies = [{**COMPANIES[1], "company": "Acme", "ats": "greenhouse"}]
    assert pipeline.crawl(con, companies, client, raw_dir=tmp_path).suspect == []
    assert pipeline.crawl(con, companies, client, raw_dir=tmp_path).suspect == [("Acme", 2)]
    assert storage.failing_companies(con) == [
        ("Acme", "greenhouse", "suspect", "2 offres disparues d'un coup")]


def test_quality(con):
    rows = [pipeline.enrich(_job(1)), pipeline.enrich(_job(2))]
    rows[1]["description"] = ""
    storage.upsert_jobs(con, rows, datetime(2026, 10, 1))
    (q,) = storage.quality(con)
    assert (q["source"], q["active"]) == ("workday", 2)
    assert (q["empty_description"], q["short_description"]) == (0.5, 1.0)
    assert q["no_date"] == 1.0 and q["no_canton"] == 0.0


def test_collecte_interrompue_visible(con, client, tmp_path, monkeypatch):
    companies = [dict(c) for c in COMPANIES[:2]]
    real_ingest = pipeline.ingest

    def die_on_second(con, payload):
        if payload["company"] == "Acme Recherche":
            raise KeyboardInterrupt  # processus tué : pas une Exception, crawl ne l'attrape pas
        return real_ingest(con, payload)

    monkeypatch.setattr(pipeline, "ingest", die_on_second)
    with pytest.raises(KeyboardInterrupt):
        pipeline.crawl(con, companies, client, raw_dir=tmp_path)
    stopped = storage.interrupted_crawl(con)
    assert (stopped.done, stopped.missing) == (["Acme"], ["Acme Recherche"])
    assert stopped.in_progress == "Acme Recherche"

    monkeypatch.setattr(pipeline, "ingest", real_ingest)
    # Une collecte partielle d'une AUTRE entreprise ne rattrape rien : l'alerte reste
    pipeline.crawl(con, companies, client, raw_dir=tmp_path, only=["acme"])
    assert storage.interrupted_crawl(con).missing == ["Acme Recherche"]
    # Recollecter celle qui manquait suffit à effacer l'alerte
    pipeline.crawl(con, companies, client, raw_dir=tmp_path, only=["acme recherche"])
    assert storage.interrupted_crawl(con) is None


def test_collecte_partielle_only(con, client, tmp_path):
    pipeline.crawl(con, [dict(c) for c in COMPANIES], client, raw_dir=tmp_path, only=["acme"])
    (planned,) = con.execute("SELECT planned FROM crawls").fetchone()
    assert planned == ["Acme"]  # le plan ne contient que les entreprises demandées
    assert storage.interrupted_crawl(con) is None


def test_offres_d_agence_marquees(con, tmp_path):
    from job_rec_ai.companies import load_companies
    csv = tmp_path / "companies.csv"
    csv.write_text("company,sector,canton,careers_url,ats,board,publisher_type\n"
                   "Acme,Industrie,GE,,workday,,\n"
                   "Placement SA,Recrutement & intérim,GE,,jsonld,,agence\n", encoding="utf-8")
    companies = load_companies(csv)
    assert [c["publisher_type"] for c in companies] == ["employeur", "agence"]  # défaut
    storage.upsert_companies(con, companies)
    agency_job = _job(2).model_copy(update={"company": "Placement SA"})
    storage.upsert_jobs(con, [pipeline.enrich(_job(1)), pipeline.enrich(agency_job)],
                        datetime(2026, 10, 1))
    assert [r["company"] for r in storage.search(con, publisher_type="agence")] == ["Placement SA"]
    assert dict(storage.counts(con, "publisher_type")) == {"employeur": 1, "agence": 1}


def test_canton_de_repli_pas_pour_une_agence(con):
    # « Schweiz » sans ville : le siège de l'agence (ZH) ne dit rien du lieu de travail
    storage.upsert_companies(con, [
        {"company": "Canton SA", "sector": "x", "canton": "GE", "ats": "jsonld",
         "publisher_type": "employeur"},
        {"company": "Placement SA", "sector": "x", "canton": "ZH", "ats": "jsonld",
         "publisher_type": "agence"}])
    jobs = [_job(n).model_copy(update={"company": company, "source": "jsonld",
                                       "location": "Schweiz, CH"})
            for n, company in enumerate(("Canton SA", "Placement SA"), start=1)]
    storage.upsert_jobs(con, [pipeline.enrich(j) for j in jobs], datetime(2026, 10, 1))
    assert {r["company"]: r["canton"] for r in storage.search(con)} == {
        "Canton SA": "GE", "Placement SA": None}


def test_entreprise_exclue():
    company = {**COMPANIES[0], "blocked": "robots.txt interdit le site"}
    assert pipeline.skip_reason(company) == "exclue : robots.txt interdit le site"
    assert pipeline.skip_reason(COMPANIES[0]) is None  # pas de colonne blocked : collectable


def test_rederive_garde_une_offre_suisse_sans_canton(con):
    job = _job(1).model_copy(update={"location": "Remote, Switzerland"})
    storage.upsert_jobs(con, [pipeline.enrich(job)], datetime(2026, 10, 1))
    con.execute("UPDATE jobs SET canton = 'GE'")
    assert pipeline.rederive(con).out_of_scope == 0
    assert con.execute("SELECT canton, active FROM jobs").fetchone() == (None, True)


def test_lonza_collectable():
    from job_rec_ai.companies import load_companies
    lonza = next(c for c in load_companies() if c["company"] == "Lonza")
    assert pipeline.skip_reason(lonza) is None


def test_offres_non_revues_depuis_14_jours_expirees(con, client, tmp_path):
    """Workday bloqué depuis le VPS : sans ce filet, ses offres restaient actives pour toujours."""
    vieille = datetime.now() - timedelta(days=16)
    storage.upsert_jobs(con, [pipeline.enrich(_job(1)), pipeline.enrich(_job(2))], vieille)
    # une entreprise réussit (Acme Recherche), une échoue (Panne SA) : le filet s'applique
    report = pipeline.crawl(con, [dict(c) for c in COMPANIES[1:3]], client, raw_dir=tmp_path)
    assert [name for name, _ in report.errors] == ["Panne SA"]
    assert report.stale == [("Acme", 2)]
    assert _count(con, "company = 'Acme' AND active") == 0


def test_collecte_partielle_n_expire_pas_les_autres(con, client, tmp_path):
    storage.upsert_jobs(con, [pipeline.enrich(_job(1))], datetime.now() - timedelta(days=16))
    report = pipeline.crawl(con, [dict(c) for c in COMPANIES], client, raw_dir=tmp_path,
                            only=["Acme Recherche"])
    assert report.stale == []
    assert _count(con, "url = 'https://acme.example/jobs/1' AND active") == 1


def test_collecte_sans_aucun_succes_n_expire_rien(con, client, tmp_path):
    """Réseau du VPS coupé après un long arrêt : ne pas vider le catalogue d'un coup."""
    storage.upsert_jobs(con, [pipeline.enrich(_job(1))], datetime.now() - timedelta(days=16))
    report = pipeline.crawl(con, [dict(c) for c in COMPANIES[2:3]], client, raw_dir=tmp_path)
    assert report.ok == [] and report.stale == []
    assert _count(con, "active") == 1
