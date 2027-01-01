"""Client HTTP « poli » : un seul endroit pour les règles de collecte responsable.

- user-agent identifiable (qui collecte, et où nous contacter) ;
- respect de robots.txt, lu une fois par hôte ;
- pause minimale entre deux requêtes vers le même hôte ;
- redirections suivies une à une, chaque saut soumis aux mêmes règles (un site peut
  rediriger vers un autre hôte, qui a son propre robots.txt) ;
- 429 (trop de requêtes), 5xx et pannes réseau passagères (connexion qui n'aboutit pas) :
  on attend (Retry-After si fourni, sinon backoff exponentiel 2 s, 4 s, 8 s…) puis on
  réessaie, un nombre limité de fois ;
- défi anti-robot (Cloudflare) : on abandonne sans réessayer ni chercher à le contourner.

httpx plutôt que requests : même API, mais timeouts par défaut, HTTP/2, et un
MockTransport qui permet de tester tout ça sans réseau.
"""

import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from protego import Protego

ROBOT_NAME = "job-rec-ai"  # le nom à chercher dans robots.txt
USER_AGENT = f"{ROBOT_NAME}/0.1 (+https://github.com/mieleif/job-rec-ai)"
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_REDIRECTS = 5
# Le serveur n'a pas pu être joint, n'a pas répondu à temps (ge.ch) ou a coupé la connexion
# sans réponse (Roche) : souvent passager. RemoteProtocolError couvre aussi une réponse
# malformée, elle permanente : on accepte ~30 s de backoff perdues dans ce cas rare.
# Réessayer un POST est sûr ici car nos POST ne sont que des recherches (Workday), sans
# effet côté serveur ; un POST qui modifierait quelque chose ne doit pas passer par ce client.
RETRY_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                httpx.RemoteProtocolError)


class DisallowedByRobots(Exception):
    """robots.txt interdit cette URL à notre user-agent : on ne la demande pas."""


class BlockedByBotProtection(Exception):
    """Le site répond par un défi anti-robot (Cloudflare : en-tête « cf-mitigated: challenge »).

    Ce n'est pas une limite de débit : réessayer ne sert à rien (Workday depuis l'IP du VPS,
    02.12.2026 : défi dès la première requête), et on ne contourne pas un défi. On abandonne
    l'entreprise tout de suite. Volontairement pas une HTTPStatusError : get_html_or_skip
    ignore les 4xx d'une annonce, ce qui viderait la collecte et expirerait ses offres.
    """


class RobotsRules:
    """Les règles d'un robots.txt pour notre user-agent.

    urllib ignore les jokers et s'arrête à la première règle qui correspond : pour lui,
    « Allow: /*/careers … Disallow: / » (Avature, TotalEnergies) interdit /fr_FR/careers,
    que le site autorise. Quand il refuse, on relit donc les règles selon la norme (RFC 9309 :
    jokers, règle la plus longue) avec Protego, le lecteur de Scrapy. Seulement quand il
    refuse : les sites déjà collectés gardent exactement le même verdict. Protego cherche le nom
    du groupe n'importe où dans ce qu'on lui donne : le nom seul, sinon un groupe « GitHub »
    nous viserait à cause de l'adresse de contact.
    """

    def __init__(self, text: str):
        self._basic = RobotFileParser()
        self._basic.parse(text.splitlines())
        self._standard = Protego.parse(text)

    def allows(self, url: str) -> bool:
        return (self._basic.can_fetch(USER_AGENT, url)
                or self._standard.can_fetch(url, ROBOT_NAME))


