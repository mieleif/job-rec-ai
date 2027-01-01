import httpx
import pytest
from fake_ats import transport

from job_rec_ai.connectors.base import get_html_or_skip
from job_rec_ai.http import BlockedByBotProtection, DisallowedByRobots, PoliteClient, RobotsRules


def make_client(handler, sleeps):
    return PoliteClient(delay=1.0, transport=transport(handler), sleep=sleeps.append)


def test_respecte_robots_txt():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, []) as client:
        assert client.get_json("https://x.example/public") == {"ok": True}
        with pytest.raises(DisallowedByRobots):
            client.get_json("https://x.example/private/jobs")


def test_robots_en_panne_on_s_abstient():
    with make_client(lambda r: httpx.Response(503), []) as client:
        assert not client.allowed("https://down.example/jobs")


def test_429_attend_retry_after_puis_reessaie(sleeps):
    calls = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, sleeps) as client:
        assert client.get_json("https://x.example/jobs") == {"ok": True}
    assert len(calls) == 2
    assert 7.0 in sleeps


def test_5xx_persistant_finit_par_echouer(sleeps):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(502)

    with make_client(handler, sleeps) as client, pytest.raises(httpx.HTTPStatusError):
        client.get_json("https://x.example/jobs")
    assert [s for s in sleeps if s >= 2] == [2, 4, 8, 16]  # backoff exponentiel


def test_panne_reseau_passagere_reessaie(sleeps):
    calls = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls.append(1)
        if len(calls) < 3:  # deux connexions qui n'aboutissent pas, puis le serveur répond
            raise httpx.ConnectTimeout("le serveur ne répond pas", request=request)
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, sleeps) as client:
        assert client.get_json("https://x.example/jobs") == {"ok": True}
    assert len(calls) == 3 and [s for s in sleeps if s >= 2] == [2, 4]


def test_connexion_coupee_par_le_serveur_reessaie(sleeps):
    """Roche (16.11.2026) : « Server disconnected without sending a response », passager."""
    calls = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls.append(1)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("Server disconnected", request=request)
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, sleeps) as client:
        assert client.get_json("https://x.example/jobs") == {"ok": True}
    assert len(calls) == 2 and [s for s in sleeps if s >= 2] == [2]  # pause avant de réessayer


def test_defi_cloudflare_abandonne_sans_reessayer(sleeps):
    """Workday depuis le VPS (02.12.2026) : 429 + « cf-mitigated: challenge » dès la 1re requête."""
    calls = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls.append(1)
        return httpx.Response(429, headers={"cf-mitigated": "challenge"}, text="<html>")

    with make_client(handler, sleeps) as client, pytest.raises(BlockedByBotProtection):
        client.post_json("https://x.example/jobs", {})
    assert len(calls) == 1 and not [s for s in sleeps if s >= 2]


def test_defi_cloudflare_sur_une_annonce_fait_echouer_l_entreprise():
    """Pas d'« annonce ignorée » : une collecte vidée expirerait toutes les offres."""
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403, headers={"cf-mitigated": "challenge"})

    with make_client(handler, []) as client, pytest.raises(BlockedByBotProtection):
        get_html_or_skip(client, "https://x.example/job/1")


def test_defi_cloudflare_reconnu_a_sa_page_sans_l_en_tete():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403, text="<html><title>Just a moment...</title>"
                                        "<script src='/cdn-cgi/challenge-platform/cf-chl'>")

    with make_client(handler, []) as client, pytest.raises(BlockedByBotProtection):
        client.get_html("https://x.example/job/1")


def test_annonce_freinee_par_429_fait_echouer_l_entreprise(sleeps):
    """Un 429 qui persiste n'est pas une annonce disparue : ne pas vider la collecte."""
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(429)

    with make_client(handler, sleeps) as client, pytest.raises(httpx.HTTPStatusError):
        get_html_or_skip(client, "https://x.example/job/1")


def test_panne_reseau_persistante_finit_par_echouer(sleeps):
    def handler(request):
        raise httpx.ConnectError("hôte injoignable", request=request)

    with make_client(handler, sleeps) as client, pytest.raises(httpx.ConnectError):
        client.get_json("https://x.example/jobs", check_robots=False)
def test_redirection_vers_un_autre_hote_respecte_son_robots(sleeps):
    seen = []

    def handler(request):
        seen.append((request.url.host, request.url.path))
        if request.url.host == "a.example":
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(302, headers={"Location": "https://b.example/jobs/"})
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        return httpx.Response(200, text="interdit")

    with make_client(handler, sleeps) as client, pytest.raises(DisallowedByRobots):
        client.get_html("https://a.example/careers")
    assert ("b.example", "/robots.txt") in seen and ("b.example", "/jobs/") not in seen


def test_redirection_autorisee_est_suivie():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/old":
            return httpx.Response(301, headers={"Location": "/new"})
        return httpx.Response(200, json={"path": request.url.path})

    with make_client(handler, []) as client:
        assert client.get_json("https://x.example/old") == {"path": "/new"}


def test_user_agent_identifiable():
    seen = []

    def handler(request):
        seen.append(request.headers["User-Agent"])
        return httpx.Response(404 if request.url.path == "/robots.txt" else 200, json={})

    with make_client(handler, []) as client:
        client.get_json("https://x.example/jobs")
    assert all("job-rec-ai" in ua and "github.com" in ua for ua in seen)


@pytest.mark.parametrize("path, allowed", [
    ("/fr_FR/careers/JobDetail/X/1", True),   # joker : urllib seul dirait non
    ("/careers/SearchJobs/", True),
    ("/fr_FR/interne", False),
    ("/fr_FR/careers/x?qtvc=1", False),       # la règle la plus longue l'emporte
])
def test_robots_jokers_et_regle_la_plus_longue(path, allowed):
    rules = RobotsRules("User-agent: *\nAllow: /$\nAllow: /careers\nAllow: /*/careers\n"
                        "Disallow: /*/careers/*qtvc=\nDisallow: /")
    assert rules.allows(f"https://x.example{path}") is allowed


def test_robots_interdiction_qui_nous_vise():
    rules = RobotsRules("User-agent: job-rec-ai\nDisallow: /\n\nUser-agent: *\nAllow: /")
    assert not rules.allows("https://x.example/jobs")


def test_robots_groupe_d_un_autre_robot():
    # « github » est dans l'adresse de contact de notre user-agent, pas dans notre nom
    rules = RobotsRules("User-agent: GitHub\nAllow: /\n\nUser-agent: *\nDisallow: /")
    assert not rules.allows("https://x.example/jobs")


def test_robots_demande_en_texte():
    """Solique répond 406 à « Accept: application/json » : son robots.txt serait ignoré."""
    def handler(request):
        if request.url.path == "/robots.txt":
            if "text/plain" not in request.headers["accept"]:
                return httpx.Response(406)
            return httpx.Response(200, text="User-agent: *\nDisallow: /prive/")
        return httpx.Response(200)

    with PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda s: None) as client:
        assert not client.allowed("https://x.example/prive/1")
        assert client.allowed("https://x.example/public/1")
