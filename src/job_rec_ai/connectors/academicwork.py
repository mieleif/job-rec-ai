"""Connecteur Academic Work : agence de placement, site maison (Next.js) sans JSON-LD.

Exception à la règle « un connecteur par ATS », comme le CERN : l'agence publie des postes
juniors et des missions de clients souvent anonymes, absents des sites des employeurs. Son
robots.txt interdit /api/ (d'où vient la liste affichée) mais autorise les pages d'annonces
et annonce un sitemap. On lit donc :
    GET https://www.academicwork.ch/sitemap.xml    toutes les pages, dont …/j/<titre>/<id>
    GET …/j/<titre>/<id>                           l'annonce
L'annonce est dans la page sous forme d'objet : les données que le serveur transmet à React
(« flight », des appels self.__next_f.push). Plus riche et plus stable que les classes CSS
(date de publication, ville, langue, sections), mais ce format interne peut changer avec le
site : d'où l'erreur explicite si plus aucune annonce n'est lisible.
"""

import json
import logging
import re
from html import escape, unescape

from markdown_it import MarkdownIt

from job_rec_ai.connectors.base import (
    LocationFilter,
    build_jobs,
    envelope,
    get_html_or_skip,
    parse_date,
)
from job_rec_ai.http import PoliteClient
from job_rec_ai.markdown import html_to_markdown
from job_rec_ai.models import Job
from job_rec_ai.text import clean_html, normalize

log = logging.getLogger(__name__)

# <loc>https://www.academicwork.ch/offres-emploi/j/<titre>/AFD0FM</loc>
_AD_URL = re.compile(r"<loc>\s*([^<\s]+/j/[^/<\s]+/([A-Z0-9]+))/?\s*</loc>")
_PUSH = "self.__next_f.push("
_ROW = re.compile(rb"([0-9a-f]+):")
_TEXT_ROW = re.compile(rb"T([0-9a-f]+),")
_REFERENCE = re.compile(r"\$([0-9a-f]+)")
_DECODER = json.JSONDecoder()
# Les sections sont rédigées en Markdown (gras, titres, listes, liens) : on passe par le HTML
# pour que clean_html et html_to_markdown fassent leur travail habituel (texte brut d'un côté,
# Markdown restreint et sans HTML étranger de l'autre).
_MARKDOWN = MarkdownIt("commonmark", {"breaks": True})

# Ce que lit parse : on n'archive que ces champs. Surtout pas « owningCm », le nom et
# l'e-mail du recruteur : une donnée personnelle dont on n'a pas l'usage.
_ARCHIVED = ("shortAdvertId", "advertTitle", "advertText", "language", "publishTimestamp",
             "locations", "locationCity", "jobCategory", "role", "jobType", "workExtent",
             "summary")
_SECTIONS = ("clientInformation", "yourNewWorkplace", "workTasks", "requirements")
# Les faits de l'encadré, sans le lieu ni le type de contrat (déjà dans leurs propres champs)
_FACTS = ("startDate", "workExtent", "other")


def flight_data(html: str) -> str:
    """Les morceaux de données React de la page, recollés : self.__next_f.push([1,"…"])."""
    chunks, position = [], 0
    while (position := html.find(_PUSH, position)) >= 0:
        position += len(_PUSH)
        try:
            chunk, _ = _DECODER.raw_decode(html, position)
        except json.JSONDecodeError:
            continue
        if isinstance(chunk, list) and len(chunk) == 2 and isinstance(chunk[1], str):
            chunks.append(chunk[1])
    return "".join(chunks)


def text_rows(flight: str) -> dict[str, str]:
    """{identifiant: texte} des textes longs, rangés à part : « 56:T45c,- Tu possèdes… ».

    Une ligne va jusqu'au retour à la ligne, sauf un texte (T), qui annonce sa longueur en
    octets (hexadécimal) et peut contenir des retours à la ligne : d'où le parcours en octets.
    """
    data, rows, position = flight.encode(), {}, 0
    while position < len(data):
        row = _ROW.match(data, position)
        text = _TEXT_ROW.match(data, row.end()) if row else None
        if text:
            end = text.end() + int(text.group(1), 16)
            rows[row.group(1).decode()] = data[text.end():end].decode(errors="replace")
            position = end
        else:
            newline = data.find(b"\n", position)
            position = newline + 1 if newline >= 0 else len(data)
    return rows