class PoliteClient:
    def __init__(self, delay: float = 1.0, max_retries: int = 4,
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.delay = delay
        self.max_retries = max_retries
        self._sleep = sleep  # injectable : les tests ne veulent pas vraiment attendre
        self._robots: dict[str, RobotsRules] = {}
        self._last_request: dict[str, float] = {}
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=30, transport=transport,
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._client.close()

    # --- règles de politesse -------------------------------------------------------------

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rules = ""  # pas de robots.txt (404) : la convention est que tout est permis
            # robots.txt est du texte : demandé en JSON (l'en-tête par défaut), Solique répond
            # 406, qu'on prendrait pour « pas de robots.txt, tout est permis »
            response = self._send("GET", f"{origin}/robots.txt", check_robots=False,
                                  headers={"Accept": "text/plain, */*"})
            if response.status_code >= 500:
                # Serveur en panne : dans le doute, on s'abstient (RFC 9309)
                rules = "User-agent: *\nDisallow: /"
            elif response.status_code < 400:
                rules = response.text
            self._robots[origin] = RobotsRules(rules)
        return self._robots[origin].allows(url)

    def _wait_turn(self, host: str) -> None:
        elapsed = time.monotonic() - self._last_request.get(host, float("-inf"))
        if elapsed < self.delay:
            self._sleep(self.delay - elapsed)
        self._last_request[host] = time.monotonic()

    # --- requêtes ------------------------------------------------------------------------

    def _send(self, method: str, url: str, check_robots: bool = True, **kwargs) -> httpx.Response:
        for _ in range(MAX_REDIRECTS + 1):
            response = self._send_once(method, url, check_robots, **kwargs)
            if not response.is_redirect:
                return response
            following = response.next_request  # httpx calcule la cible (et GET après un 303)
            method, url = following.method, str(following.url)
            kwargs.pop("params", None)  # la cible est une URL complète
            if method == "GET":
                kwargs.pop("json", None)
        raise httpx.TooManyRedirects(f"plus de {MAX_REDIRECTS} redirections : {url}")

    def _send_once(self, method: str, url: str, check_robots: bool, **kwargs) -> httpx.Response:
        if check_robots and not self.allowed(url):
            raise DisallowedByRobots(url)
        host = urlsplit(url).netloc
        for attempt in range(self.max_retries + 1):
            self._wait_turn(host)
            try:
                response = self._client.request(method, url, follow_redirects=False, **kwargs)
            except RETRY_ERRORS:
                if attempt == self.max_retries:
                    raise
                self._sleep(2 ** (attempt + 1))
                continue
            if _is_challenge(response):
                raise BlockedByBotProtection(f"défi anti-robot ({response.status_code}) : {url}")
            if response.status_code not in RETRY_STATUSES or attempt == self.max_retries:
                return response
            self._sleep(_retry_after(response) or 2 ** (attempt + 1))
        raise AssertionError("unreachable")

    def get_json(self, url: str, **kwargs):
        response = self._send("GET", url, **kwargs)
        response.raise_for_status()
        return response.json()

    def get_html(self, url: str, **kwargs) -> str:
        response = self._send("GET", url, headers={"Accept": "text/html"}, **kwargs)
        response.raise_for_status()
        return response.text

    def post_json(self, url: str, payload: dict, **kwargs):
        response = self._send("POST", url, json=payload, **kwargs)
        response.raise_for_status()
        return response.json()


# Marqueurs de la page de défi Cloudflare, quand l'en-tête cf-mitigated manque (anciennes
# configurations). Les autres fournisseurs (Akamai, DataDome) ne sont pas reconnus.
_CHALLENGE_MARKERS = ("cf-chl", "<title>Just a moment...</title>")


def _is_challenge(response: httpx.Response) -> bool:
    """Défi anti-robot plutôt que vraie réponse (refus ou limite de débit)."""
    if response.headers.get("cf-mitigated") == "challenge":
        return True
    if response.status_code not in (403, 429, 503):
        return False
    head = response.text[:5000]
    return any(marker in head for marker in _CHALLENGE_MARKERS)


def _retry_after(response: httpx.Response) -> float | None:
    """Retry-After en secondes (la forme « date HTTP » est rare sur les API, on l'ignore)."""
    value = response.headers.get("Retry-After", "")
    # Plafonné à 5 min : un serveur qui demande d'attendre une heure, on y reviendra demain
    return min(float(value), 300.0) if value.isdigit() else None
