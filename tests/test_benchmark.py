import logging
import traceback
from functools import partial

import httpx
import pytest

from job_rec_ai import cli
from job_rec_ai.benchmark import company_key, compare, top_companies
from job_rec_ai.http import PoliteClient

KEYS = {"app_id": "id-de-test", "app_key": "cle-de-test"}


def test_company_key_ignore_la_forme_juridique():
    assert company_key("Rolex SA") == company_key("rolex") == "rolex"
    assert company_key("Philip Morris International") == "philip morris"


def test_compare_rappel_et_entreprises_non_suivies():
    leaderboard = [("Rolex SA", 40), ("Hays", 120), ("CERN", 10)]
    rows = compare(leaderboard, ours={"Rolex": 30}, tracked=["Rolex", "CERN"])
    by_name = {r.company: r for r in rows}
    assert by_name["Rolex"].recall == 0.75
    assert by_name["CERN"].ours == 0 and by_name["CERN"].recall == 0
    assert by_name["Hays"].ours is None  # un cabinet de recrutement : à ne PAS suivre


@pytest.mark.parametrize("status", [401, 403, 429])
def test_une_erreur_adzuna_ne_montre_pas_les_cles(status):
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    with (PoliteClient(transport=transport, sleep=lambda s: None) as client,
          pytest.raises(RuntimeError, match=str(status)) as caught):
        top_companies(client, "Genève", KEYS)
    shown = "".join(traceback.format_exception(caught.value))
    assert "cle-de-test" not in shown and "id-de-test" not in shown


def test_verbose_ne_journalise_pas_les_cles(monkeypatch, tmp_path, caplog):
    def handler(request):
        return httpx.Response(200, json={"leaderboard": [{"canonical_name": "Rolex", "count": 4}]})

    monkeypatch.setenv("ADZUNA_APP_ID", KEYS["app_id"])
    monkeypatch.setenv("ADZUNA_APP_KEY", KEYS["app_key"])
    monkeypatch.setattr(cli, "PoliteClient",
                        partial(PoliteClient, transport=httpx.MockTransport(handler)))
    httpx_log = logging.getLogger("httpx")
    monkeypatch.setattr(httpx_log, "level", httpx_log.level)  # rétabli après le test
    caplog.set_level(logging.INFO)
    cli.main(["--db", str(tmp_path / "jobs.duckdb"), "--verbose", "benchmark", "--where", "Genève"])
    assert "cle-de-test" not in caplog.text