def _resolve(value, texts: dict[str, str]):
    """Remplace « $56 » par le texte qu'il désigne, dans toute la structure. React double le
    « $ » d'un vrai texte qui commence ainsi ; une référence inconnue vaut une absence."""
    if isinstance(value, dict):
        return {k: _resolve(v, texts) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, texts) for v in value]
    if isinstance(value, str) and value.startswith("$"):
        if value.startswith("$$"):
            return value[1:]
        reference = _REFERENCE.fullmatch(value)
        text = texts.get(reference.group(1)) if reference else None
        if text is None:
            log.warning("référence React non résolue : %s", value[:40])
        return text
    return value


def read_advert(html: str) -> dict | None:
    """L'annonce de la page, réduite à ce qu'on archive ; None si la page n'en contient pas."""
    flight = flight_data(html)
    for match in re.finditer(r'"advert":(?=\{)', flight):
        try:
            advert, _ = _DECODER.raw_decode(flight, match.end())
        except json.JSONDecodeError:
            continue
        # La page porte aussi des résumés d'annonces voisines, sans texte
        if isinstance(advert.get("advertText"), dict):
            kept = {key: advert.get(key) for key in _ARCHIVED}
            return _resolve(kept, text_rows(flight))
    return None


def _places(advert: dict) -> list[str]:
    """« Carouge GE, CH » pour chaque lieu, sans doublon (« Zurich » et « Zürich » pour deux
    adresses) ; à défaut, la ville affichée (le site est suisse)."""
    places = {}
    for place in advert.get("locations") or []:
        if city := (place.get("city") or "").strip():
            text = ", ".join(p for p in (city, place.get("country")) if p)
            places[normalize(text)] = text
    city = (advert.get("locationCity") or "").strip()
    return list(places.values()) or ([f"{city}, CH"] if city else [])


def _label(advert: dict, field: str) -> str | None:
    return (advert.get(field) or {}).get("label")


def _html(advert: dict) -> str:
    """L'annonce entière en HTML : accroche, sections, puis les faits de l'encadré."""
    texts, summary = advert["advertText"], advert.get("summary") or {}
    parts = [_MARKDOWN.render(texts.get("leadIn") or "")]
    for name in _SECTIONS:
        section = texts.get(name) or {}
        if text := section.get("text"):
            parts += [f"<h2>{escape(section.get('title') or '')}</h2>", _MARKDOWN.render(text)]
    # Texte simple, pas du Markdown : « 1. November » y deviendrait une liste numérotée
    facts = [f"<li>{escape(unescape(fact['title']))} : {escape(unescape(fact['text']))}</li>"
             for fact in (summary.get(name) or {} for name in _FACTS)
             if fact.get("title") and fact.get("text")]
    if facts:
        parts.append(f"<ul>{''.join(facts)}</ul>")
    return "".join(parts)


class AcademicWorkConnector:
    name = "academicwork"

    def fetch(self, board: str, company: str, client: PoliteClient,
              keep: LocationFilter) -> dict:
        ads = {}  # par identifiant : une annonce traduite aurait une URL par langue
        for url, ad_id in _AD_URL.findall(client.get_html(board)):
            ads.setdefault(ad_id, unescape(url))
        if not ads:
            raise ValueError(f"aucune annonce dans {board}")

        postings, readable = [], 0
        for url in ads.values():
            page = get_html_or_skip(client, url)  # retirée mais encore dans le sitemap : None
            advert = read_advert(page) if page else None
            if advert is None:
                if page:  # page servie, mais sans annonce : à voir si cela se répète
                    log.warning("pas d'annonce lisible dans %s", url)
                continue
            readable += 1
            if any(keep(place) for place in _places(advert)):
                postings.append({"url": url, "advert": advert})
        if not readable:
            raise ValueError(f"aucune annonce lisible depuis {board} : le site a changé ?")
        return envelope(self.name, company, board, postings)

    def parse(self, payload: dict) -> list[Job]:
        def to_fields(posting: dict) -> dict:
            advert = posting["advert"]
            content = _html(advert)
            return {
                "title": advert["advertTitle"],
                "url": posting["url"],
                "location": " / ".join(_places(advert)),
                "language": advert.get("language"),
                "description": clean_html(content),
                "description_markdown": html_to_markdown(content),
                "posted_at": parse_date(advert.get("publishTimestamp")),
                "source_id": advert["shortAdvertId"],
                # « Temps plein, Mission »
                "employment_type": ", ".join(
                    label for field in ("workExtent", "jobType")
                    if (label := _label(advert, field))) or None,
                "category": " / ".join(
                    label for field in ("jobCategory", "role")
                    if (label := _label(advert, field))) or None,
            }

        return build_jobs(payload, to_fields)
