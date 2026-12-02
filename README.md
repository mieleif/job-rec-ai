# job-rec-ai

**Un moteur open-source de recommandation d'emplois à partir d'un CV.**

Collecte d'offres réelles dans toute la Suisse, recommandation hybride (BM25 + embeddings
multilingues Qwen3 par l'API d'Infomaniak) en ligne sur le VPS de DoxAI. La suite du projet :
enrichissement par LLM et apprentissage à partir de swipes : un « Tinder des jobs »
construit étape par étape, comme projet d'apprentissage en data engineering et data science.

## Avancement

Voir **[ROADMAP.md](ROADMAP.md)** : 9 étapes, chacune validée par des tests d'acceptation
(`checkpoints/`).
Où on en est, et les décisions prises : **[PROGRESS.md](PROGRESS.md)**.

| Étape | Statut |
|---|---|
| M0 · Setup | 🚧 en cours |
| M1 · Collecte | 🚧 4 825 offres actives chez 68 employeurs, 26 cantons (production, 02.12.2026) |
| M2 · Pipeline | ✅ collecte nocturne active sur le VPS (03:17 UTC) ; notes restantes |
| M3 · Baseline et évaluation | 🚧 baseline BM25 ; pool de 92 offres entièrement noté |
| M4 · Embeddings et recherche sémantique | 🚧 hybride BM25 + Qwen3 en production depuis le 01.12.2026 : nDCG@10 0,667 contre 0,578 pour BM25 seul |
| M5 · Enrichissement par LLM | ⏳ |
| M6 · Re-ranking | 🚧 reranker Qwen3 codé, éteint : aucun gain mesuré pour 10 à 20 fois le coût |
| M7 · Feedback et swipe | ⏳ |
| M8 · Production | 🚧 API Docker en ligne sur le VPS de DoxAI ; étapes restantes dans la roadmap |

## Collecte nationale

**En production (collecte du 2 décembre 2026) : 4 825 offres actives**, 26 cantons, 68
employeurs, toutes encodées pour l'hybride. Roche, ABB, Swiss Re, Kuehne+Nagel et Clariant,
ajoutés la veille, en apportent 215. Limite connue : 15 employeurs sur Workday (Lonza,
Julius Baer, Richemont…) sont bloqués par le défi anti-robot de Cloudflare depuis l'IP du VPS ;
leurs offres expirent 14 jours après leur dernière collecte réussie.

Première mesure, locale, des 15–16 novembre 2026 : **1 692 → 5 046 offres actives
(+198,2 %)** en passant de la Suisse romande à toute la Suisse.
[Comparaison détaillée et limites](docs/crawl-suisse-2026-11-15.md).

## Le marché romand en images (instantané historique)

1 884 offres actives collectées chez 59 employeurs de Suisse romande et une agence
(5 novembre 2026 ; Genève et Vaud seulement jusque-là). Les graphiques et leur lecture :
[`notebooks/marche-emploi.ipynb`](notebooks/marche-emploi.ipynb).

![Top 20 des employeurs](docs/img/top-employeurs.png)

![Langue des offres](docs/img/langues.png)

## Utilisation

```bash
uv run job-rec-ai boards                       # quels ATS couvrent quelles entreprises
uv run job-rec-ai crawl                        # collecte dans toute la Suisse → data/jobs.duckdb
uv run job-rec-ai stats company family         # répartition des offres actives
uv run job-rec-ai quality                      # champs vides, collectes en échec
uv run job-rec-ai search --canton GE --family "Data & IA" --sort recent --urls
uv run job-rec-ai explore                      # page HTML des offres → data/offres.html
uv run job-rec-ai recommend                    # offres les plus proches du CV (BM25), data/private/cv.pdf
uv run --env-file .env job-rec-ai embed        # encoder les offres nouvelles (pour l'hybride)
uv run job-rec-ai eval --pool                   # offres à noter → data/private/eval/annoter-leif.html
uv run job-rec-ai eval                          # P@10, MRR, nDCG@10 par méthode
uv run --env-file .env job-rec-ai eval --api   # idem, avec embeddings, hybride et rerankers
uv run --env-file .env job-rec-ai benchmark    # couverture comparée à Adzuna
uv run job-rec-ai backfill-markdown            # annonces en Markdown depuis data/raw (sans réseau)
uv run job-rec-ai backfill-language --dry-run  # langue des offres recalculée (data/raw + texte)
uv run --env-file .env job-rec-ai resolve-domains  # domaine web des employeurs (logos de DoxAI)
```

Les entreprises suivies sont dans [`data/companies.csv`](data/companies.csv), avec leur domaine
web (colonne `domain`) ; les corrections de domaine dans
[`data/company_domains.csv`](data/company_domains.csv).
La collecte accepte les offres suisses de ces entreprises, dans les 26 cantons et sans filtre
linguistique. Lonza est de nouveau collectable (Viège n'est plus hors périmètre). Cela élargit
la géographie des sources existantes ; le catalogue d'employeurs n'est pas exhaustif.

Un pays suisse explicite suffit même si la commune n'est pas reconnue. Le canton reste une
inférence partielle (noms, codes, certains NPA ; repli sur l’employeur pour JSON-LD) ;
les offres multi-sites gardent un seul canton,
celui du premier site suisse reconnu. Les filtres de canton de la CLI et de l'API restent
facultatifs. BM25 seul ne traduit pas les métiers entre langues : c'est ce qu'apportent les
embeddings multilingues de l'hybride (M4).

Collecte nocturne déjà active sur le VPS : voir [`deploy/`](deploy/README.md), notamment la
procédure du **15.11.2026** pour appliquer le périmètre suisse à l'installation existante.

## API

`uv run uvicorn job_rec_ai.api:app` (base : `JOB_REC_DB`, jeton facultatif : `JOB_REC_TOKEN`,
envoyé en `Authorization: Bearer …` sur toutes les routes sauf `/health`).

`/recommend` est hybride si `INFOMANIAK_API_TOKEN` est défini, si au moins 90 % des offres ont
un vecteur (`job-rec-ai embed`) et si l'API d'embeddings répond en moins de 4 s ; sinon, BM25
seul, sans erreur. `JOB_REC_RERANK=1` ajoute le reranker (éteint par défaut).

| Route | Rôle |
|---|---|
| `GET /health` | le service répond (sans jeton) |
| `GET /status` | offres indexées, date de chargement, classement servi (`ranking` : `hybrid` ou `bm25`), vecteurs, replis |
| `POST /recommend` | `{cv_text, k, cantons, families, first_seen_after}` → les offres les plus proches du CV, avec `match` (écart au cosinus médian du profil, comparable à un seuil) |
| `GET /jobs` | liste cherchable : `q` (BM25), `cantons`, `families`, taux, ancienneté, pagination, facettes par canton et par famille |
| `GET /jobs/{id}` | une offre, avec l'annonce en Markdown (titres, listes, gras gardés) |
| `GET /jobs/{id}/similar` | les offres les plus proches de celle-ci |
| `GET /families` | les 15 familles de métier, dans l'ordre des règles (sans « Autre ») |
| `POST /classify` | `{titles}` → les familles de ces intitulés, la plus fréquente d'abord (règles, sans modèle) |

`id` = 16 caractères hexadécimaux du SHA-256 de l'URL de l'offre. Chaque offre des quatre
routes porte `company_domain` (« vitol.com », `null` si inconnu) : le domaine nu de l'employeur,
dont DoxAI tire le logo. Il vient, par priorité, de `data/company_domains.csv` (corrections),
de la colonne `domain` de `data/companies.csv`, puis de la recherche de marques de logo.dev
(`LOGO_DEV_SECRET_KEY`, fin de collecte ou `resolve-domains`), mis en cache en base ; l'API ne
fait que lire ce cache. Contrat complet (paramètres,
formes des réponses, erreurs) : [docs/integration-doxai.md](docs/integration-doxai.md).

## Structure

```
src/job_rec_ai/     le moteur (créé à l'étape M0), l'API (api.py, catalog.py, markdown.py) et
                    la recherche hybride (embeddings.py, search.py, rerank.py)
checkpoints/        tests d'acceptation de chaque étape de la roadmap
docs/learnings/     modèle des notes personnelles (les notes vivent dans Notion, privées)
```

## Licence

MIT (à confirmer)
