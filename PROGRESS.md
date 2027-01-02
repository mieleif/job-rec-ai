# Avancement

Le carnet de bord du projet : où on en est, ce qu'on a décidé et pourquoi, la suite.
Les tâches cochables restent dans [ROADMAP.md](ROADMAP.md) ; ce fichier ne les recopie pas.

_Dernière mise à jour : 2027-01-02_

## Où on en est

| Étape | Checkpoint | Ce qui reste |
|---|---|---|
| M0 · Setup | 9/9 (avec une note locale, voir « Contraintes ») | règles perso dans `CLAUDE.md`, Milestones GitHub, questions de contrôle |
| M1 · Collecte | **8/8** (fixtures réelles pour les 20 connecteurs) | **9 640 offres actives** en production, 26 cantons, 115 employeurs réussis sur 135 (collecte du 01.01.2027) ; 18 sources Workday en 429 ; note HTTP et questions de contrôle restantes |
| M2 · Pipeline | 7/7 (livrable : [notebook « 5 graphiques »](notebooks/marche-emploi.ipynb)) | timer actif sur le VPS (03:17 UTC) ; note ETL/ELT, questions de contrôle |
| M3 · Baseline | code 6/6 ; BM25 en production (`recommend`), nDCG@10 0,779 sur 38 offres notées | 3-4 CV anonymisés de plus, note « mesurer avant d'optimiser », questions de contrôle |
| M4 → M6 | embeddings, hybride et reranker par l'API Infomaniak codés (checkpoint M4 5/5) ; **hybride BM25 + Qwen3 en production sur le VPS depuis le 01.12** (PR #26) ; pool de 92 entièrement noté : hybride `bm25+qwen3-8b · cv` 0,667 contre `bm25 · cv` 0,578 de nDCG@10, rerankers sans gain | robustesse (un seul CV), latence de l'API Infomaniak ; voir « Prochaines étapes » |
| M8 · Production | API déployée sur le VPS, checkpoint API 3/3 lors de sa préparation | suivi et livrables restants dans ROADMAP.md |

Tests du projet : 670 réussis (2027-01-02) ; Ruff valide.

## Décisions

- **2027-01-02 · Hirslanden : nouvelle adresse, `jobs.hirslanden.ch/Hirslanden`.** Parti du site
  commun de Mediclinic, dont le sitemap ne liste plus que l'Afrique du Sud et le Moyen-Orient.
  La collecte échouait chaque nuit depuis le 05.12 et ses offres ont expiré à 14 jours ;
  personne ne l'a vu parmi les échecs Workday habituels. Même ATS (SuccessFactors), même
  chemin : seule l'adresse change. 349 annonces au sitemap, 40 testées, 40 lues ; sitemap et
  une annonce lus depuis le VPS. Offres de retour à la première collecte après déploiement.
- **2027-01-02 · Les employeurs des PR #34 à #42 passent depuis le VPS.** Version `6a765b3`
  déployée le 01.01 ; collecte du 02.01 : 65 employeurs nouveaux ou rebranchés sur 65
  (7 864 offres), 9 619 offres actives, 3 h 13 sur 6 h permises. 20 échecs : 18 Workday
  (Cloudflare), Specitec (robots.txt), Hirslanden.

- **2027-01-02 · Workday : seule la facette pays standard filtre côté serveur.** La revue de
  la PR #33 a retiré la reconnaissance de `Location_Country` et `Country` : rien ne prouve que
  ces facettes, propres à chaque employeur, comptent les lieux secondaires d'une offre. Or les
  3 offres suisses vues chez HP en novembre avaient toutes leur lieu principal à l'étranger
  (Texas, Londres, Böblingen) : un filtre trop étroit les aurait fait expirer. Mesuré le 02.01 :
  aucune offre perdue chez Ferring (62 offres, 5 suisses) ni Julius Baer (226, 79), mais aucune
  n'y a son seul lieu suisse en second. HP et Edwards non mesurés : défi Cloudflare, aussi
  depuis le poste de Leif ce jour-là (tous les boards `wd1` et `wd5`, `wd3` répond). Coût du
  parcours complet : ~80 requêtes par nuit pour ces 4 boards. À rouvrir si un board
  montre une offre multi-sites qui tranche.
- **2027-01-02 · Clés Adzuna hors des messages.** Adzuna les prend dans l'URL, que httpx
  recopie dans ses erreurs et son journal : `benchmark` donne désormais le code HTTP seul.

- **2027-01-01 · Mise en ligne des 61 nouveaux employeurs (demande de Leif).** VPS passé à l'image
  `6a765b3`, plafond de l'API à 1 Go, délai de la collecte à 6 h. Mesures de la première collecte :
  - 9 640 offres servies au lieu de 5 146, toutes avec un vecteur (hybride, aucun repli BM25).
  - Durée : 3 h 17, `quality` et `embed` compris. L'ancien délai de 3 h l'aurait tuée.
  - Mémoire : API 782 Mo au pic (l'ancien plafond était de 768), puis environ 500 ; collecte 415 Mo
    au pic ; au moins 926 Mo disponibles sur le serveur ; aucun redémarrage.
  - Zoug (21 offres), Baden (84) et TotalEnergies (21) répondent depuis l'IP du VPS. En erreur :
    18 employeurs Workday (429), Hirslanden (aucune annonce dans le sitemap), Specitec
    (`robots.txt`). Zéro offre sans erreur : Cargill, Louis Dreyfus Company, Procter & Gamble, CSEM.
  - Sauvegarde de nuit du VPS : elle inclut maintenant la base, `raw/` et les vecteurs, à 02:30 UTC.
    Essai complet réussi après la collecte ; la base copiée se rouvre (13 854 lignes dans `jobs`).

- **2027-01-01 · Coop : le texte des annonces, sans changer de source (demande de Leif).**
  jobs.coop.ch ne publie que les titres ; Prospective diffuse les mêmes annonces avec leur texte
  et le même code de référence. Prévu d'abord : remplacer la source. Écarté après comparaison :
  sur 45 annonces tirées au hasard, 9 (encore en ligne chez Coop) manquent chez Prospective, soit
  environ 550 offres perdues sur 2 788, et toutes les adresses auraient changé. On garde donc
  jobs.coop.ch et on y ajoute le texte par code de référence (`#texts=<medium>` dans le board).
  - Essai sur 330 annonces réelles tirées au hasard : 298 gardées, dont 239 (80 %) avec leur texte
    (médiane 700 caractères) ; familles, niveaux et langues inchangés.
  - Prospective en panne = Coop en échec cette nuit-là : ses offres gardent leur texte de la veille.
  - Mémoire de l'API (simulation, 9 400 offres, mode hybride) : 702 Mo au pic contre 670 sans les
    textes, plafond 1 Go. Ces chiffres se comparent entre eux, pas aux 768 Mo de la revue.
  - Pas repris : les quelques offres présentes seulement chez Prospective (Fust surtout).

- **2027-01-01 · Revue groupée des PR 37 à 40, avant la mise en ligne.** Le catalogue passerait
  de 5 146 offres en ligne à environ 9 400, avec 135 employeurs collectés au lieu de 74.
  - **Mémoire de l'API : le point bloquant.** Simulation calée sur les mesures du VPS (corpus
    fabriqué de même taille) : 9 400 offres demandaient 1 137 Mo au rechargement, pour un plafond de
    768 Mo ; Docker aurait tué l'API. L'index BM25 tient maintenant dans deux tableaux (format
    CSR) au lieu de deux par mot : 768 Mo au pic, 461 Mo au premier chargement, scores
    identiques. Plafond porté à 1 Go. Écarté : vecteurs en demi-précision (75 Mo de moins, mais
    le classement bougerait un peu).
  - **Délai du service : 3 h → 6 h.** Une collecte tuée saute `quality`, `embed` et l'expiration
    à 14 jours. Suite possible si c'est trop long : collecter plusieurs hôtes en parallèle.
  - **Solique sans canton** : le repli sur le canton de l'employeur, annoncé par le connecteur,
    n'était pas branché dans `jobs_view` (3 offres sur 17 du canton de Zurich).
  - **`worth_fetching` écartait des sites suisses** : Reiden, Daillens, Nussbaumen (Liebherr),
    Subingen (Losinger Marazzi), environ 35 annonces. Ajoutés à la liste à la main. Écarté : tout
    le répertoire des localités, qui prendrait Lindau et Lienz (Allemagne, Autriche) pour suisses.
  - **Freiburg im Breisgau** : 12 annonces d'Implenia rangées à Fribourg. Un code postal à cinq
    chiffres en fin d'URL écarte l'annonce, si elle ne donne pas son lieu autrement.
  - Une annonce sans titre ne fait plus échouer tout l'employeur (`jsonld`, `solique`) ; toutes
    les annonces refusées = erreur et non collecte vide (`umantis`, `solique`).

- **2027-01-01 · 41 employeurs que swissjobs.app avait et pas nous (demande de Leif).** Leur
  sitemap annonce 7 624 offres ; 748 pages tirées au hasard ont donné la liste des employeurs.
  Rien n'est copié de chez eux : chaque employeur est collecté sur son propre site carrière.
  Essai en local : environ 2 300 offres en Suisse, 26 cantons (canton de Berne 166, Stadler 158, Manor 141,
  canton de Zurich 132, Tertianum 126, Schindler 115…). Manor, ISS et Implenia étaient déjà dans
  le CSV, sans source utilisable.
  - **Connecteur Solique** (canton de Zurich, ISS, Manor, Vebego, Kantonsspital Winterthur) :
    JSON-LD s'il y en a, sinon le gabarit HTML. Trois gabarits vus chez un seul client : plus
    d'une page illisible sur cinq = erreur, car une collecte partielle expirerait des offres.
  - **Prospective** : l'identifiant utile est celui de `careercenter/<id>`. L'API refuse (400)
    certains clients (CSS, SWICA, canton de Berne, Uni St-Gall) : leur liste HTML est lue par
    `jsonld`. Les offres Prospective ont maintenant une date (`start_date`), Helvetia comprise.
  - **SuccessFactors** : flux RSS à la place du sitemap (Schindler, tl), filtre de lieu avant de
    télécharger, texte hors microdata (Tertianum).
  - **robots.txt** demandé en texte : Solique répond 406 à notre en-tête JSON, ce qui était lu
    comme « tout est permis ».
  - Écartés : employeurs Workday (bloqués depuis le VPS : Swisscom, Vontobel, Sunrise…), Novartis
    (protection anti-robot, non contournée), Georg Fischer (aucune offre sur son Solique), Fust
    (déjà dans le flux Coop), ZFV et canton de Bâle-Ville (sites non vérifiés), ETH Zurich,
    Deloitte, Audemars Piguet et Läderach (à étudier).
  - Pas vérifié : la collecte depuis l'IP du VPS.

- **2027-01-01 · Hôpitaux cantonaux : 18 ajoutés (demande de Leif).** Avant, seuls les HUG et
  l'HFR étaient collectés. Collecte réelle depuis une session cloud : environ 1 960 offres.
  - Connecteurs existants, une ligne de CSV chacun. **Prospective** : Zurich 219, Berne 248,
    Lucerne 223 (dont Stans, NW), Bâle-Ville 126, Bâle-Campagne 99, Grisons 101, Schaffhouse 57
    (le numéro de medium se lit dans le HTML du site). **SuccessFactors** : Saint-Gall 148.
    **JSON-LD** : Soleure 150, Uri 23, Schwytz 16, Glaris 23.
  - Connecteurs nouveaux : **umantis** (Tessin 170, Thurgovie 160, Appenzell RE 29), un ATS
    répandu en Suisse alémanique, réutilisable pour UniNE et Generali ; **hireserve** (CHUV 70),
    **johdi** (Jura 12), **ksb** (Baden 84).
  - Baden : son propre site et non son Workday, qui oppose un défi anti-robot au VPS.
  - JSON-LD : « #match=<regex> » pour rexx systems (annonces à la racine, sans préfixe commun) ;
    « #jobs= » accepte un autre hôte. Dans ces deux cas, aucun lien trouvé = erreur.
  - Taux d'activité : rangé hors du titre par ces hôpitaux, alors que `families.workload` ne lit
    que le titre. On l'ajoute au titre (« Hebamme 60-100% »), y compris pour les autres
    employeurs JSON-LD et Prospective. Écarté : une colonne de plus dans `Job`, à alimenter par
    tous les connecteurs pour le même résultat.
  - Umantis n'a pas de champ « lieu » fiable : sans lieu reconnu, canton de l'employeur.
  - **Non couverts** : Aarau (robots.txt interdit jobs.ksa.ch), Obwald (aucune offre en ligne,
    Ostendis), Neuchâtel (annonces sur jobup), Valais (site injoignable d'ici). Winterthour :
    ajouté ensuite avec le connecteur Solique (82 offres, 6 min de collecte, serveur lent). **Zoug** : ligne ajoutée, jamais vérifiée (connexion coupée
    d'ici) ; à regarder à la première collecte du VPS.
  - Glaris publie « xx » à la place du texte de ses annonces : titre seul, langue de la page.
  - Pas vérifié : la collecte depuis l'IP du VPS, et sa durée (les plus longs, Tessin et
    Saint-Gall, prennent 3 à 4 minutes chacun).

- **2027-01-01 · Connecteur Avature, pour TotalEnergies (demande de Leif).** 21 offres, toutes à
  Genève (négoce, IT, stages), le même nombre que le site ; la source est la recherche
  « Suisse » donnée par Leif, suivie à chaque collecte. Avature n'a ni API publique ni
  JSON-LD : on lit son gabarit HTML (encadrés « article--details »). Compromis : un gabarit
  peut changer ; liste incomplète (comparée au total affiché) ou plus d'une annonce
  illisible sur cinq = erreur, pas une collecte partielle qui expirerait des offres en ligne. Écartés : le flux RSS
  de la recherche (non examiné, la page suffit) et la présentation du groupe en pied de page,
  en français même sous une annonce en anglais.
  - Interface `fr_FR` (le lien de Leif) : titres de section en français, annonces en anglais.
  - HSBC et Takeda sont aussi sur Avature : leur `board` reste à trouver et à vérifier.
  - **robots.txt** : urllib ignore les jokers, et refusait à tort `Allow: /*/careers`. Quand il
    refuse, Protego (lecteur de Scrapy, RFC 9309) tranche ; quand il accepte, rien ne change.
    Peut débloquer un employeur refusé à tort (Specitec ?), à voir à la prochaine collecte.
    Limite connue, inchangée : un `Disallow` à joker qu'urllib ne voit pas n'est pas respecté.
  - Pas vérifié : la collecte depuis l'IP du VPS.

- **2027-01-01 · Rocken : agence référencée mais pas collectée.** Demande de Leif, à partir d'une
  annonce de rocken.jobs. Le pare-feu Cloudflare du site répond 403 (« Sorry, you have been
  blocked ») à notre user-agent sur l'annonce et sur les adresses usuelles de sitemap ; seul
  robots.txt répond. Ce n'est pas un défi « Just a moment » mais un refus : même règle que
  pour UBS ou Robert Walters, on ne se déguise pas.
  - Son robots.txt autorise l'indexation (`search=yes`) mais pose `use=reference` et
    `ai-train=no`. L'usage que DoxAI fait du texte complet (embeddings, analyse par IA)
    serait donc à faire confirmer, même si le blocage tombait.
  - Écarté : passer par jobs.ch ou jobscout24, où Rocken a une page entreprise (jobboards).
  - Voie durable : un flux ou une autorisation donnés par Rocken. Ensuite, vider `blocked`
    et remplir `ats`/`board`.
  - Pas vérifié : la réponse du site depuis l'IP du VPS, le balisage et le
    nombre d'offres.

- **2026-12-22 · Recherche : le titre avant le score BM25.** BM25 additionne les mots : pour
  « data engineer », une annonce qui répète « engineer » passait devant l'offre titrée « Data
  engineer ». GET /jobs trie donc d'abord selon l'endroit où tombent les mots (à la suite dans
  le titre, titre ou entreprise, ailleurs, une partie seulement), puis par BM25. Aucune offre
  retirée : totaux et facettes identiques. `/recommend` et les offres semblables inchangés.
- **2026-12-11 · Randstad et Michael Page, par le connecteur JSON-LD.** La note du 05.11 (« sites
  maison sans JSON-LD ») était fausse pour ces deux-là : leurs annonces sont balisées, c'est
  leur liste qui sort du schéma du connecteur. Plutôt que deux connecteurs de plus, le
  fragment du `board` accepte trois réglages (`jobs` à plusieurs chemins, `drop`, `sitemaps`).
  - **Michael Page** : 502 offres (GE 198, ZH 96, VD 72 ; fr 185, en 184, de 133) sur 511
    listées. Les 9 autres ont le même titre et le même lieu qu'une offre gardée : c'est
    l'empreinte du dédoublonnage. Compromis : pour une agence, deux clients peuvent chercher
    le même poste dans la même ville, l'un des deux est alors perdu.
  - **Randstad** : 127 offres (GE 49, ZH 24, BE 15, VD 11), lues dans les sitemaps
    `sitemap-jobdetails*` ; les autres sitemaps listent des pages de recherche.
  - `?lang=` est retiré des URL de Michael Page : il dépend de la langue de la liste, or l'URL
    est la clé de l'offre. Il reste ailleurs (softgarden s'en sert).
  - `MAX_PAGES` passe de 20 à 60 (Michael Page a 26 pages) ; une liste coupée est signalée
    dans les logs. Un index de sitemaps sans annonce est une erreur, pas une collecte vide.
  - **Canton de repli : plus pour les agences.** 23 offres « Schweiz » de Michael Page
    auraient été classées à Zurich, le siège de l'agence. Elles restent sans canton.
  - Coût : environ 10 min (Michael Page) et 2 min 30 (Randstad) de plus par collecte, à une
    requête par seconde.
  - Écartées : Manpower (2 825 annonces balisées, mais textes courts et certaines de 2024 : il
    faudrait un filtre de date), Albedis (88, rien de structuré), Hays (surtout
    l'Allemagne), Robert Walters (texte absent de la page), Adecco (pas d'annonce suisse
    dans l'index public).
  - Pas vérifié : la collecte depuis l'IP du VPS.

- **2026-12-11 · Connecteur Academic Work, deuxième agence collectée.** Demande de Leif, parti
  d'une annonce absente de DoxAI (« AI Solutions Analyst », banque privée à Carouge). La note
  « robots.txt interdit `/api/` » était juste mais pas bloquante : le même robots.txt annonce
  un sitemap, et les pages d'annonces sont autorisées. 42 offres (GE 26, ZH 11, VD 4, VS 1 ;
  fr, de, en), le même nombre que le site ; toutes avec canton, date et description.
  - Pas de JSON-LD : l'annonce est lue dans les données que Next.js transmet à React
    (`self.__next_f.push`). Choisi plutôt que les classes CSS, car l'objet donne la date, la
    ville, la langue et les sections. Compromis : un format interne peut changer ; plus aucune
    annonce lisible = erreur explicite, pas une collecte vide qui expirerait tout.
  - Les sections sont en Markdown : `markdown-it-py` les convertit en HTML, puis les
    nettoyeurs habituels s'appliquent. Dépendance désormais déclarée, elle était déjà
    installée par `fastapi[standard]`.
  - Le contact du recruteur (nom, e-mail) est dans la page : il n'est pas archivé.
  - Le client est souvent anonyme : `company` vaut « Academic Work », marqué « agence ».
  - Observé une fois : la plus récente annonce absente d'une collecte, présente dans les
    autres (252 pages relues ensuite, toutes lisibles). Cache périmé du site, sans doute ;
    une telle offre expire puis revient à la collecte suivante.
  - Pas vérifié : la collecte depuis l'IP du VPS (voir Workday et Cloudflare).

- **2026-12-03 · Ce qu'Adzuna apporte vraiment ; facettes pays de Workday.** Rapprochées
  par titre des 297 offres que la production a vues chez ces 15 employeurs, les 219 offres
  Adzuna donnent 99 déjà vues et ~95 nouvelles de moins de 60 jours (Julius Baer 35,
  Lonza 18, Richemont 12 ; minimum, car une seule page de 50 lue par employeur). Le « trou »
  Julius Baer n'en était pas un : en local, le connecteur en trouve 63 (66 le 15.11) ; le
  « 2 » de la production date de l'époque romande (Genève seule), et depuis le passage à
  toute la Suisse le VPS n'a jamais pu collecter Workday (Cloudflare). L'inventaire des
  boards a trouvé un vrai défaut d'efficacité : la facette pays porte trois noms
  (`locationCountry`, `Location_Country`, `Country`) et seul le premier était reconnu ;
  HP faisait parcourir 904 offres pour 3 suisses, Julius Baer 195 pour 63, Edwards 375
  pour 3. Reconnaissance des trois noms essayée puis retirée le 02.01.2027 (voir
  cette entrée). Au passage : Lonza a 212 offres en Suisse et Richemont 208, nos deux
  plus gros manques, tous deux bloqués depuis le VPS.

- **2026-12-02 · Adzuna testé pour les 15 employeurs Workday bloqués : étalon, pas source.**
  15 appels sur les 25 gratuits (réponses dans le scratchpad, non versionnées). Exception
  robots.txt validée : `api.adzuna.com` a « Disallow: / », mais c'est une API avec clé et
  conditions acceptées ; `check_robots=False` seulement pour Adzuna (aussi dans
  `benchmark.py`, qui était bloqué de la même façon). Couverture, offres de l'employeur
  parmi les 50 premiers résultats (nous, dernière collecte réussie) : Richemont 49 sur 268
  résultats (141), Lombard Odier 49 (51), Julius Baer 47 (2 : chiffre de l'époque romande, voir
  l'entrée du 03.12), Lonza 23 sur 311 (jamais collecté), Medtronic 13 (6), WEF 9 (15),
  PwC 6 (11), HPE 5 (4), HP 4 (0), Ferring 4 (1), Alcon 3 (6), Gunvor 3 (3), Edwards 2 (2),
  Fonds mondial 2 (15), Temenos 0 (0). Qualité : description tronquée à 500 caractères
  (toutes), lien via adzuna.ch (toutes), lieu « Schweiz » seul pour 35 % (canton reconnu
  pour 229 sur 352), un tiers des offres de plus de 60 jours. Conditions : l'offre gratuite
  sert à évaluer ; un produit qui génère des revenus ou des candidatures demande une
  licence après 14 jours, et chaque annonce affichée doit porter le label « Adzuna ».
  Conclusion : pas de connecteur Adzuna pour DoxAI sans licence négociée.

- **2026-12-02 · Workday bloqué par Cloudflare depuis le VPS ; expiration à 14 jours.** Les
  « 429 » de Workday ne sont pas une limite de débit : réponse `cf-mitigated: challenge`
  (défi anti-robot) dès la première requête depuis l'IP du VPS (datacenter), alors que la
  même requête, même user-agent, répond 200 depuis un poste à domicile. Depuis le 16.11,
  15 employeurs Workday échouent chaque nuit et Richemont n'a jamais réussi en production.
  Une pause partagée n'y changerait rien ; contourner le défi (proxy résidentiel, navigateur
  automatisé, user-agent déguisé) est exclu. Conséquences codées : le client reconnaît le
  défi et abandonne l'employeur sans réessayer (`BlockedByBotProtection`, volontairement
  pas une erreur HTTP, pour ne pas vider une collecte via `get_html_or_skip`) ; une offre
  non revue depuis 14 jours est expirée en fin de collecte complète, même si son employeur
  est en échec (choix de Leif : 14 plutôt que 7 jours, pour tolérer quelques nuits de
  panne). Effet attendu en production : 230 offres Workday figées depuis le 16.11 expirées.
  Garde-fous ajoutés à la revue : pas d'expiration à 14 jours si aucune entreprise n'a été
  collectée (réseau coupé : le catalogue entier y passerait) ; un 429 persistant sur une
  annonce fait échouer l'employeur au lieu d'être pris pour une annonce disparue ; le défi
  est aussi reconnu à sa page (« Just a moment… », `cf-chl`) quand l'en-tête manque.

- **2026-11-17 · Grands employeurs alémaniques, et filtre suisse de Phenom réparé.** Inventaire
  d'une quarantaine d'employeurs (une page carrière chacun, via le client poli). Ajoutés, car
  leur connecteur fonctionne tel quel : Roche (136 offres le 01.12), ABB (39), Swiss Re (16),
  Kuehne+Nagel (5), Clariant (2). Bug trouvé en route : le connecteur Phenom envoyait `s=1`
  (tri), qui fait ignorer `qcountry` par le serveur ; on parcourait le monde jusqu'à 500 offres
  (Roche : 39 suisses trouvées sur 112, 136 le 01.12). Retiré : la recherche suisse est complète, et P&G
  passe de jusqu'à 50 pages à 1. `RemoteProtocolError` (serveur qui coupe la connexion, vu chez
  Roche) est désormais réessayée. Laissés de côté :
  - Workday (Novartis, Swisscom, Lindt, Vontobel, Georg Fischer), en attente du diagnostic
    des 429 ;
  - Ville de Zurich (574 offres) et Sonova : leurs URL ne nomment pas le lieu et le
    pré-filtre SuccessFactors les écarterait ; il faut un réglage « board entièrement suisse »
    à la place du cas Hirslanden codé en dur ;
  - SuccessFactors « classique » (SBB, Holcim, Schindler, USZ), refline (ZKB, ETH), umantis
    (Stadler, plus Université de Neuchâtel et Generali déjà listées) : sans connecteur ;
  - UBS (403 pour notre robot), Migros, Siemens, AXA, Helsana, Confédération : ATS à
    identifier.

- **2026-12-01 · Hybride BM25 + Qwen3 en production (choix de Leif, après les notes).** Déployé
  d'un coup sur le VPS : image `2c68ee7`, clé Infomaniak dédiée posée par Leif, plafond mémoire de
  l'API passé à 768 Mo, encodage après chaque collecte. La prod de DoxAI appelle déjà
  `/recommend` (`JOB_REC_URL` défini dans `cv-app`, pas seulement dans le staging) : l'hybride sert
  donc les vrais utilisateurs. Vérifié dans le code de DoxAI : `cv_text` vient de
  `profile.knowledge` (expériences, sections libres, compétences, réalisations, formation), sans
  nom ni coordonnées. Retour arrière : retirer `INFOMANIAK_API_TOKEN` (BM25), ou remettre le
  tag précédent noté en commentaire dans `/opt/job-rec-ai/.env`.

- **2026-12-01 · `match` et `first_seen_after` sur `/recommend`, pour l'alerte quotidienne de
  DoxAI (choix de Leif : seuil sur l'hybride, pas de modèle de langue).** Le digest du lundi
  envoyait à chacun ses 3 « meilleures » offres même mauvaises (enseignante → bureau Helvetia) :
  aucun score servi n'était comparable à un seuil (RRF = rangs). `match` = cosinus Qwen3 moins le
  cosinus médian du profil sur toutes les offres actives (`Vectors.matches`, aucun appel de
  plus), `null` en BM25. Calibré sur les 92 offres notées : ≥ 0,30 garde 5 offres (4 notées 2,
  1 notée 0) et 0,06 % du corpus ; les rerankers sont écartés (une offre notée 0 à 0,82).
  Chiffres et personas : docs/integration-doxai.md.
- **2026-11-25 · `/recommend` hybride BM25 + Qwen3-Embedding-8B (choix de Leif, avant les
  notes : ce n'est pas une conclusion de l'évaluation).** Actif seulement avec
  `INFOMANIAK_API_TOKEN`, ≥ 90 % des offres encodées et une réponse en moins de 4 s ; sinon
  BM25, jamais d'erreur à cause du tiers. Encodage des offres par `job-rec-ai embed` après la
  collecte (l'API n'encode que le CV). Reranker Qwen3 câblé mais éteint (`JOB_REC_RERANK=1`) :
  « hybride avec Qwen » ne le tranchait pas. Vecteurs d'utilisateurs jamais sur disque ; plafond
  de 2 CHF par mois et par processus. Repli limité aux pannes du tiers (pas `except Exception`,
  qui avait masqué une vraie erreur) et compté dans `/status`. Un test vérifie que le classement
  servi est celui de la méthode évaluée `bm25+qwen3-8b`.
- **2026-11-23 · M4 par l'API Infomaniak, pas de torch.** Client `embeddings.py` (lots,
  nouvelles tentatives, cache SQLite par (modèle, sha256 du texte), journal des tokens et CHF,
  plafond de 3 CHF), `search.py` (RRF, cosinus exhaustif), `rerank.py`. Faits, prix et
  longueurs : [docs/infomaniak-modeles.md](docs/infomaniak-modeles.md). Architecture en
  entonnoir : BM25 et vecteurs en parallèle → RRF → reranker sur 60 candidats → top 10 ;
  jamais BM25 en filtre. **Pas de base vectorielle ni de HNSW** : cosinus sur 5 235 × 4 096
  en ~7 ms, exact, pour un corpus 200 fois trop petit pour qu'un index approché serve (case
  ROADMAP non cochée). Confidentialité : `cv.for_api` retire, en plus du nettoyage existant,
  la ligne qui nomme la personne (le nettoyage gardait « Prénom Nom ») ; vecteurs et scores
  de CV dans `data/private/` ; aucun texte en cache, en log ni en message d'erreur. Le code
  lit `INFOMANIAK_API_TOKEN` et `INFOMANIAK_PRODUCT_ID` (mêmes noms que DoxAI).
- **2026-11-23 · À décider par Leif après les notes : MiniLM et BM25.** MiniLM est suspect
  (FR/EN sous une paire sans rapport, 128 tokens au plus) mais `bm25+minilm · profil` est en
  tête du tableau provisoire : rien à conclure avec 80 % du top 10 jugé. Le recall@50 de BM25
  (0,89) est gonflé par le pooling (les 38 notes viennent de lui et de TF-IDF).

- **2026-11-20 · Langue d'une annonce : le texte d'abord, la langue déclarée par l'ATS à
  défaut.** DoxAI lit `language` pour l'attribut `lang` de la page et pour décider de
  traduire : la Coop « Verkäufer:in Food » sortait `en`. Cause : `detect_language` comptait
  « in » (anglais, mais aussi allemand et italien) comme mot-outil anglais, sur un titre de
  3 mots (33 % > seuil de 5 %). L'étiquette ATS n'y était pour rien : SuccessFactors n'en
  passait pas. Mesuré sur la copie locale (5 216 offres actives, collecte du 17.11) :
  **2 607 offres `en`, dont 1 506 des 2 651 offres Coop**. Règle retenue
  (`text.resolve_language`) : (1) le texte s'il est clair (≥ 2 mots-outils, ≥ 5 % des mots,
  2× la langue suivante) ; (2) sinon la langue déclarée ; (3) sinon le texte s'il penche à
  1,2× ; (4) sinon `other`. Le texte d'abord, car les déclarations se trompent quand le texte
  est clair : SuccessFactors 91 désaccords sur 1 084 (EY et Nestlé « en » sur de l'allemand
  ou du français, EPFL « fr-FR » sur de l'anglais), Oracle 8/93 (Edmond de Rothschild),
  l'ONU 2/53 (« EN » = langue du portail) ; Prospective 0/170 et Greenhouse 0/7. La
  déclaration ne sert donc qu'en repli, là où le texte ne dit rien : 2 545 offres
  SuccessFactors sur 3 629 (Coop n'écrit que le titre). Mots-outils propres à une seule
  langue (un test le vérifie), de/it reconnus ; `detect_language` garde son contrat M2
  (fr/en/other) et `STOPWORDS` (BM25) ne change pas. Déclarations désormais lues : attribut
  `lang` de la description SuccessFactors, `language` de Prospective, `ContentLocale`
  d'Oracle (Greenhouse déjà) ; pas l'ONU ni Taleo/Phenom/Oracle par l'URL (langue de
  l'interface). Gardées brutes dans `jobs.declared_language` (colonne additive) pour que
  `rederive` et la nouvelle commande `backfill-language [--dry-run]` recalculent sans réseau.
  Résultat local : 2 607 → **1 094 offres `en`** ; Coop : 1 506 → 2 `en`, 2 195 `de`.
  Alternatives écartées : garder l'ATS pour les « sources fiables » (aucune ne l'est assez :
  SuccessFactors mélange un site juste, Coop, et des sites faux, EY) ; une bibliothèque de
  détection (lingua, fastText) : plus précise sur les textes courts, mais une dépendance
  lourde et non explicable, et un titre seul reste indécidable de toute façon.

- **2026-11-16 · Géographie suisse adossée au répertoire officiel des localités.** La
  relecture de la branche nationale a trouvé des homonymes étrangers classés suisses
  (Emmen NL, Cham DE, Baden AT ; en base 3 offres : Freiburg i. Br. et Palma de Mallorca) et
  une table NPA partielle. NPA et noms de localités viennent désormais du répertoire
  swisstopo (open data), compacté dans `ch_localities.csv` par `localities.py` ; la liste
  manuelle reste en premier pour les exonymes (Geneva, Genf). Un nom du répertoire doit
  occuper seul un morceau du lieu (« Rue », « Sur », « Ins » sont des localités) ; noms et
  NPA ambigus écartés (« Stein », 1290). Veto étendu aux pays, régions, États américains et
  villes frontalières. Moutier → JU (depuis le 01.01.2026). Règle « code postal à cinq
  chiffres = étranger » rejetée : l'État de Genève colle le n° de rue au NPA (14 offres
  perdues). Effet : offres sans canton 135 → 70 ; 3 sortent du périmètre ; 4 changent de
  canton. Mettre à jour la table : retélécharger le répertoire, relancer le module.

- **2026-11-16 · Collecte nationale mesurée et pré-filtre corrigé.** Base locale passée de
  1 692 à **5 046 offres actives (+198,2 %)** : 26 cantons, 64 sources avec des annonces,
  3 507 nouvelles URL, 182 réactivées, 335 anciennes offres devenues inactives. Parmi les
  lieux actuels, 3 226 offres hors ancien filtre sont maintenant rattachées à un canton.
  Premier crawl : 3 h 14, dont 87 min chez EY avant une déconnexion ; ses anciennes offres
  ont été conservées. Cause de lenteur : des codes postaux étrangers à quatre chiffres
  passaient le pré-filtre NPA. Ce raccourci est désormais réservé au board suisse Hirslanden.
  Reprise EY : 123 offres en 2 min 17, aucune erreur résiduelle ni offre active non rafraîchie.
  Alerte OIM (8 → 2) à examiner ; Coop représente 52,5 % du corpus. Les NPA et communes
  restent partiels : 103 offres sans canton dans la vue API. [Bilan](docs/crawl-suisse-2026-11-15.md).
  Aucun déploiement VPS effectué ; durée d'un cycle complet corrigé et mémoire VPS non mesurées.

- **2026-11-15 · Toute la Suisse, à la demande de Leif.** Remplace le périmètre
  linguistique du 05.11 : 26 cantons, Haut-Valais, Singine, Seeland et Tessin inclus.
  `geo` reconnaît les cantons et principales communes ; pays suisse explicite accepté même
  sans canton connu, sans généraliser les plages NPA approximatives. Pré-filtre
  SuccessFactors élargi, JSON-LD garde le contexte pays/région, Lonza réactivée. Aucun
  changement du contrat API, du schéma ou des dépendances. Les employeurs restent ceux du
  catalogue ; les offres multi-sites n'ont toujours qu'un canton. Documentation actualisée
  pour le VPS déjà en ligne : nouvelle image + collecte complète, anciens chiffres de durée
  et mémoire clairement historiques. Déploiement et volume national non vérifiés ici.
  Clone synchronisé avec `origin/main` (8 commits, jusqu'à `c280f60`) avant modification ;
  branches distantes non fusionnées `m1-m2-livrables`, `m3-notes`, `m4-embeddings` conservées.
  `/karpthy_guidelines` introuvable dans les consignes locales installées.

- **2026-11-07 · Domaine web de chaque employeur, pour les logos de DoxAI.** DoxAI affiche
  le logo via `img.logo.dev/<domaine>` : chaque offre des quatre routes gagne
  `company_domain` (domaine nu, `null` si inconnu), purement additif. Trois sources par
  priorité : `data/company_domains.csv` (corrections, vide = pas de logo), colonne `domain`
  de `companies.csv` (remplie à la main pour les **65 sources collectées**, d'après leur site
  carrière ; vide pour les autres), puis l'API Brand Search de logo.dev
  (`LOGO_DEV_SECRET_KEY`). Pourquoi la config d'abord : chaque offre porte le nom canonique
  de `companies.csv` (même Prospective et l'ONU), donc un domaine écrit une fois est sûr ;
  la recherche ne sert qu'aux entreprises sans domaine (aucune aujourd'hui). Match « sûr »
  = nom normalisé identique (accents, casse, « SA/AG/Sàrl/GmbH/Ltd… », « & / and / et »
  ignorés ; « Group » gardé : Swatch Group ≠ Swatch) ; plusieurs domaines pour ce nom → le
  seul en .ch, sinon `null` (pas de logo plutôt qu'un faux). Cache en base
  (`company_domains`, une ligne par nom normalisé, `null` revérifié après 30 jours, erreur
  de l'API non mise en cache) ; résolution en fin de collecte et par `resolve-domains`,
  jamais dans une requête : l'API lit la table au rechargement. Domaines choisis à vérifier
  si un logo semble faux : `home.cern` (CERN), `pg.com` (P&G, site carrière
  pgcareers.com), `pmi.com` (PMI, site carrière pmicareers.com), `helvetia.com` (Helvetia
  Baloise, site carrière jobs.helvetia.com).
- **2026-11-07 · Pages publiques d'offres pour DoxAI : routes `/jobs` et annonces en
  Markdown.** DoxAI ajoute une liste cherchable (`/fr/emplois`) et une page par offre ;
  contrat fixé côté DoxAI, construit en parallèle (`docs/integration-doxai.md`). `GET /jobs`
  (BM25 sur titre + entreprise + description, cantons, taux par recouvrement de plages,
  ancienneté, pagination, facettes par canton calculées sans le filtre canton), `GET /jobs/{id}`,
  `GET /jobs/{id}/similar` ; `/recommend` gagne `id`, son classement est figé par un test
  (relevé sur les 13 fixtures avant le changement). `id` = 16 hex du SHA-256 de l'URL : la
  clé de la base, raccourcie et stable. Tout reste en mémoire (`catalog.py`, fonctions
  pures) : l'API doit répondre pendant la collecte, qui verrouille DuckDB ; un second index
  BM25 (avec l'entreprise) plutôt que de toucher celui de `/recommend`. Le Markdown
  (`markdown.py`, `html.parser` comme `clean_html`) garde titres, listes, gras et liens
  http(s), échappe le reste ; deux conventions d'ATS rattrapées : paragraphe court tout en
  gras = titre, lignes à puces « • » = liste (sections de l'ONU : `<div>` titrés par leur
  classe, convertis dans le connecteur). Vérifié sur les 13 fixtures : mêmes mots que la
  description brute, à part les boutons du CERN. Colonne `jobs.description_markdown`
  (additive) remplie par chaque connecteur ; pour les offres déjà en base,
  `backfill-markdown` re-parse la dernière archive `raw/` de chaque entreprise (sans réseau,
  ~1 min pour 1 700 offres), sinon la collecte suivante s'en charge. `language` de l'API
  précise « other » en `de` / `it` (mots-outils propres à l'API : ceux du moteur ne changent
  pas, le classement non plus).

- **2026-11-06 · Mise en ligne pour DoxAI (M8 avancé, embeddings en pause).** Décisions de
  Leif : API sur le réseau Docker du VPS seulement (pas d'URL publique), image GHCR comme
  DoxAI, intégration par une page de l'app web (Next.js), code préparé ici puis session sur
  le VPS. `api.py` (FastAPI) : `/health`, `/status`, `/recommend {cv_text, k, cantons}` ;
  index BM25 en mémoire, rechargé quand la base change ; base verrouillée pendant la
  collecte → l'index de la veille reste servi ; `storage.connect` réessaie si l'API tient
  le fichier. Projet Compose à part (`/opt/job-rec-ai`, `deploy/docker-compose.yml`) pour ne
  pas toucher `/opt/n8n-stack` ; collecte = même image, `docker compose run crawl`, timer
  systemd ; plafonds mémoire (VPS 4 Go partagé). Contrat côté DoxAI :
  `docs/integration-doxai.md` (route serveur, page, réutilisation de
  `POST /api/v2/opportunities`). Les embeddings (torch, ~1 Go) restent hors de l'image.
- **2026-11-07 · Déployé sur le VPS, branché sur le staging seulement.** Consigne de Leif :
  « Les changements UX/UI -> Déployer sur le staging pas sur prod ». L'API tourne
  (`/opt/job-rec-ai`, conteneur `job-rec-ai`, 1 706 offres, 157 Mo) ; première collecte
  74 min, 125 Mo au pic ; timer actif (03:17 UTC). Variables dans `staging.env` ; la prod
  (`cv-app.env`) n'est pas touchée. `/status` relit désormais la base comme `/recommend` (il
  montrait 0 offre après la collecte jusqu'au premier `/recommend`).
- **2026-11-06 · Revue de PR #14, 9 corrections.** La requête retire les lignes de
  coordonnées (adresse et NPA 1203, e-mail, téléphone, profils) et les nombres purs
  (dates, « 200+ ») : avec les répétitions gardées, ils matchaient des adresses et des
  dates d'offres ; nDCG@10 bm25 · CV 0,775 → 0,779. Le « hasard » n'est plus une méthode
  (son top 10 n'était jamais jugé : 0 par construction) ; le plancher se lit sur les 10
  offres tirées au hasard du pool, retrouvées et enregistrées dans `leif.json`
  (« random ») : 1 notée ≥ 1 → P@10 attendue ≈ 0,10. `load_sets` ignore un JSON qui
  n'est pas un jeu ; `--import` refuse une note hors de 0/1/2 ; le re-pooling garde les
  offres du pool même expirées, met `pooled_at` à jour et ne retire plus 10 offres au
  hasard à chaque appel ; la page d'annotation range les notes du navigateur sous une clé
  propre à sa version ; corpus découpé et index BM25 construits une fois par jeu ;
  scikit-learn retiré (utilisé seulement par un script hors dépôt) ; puces retirées en
  début de ligne seulement.
- **2026-11-05 · BM25 avec répétitions du CV = système par défaut** (décision de Leif sur
  les chiffres ci-dessous). `recommend` et `eval` : « bm25 » est ce système,
  « bm25-dédoublonné » l'ancienne variante. Leif juge le système assez bon pour le
  brancher plus tard sur l'app DoxAI ; à terme, tests A/B/C en ligne entre systèmes une
  fois les embeddings là (M4).
- **2026-11-05 · M3 : premiers chiffres (38 offres notées par Leif : 7 « 2 », 12 « 1 »,
  19 « 0 »).** nDCG@10 : BM25 répété · CV 0,775 ; BM25 répété · profil 0,740 ; TF-IDF · CV
  0,699 ; BM25 dédoublonné · CV 0,662 (mais meilleure P@10, 0,90) ; BM25 · profil 0,617 ;
  TF-IDF · profil 0,249 ; hasard 0. Garder les répétitions du CV gagne sur les deux
  requêtes : elles encodent ce que le CV met en avant (« ia » ×9), ce que Leif confirme
  (« l'IA est pertinente ») ; dédoublonner remonte des offres IT génériques notées 1. Les
  10 offres du hasard seul : neuf 0, un 1. Prudence : une seule personne, 38 notes ;
  0,775 contre 0,740 tient à un échange de rang. « Analyste programmeur » (IMAD), noté 2,
  n'est dans le top 10 que de TF-IDF · profil.
- **2026-11-05 · M3 : jeu d'évaluation (pooling).** Métriques dans `koans` (P@10 avec
  pertinent = note ≥ 1, MRR du premier « 2 », nDCG@10 avec gain = note) : checkpoint M3
  6/6. Un jeu = une personne (`data/private/eval/leif.json` ; personas publics plus tard
  dans `data/eval/`), ses requêtes (CV, `data/private/profil.md` tiré du profil DoxAI par
  le MCP, sans coordonnées ni activités hors cible : serveur, parascolaire, théâtre) et
  ses notes 0/1/2 (adéquation au profil, pas le lieu ni le taux). Pooling façon TREC :
  union des top 10 des 6 classements (TF-IDF, BM25, BM25 répété × CV, profil) + 10 au
  hasard, mélangés et sans score → 38 offres. Recouvrement faible (BM25 · CV et
  TF-IDF · CV : 2 offres communes sur 10). Page `annoter-leif.html` (localStorage,
  « Copier les notes ») ; `eval --import` fusionne ; `eval` affiche P@10, MRR,
  nDCG@10 et la part jugée du top 10. Le corpus d'évaluation garde les offres jugées même
  expirées. Le profil DoxAI donne aussi des contraintes (Genève ou à distance, 80 %
  maximum, hybride) : candidates pour des filtres durs à la requête.
- **2026-11-05 · M3 : BM25.** `bm25.BM25` écrit à la main (index inversé, idf de Lucene
  toujours positif, k1 = 1,2, b = 0,75) ; `recommend.rank` prend le CV comme requête, sans
  mots-outils et dédoublonné (BM25 ne sature rien côté requête : « ia » ×9 compterait 9
  fois) ; commande `job-rec-ai recommend`. L'offre Specitec visée est **1ʳᵉ**, avec un
  score réparti sur 34 mots (le plus gros : 8 %), contre 62 % pour « ia » seul en TF-IDF.
  Le dédoublonnage fait passer « Business Analyst IA » (Specitec) de 3ᵉ à 22ᵉ, et la grille
  k1 × b la déplace de 6ᵉ à 69ᵉ : impossible de dire quel réglage est meilleur avec une
  seule offre jugée pertinente → le jeu d'évaluation d'abord, le réglage ensuite.
- **2026-11-05 · M3 : TF-IDF.** `koans.tfidf` (tf = n/longueur, idf = ln(N/df)) et
  `text.tokenize`. Cosinus TF-IDF : l'offre Specitec visée passe de 75ᵉ à **2ᵉ** (1ʳᵉ :
  Business Analyst IA chez Specitec) ; score médian 0,016 contre 0,27 en tête (le brut
  tassait tout entre 0,62 et 0,64). Limites vues : « et » n'est que dans 39 % des offres
  (anglais, Coop sans description) → idf 0,94, encore 10-40 % du score ; « ia » n'est que
  dans 16 offres (l'anglais écrit « AI ») → idf 4,7, jusqu'à 62 % du score ; mots du seul
  CV (doxai, leif, téléphone) : idf maximal mais contribution nulle. scikit-learn (dev) :
  idf = ln((1+N)/(1+df)) + 1 et tf brut normalisé L2 → valeurs différentes, même
  classement ; tf sous-linéaire (1 + ln tf) met Specitec 1ʳᵉ.
- **2026-11-05 · M3 : texte du CV et premier cosinus.** CV dans `data/private/cv.pdf`
  (non versionné), lu par `cv.read_cv` avec pypdf (pur Python ; une colonne suffit),
  césures recollées, icônes et puces retirées. Expérience : cosinus sur des comptes de
  mots bruts → 96 % du produit scalaire du top 50 vient de mots-outils (« et », « de »,
  « des ») ; le top 10 est fait d'annonces longues en français (Responsable de formation,
  Technicien sanitaire…) ; l'offre Specitec pour laquelle le CV a été écrit arrive 75ᵉ.
  Motive TF-IDF. Le périmètre reste un filtre de collecte (décision de Leif : le premier
  modèle est trop simple pour pénaliser Viège lui-même) ; un filtre dur à la requête
  serait l'alternative sans perte de données.
- **2026-11-05 · Périmètre linguistique, pas cantonal.** Leif a repéré Zermatt parmi les
  offres Helvetia : le Haut-Valais, la Singine (Guin, Tavel), Morat et le Seeland ne sont pas
  la Suisse romande. Révise la décision du 04.11 (« le canton est l'unité »). `geo` les
  écarte même quand le lieu nomme aussi le canton (« Visp, Wallis ») ; les plages de NPA
  sont affinées (Granges SO 2540 était classée BE). `rederive` désactive désormais les
  offres qui perdent leur canton : 192 offres sorties (Lonza Viège 141, Coop 30, Helvetia 5,
  État de Fribourg 5, Groupe E 5, HFR 4, Mobilière 1, Vaudoise 1). Lonza, sans site romand,
  est exclue de la collecte (`blocked`). Limite connue : un même segment de lieu qui cite
  une commune romande et une germanophone (« Sion, Visp ») est écarté.
- **2026-11-05 · Un explorateur d'offres en page statique.** `job-rec-ai explore` écrit
  `data/offres.html` (non versionné, régénéré après une collecte) : les offres actives en JSON
  dans la page, filtres (texte, canton, famille, séniorité, langue, employeur/agence, moins de
  7 jours), regroupement (famille, employeur, canton), tri. Pourquoi pas Streamlit tout de
  suite : aucun serveur, ouverture instantanée, ~2 000 offres se filtrent sans peine dans le
  navigateur ; l'app interactive avec le modèle reste pour M7 (swipes). Testée sur ordinateur
  et téléphone, en thème clair et sombre.
- **2026-11-05 · Connecteur Prospective (Helvetia Baloise).** Le site carrière est une
  application JavaScript ; son code donne l'API publique
  (`ohws.prospective.ch/public/v1/medium/<canal>/jobs`, permise par robots.txt). Champs
  structurés : ville, NPA, pays, introduction, tâches, exigences, domaine, taux. Lieu
  « Ville, CH-NPA » : le NPA situe les communes inconnues de geo. Pas de date de publication
  dans l'API (`posted_at` vide). 36 offres en Suisse romande sur 156 en Suisse (41 avant
  le périmètre linguistique : Zermatt, Viège, Guin et Granges en sont sortis).
- **2026-11-05 · Revue de PR #9 et #10.** L'URL d'une offre est sa clé : le connecteur JSON-LD
  retire les paramètres de suivi (`jobDbPVId` de softgarden, `utm_*`) ; les 45 URL Vaudoise
  déjà en base ont été réécrites (pas de faux doublon, `first_seen` gardé). Colonne `blocked`
  dans `companies.csv` : la raison d'une exclusion (robots.txt, 403, jobboard), l'`ats` reste
  un fait ; `boards` liste les exclues à part (16). Un board SuccessFactors avec un chemin ne
  lit que ses annonces du sitemap (`careers.mediclinic.com/Hirslanden` : plus de pages
  sud-africaines téléchargées pour rien). Workable lit le canton dans `region`. Un code de
  canton nu (« FR ») est lu entre parenthèses ; « Schweiz », « CHE »… valent la Suisse pour le
  NPA ; une pagination annoncée mais non suivie est signalée dans le journal.
- **2026-11-05 · Deux connecteurs de plus, et le JSON-LD élargi.** Workable (API publique du
  widget : Debiopharm, 8 offres) et Cornerstone (le jeton anonyme de la page carrière publique,
  comme le navigateur : MSC 11, Groupe Mutuel 19). Cornerstone : un petit board est lu en
  entier et filtré ici (Groupe Mutuel ne donne pas le pays), un grand est filtré sur la Suisse
  par le serveur. JSON-LD : « <liste>#jobs=<chemin> » quand les annonces ne sont pas sous la
  liste (softgarden : Vaudoise 45 ; Radancy : Cargill 4, première page seulement), et la région
  quand la ville manque. Restent hors connecteur, avec leur raison : SuccessFactors ancienne
  génération et Eightfold (robots.txt l'interdit : Manor, Aldi, Lidl, Implenia, Haleon),
  Umantis (gabarit propre à chaque client, lieu non structuré : Generali, UniNE), Avature
  (flux RSS mondial sans lieu : HSBC, Takeda), Prospective (Helvetia, connecteur ajouté depuis :
  Baloise), Jibe/iCIMS (API ouverte mais 1 offre suisse : Swissport).
- **2026-11-05 · Les grands employeurs genevois (classement 1999/2019) et le commerce de
  détail.** Ajoutés et collectés : Hirslanden (SuccessFactors de Mediclinic), Zurich
  Assurances, La Mobilière (SuccessFactors), HP et HPE (Workday). 26 autres listés dans
  `companies.csv` avec la raison dans la colonne `ats` : `successfactors-classic` (Manor,
  Lidl, Aldi, Implenia : l'ancienne génération, sans sitemap ; Lidl l'interdit par
  robots.txt), `cornerstone` (MSC, Groupe Mutuel : un connecteur couvrirait les deux),
  `umantis` (Generali, UniNE), `prospective` (Helvetia Baloise), `icims` (Swissport),
  `avature` (HSBC) ; vide = site maison ou qui refuse notre robot (Migros, Fnac, UBS, BNP,
  La Tour : 403). Hors liste, sans plateforme de recrutement (annonces sur jobup) : Dosim,
  Top Net, Cleaning Service, Laiteries Réunies. Disparus ou absorbés : SAirGroup, Credit
  Suisse (UBS), United European Bank (BNP), Zschokke (Implenia), Charmilles (GF Machining
  Solutions).
- **2026-11-05 · Le NPA comme indice de lieu.** Mediclinic tronque la ville (« Laus ») mais
  publie le code postal : un NPA 1000-2999 donne le canton par plages approximatives
  (`geo._NPA_RANGES`), seulement préfixé « CH- » ou dans un lieu qui nomme la Suisse
  (Bruxelles 1000, Sandton 2196 ont aussi 4 chiffres). Le pré-filtre d'URL SuccessFactors
  l'accepte aussi (« …-Laus-1003 »), sauf 2000-2099 (des années). Hirslanden : 26 → 58 offres.
- **2026-11-05 · Les agences de placement entrent, marquées.** Colonne `publisher_type`
  (« employeur » par défaut, « agence ») dans `companies.csv`, la table `companies` et la vue
  `jobs_view` ; facette `--publisher_type` dans `search` et `stats`. Pourquoi : une agence
  publie des postes absents ailleurs (le marché caché), mais souvent sans le nom du client et
  parfois en double avec l'employeur ; le marqueur permettra de dédoublonner et de pondérer
  (M6). Collectée : Specitec (Teamtailor, JSON-LD, 15 offres). Listées sans connecteur :
  Adecco, Manpower, Interiman, Hays, Robert Walters (403), et Academic Work, Michael Page et
  Randstad, collectées depuis le 11.12 (voir plus haut ; « sans JSON-LD » était faux pour
  Michael Page, Randstad, Manpower et Hays). Les jobboards
  (SwissDevJobs, jobs.ch, jobup) restent hors source : ils republient les annonces des
  employeurs ; ils servent de repère (benchmark), comme Adzuna.
- **2026-11-04 · Périmètre élargi à toute la Suisse romande** (GE, VD, FR, NE, VS, JU et le
  Jura bernois avec Bienne, sous le code BE). Décision de Leif après la mesure (≈ +270 offres
  en élargissant seulement le filtre, dont ~190 Coop) : on élargit **et** on ajoute des
  employeurs locaux. Six trouvés avec un ATS déjà supporté : État de Fribourg et Groupe E
  (SuccessFactors), HFR (Oracle), UCB Bulle (Phenom), Lonza Viège (Workday), CSEM
  (JSON-LD). Résultat : 1 001 → **1 650 offres**, 42 → 49 employeurs. Le VS germanophone
  (Viège, Brigue) est inclus : le canton est l'unité, la langue reste un filtre (révisé le
  05.11 : périmètre linguistique, voir plus haut). Abréviations
  des nouveaux cantons seulement entre parenthèses (« Bulle (FR) ») : « FR », « BE », « NE »
  nus sont aussi des codes de pays ; veto ajouté pour l'Allemagne (Freiburg im Breisgau).
  Revue de PR #8 (05.11) : le connecteur JSON-LD filtre aussi le lieu quand l'annonce nomme
  sa ville (CSEM publiait Alpnach, Allschwil : 6 offres hors périmètre, étiquetées NE) ;
  veto « breisgau », « am Rhein », « , DE » ; homonymes VD/NE (Colombier, Corcelles,
  Fontaines) et « Fully » retirés des listes ; le canton tronqué de Coop (« Neuc », « Vala »)
  est complété, dans le lieu comme dans le pré-filtre d'URL (+18 offres Coop). 1 657 offres.
- **2026-11-04 · Le classement déclaré par l'ATS, quand il existe, complète le titre.**
  Colonnes `category` et `level` (texte brut de l'ATS, aujourd'hui SuccessFactors seulement ;
  SmartRecruiters publie aussi `function` et `experienceLevel` : à brancher). La famille vient
  du titre, à défaut de la catégorie ; la séniorité du titre, puis du niveau, puis des années
  d'expérience. Mots-clés ajoutés pour le commerce de détail et les métiers de bouche.
  « Autre » : 431 → 317 offres (Coop 173 → 60). Les « Gestionnaire du commerce de détail
  CFC » de Coop sont sans doute des places d'apprentissage, mais le titre ne le dit pas :
  laissées « Non précisé » (cohérent avec « Électricien CFC »).
- **2026-11-04 · Élargir à toute la Romandie : mesuré, pas fait.** Mêmes 48 employeurs, filtre
  FR / NE / VS / JU / Jura bernois : **≈ +270 offres (+27 %), dont ~190 annonces Coop**
  sans description ; hors Coop ≈ +75 (Richemont 35, EPFL 11, PMI 8, Nestlé 7, Alcon 4…).
  Élargir le filtre ne multiplie pas la base : les employeurs ont été choisis pour GE/VD.
  Ce qui la multiplierait, ce sont les employeurs locaux (cantons, hôpitaux, Groupe E, CSEM,
  Swatch…). Décision de périmètre laissée à Leif ; scripts de mesure hors dépôt.
- **2026-11-04 · Séniorité : le titre, sinon les années d'expérience de la description.**
  Le défaut s'appelle désormais « Non précisé » (il valait « Confirmé·e », ce qui affirmait
  un niveau sans indice : 56 % des offres). Ajout de postdoc / PhD / graduate → Junior. Une
  fourchette (« 2 to 5 years ») compte pour son milieu ; ≤ 2 ans Junior, ≤ 5 Confirmé·e,
  au-delà Senior / Lead. Résultat : « Non précisé » 561 → 342 (dont 129 Coop), Junior 7 → 94.
  Revue de PR #7 : une mention de plus de 15 ans est l'histoire de la maison (« fort de 25 ans
  d'expérience, notre cabinet… »), on passe à la suivante ; « 1 an », « une année » reconnus ;
  « cadre » ne compte que dans le niveau déclaré par l'ATS (« Futur cadre junior », « Relève
  futur·e cadre » sont des programmes de relève → Junior).
  Graphique bonus dans le notebook. La M5 (extraction par LLM) devra battre ces règles.
- **2026-11-04 · Une collecte interrompue est signalée par `quality`.** Table `crawls` : une
  ligne par collecte, avec la liste des entreprises prévues ; `finished_at` n'est écrit qu'à la
  fin (pas dans un `finally`, sinon un Ctrl-C passerait pour une collecte complète). Expérience
  du crash à 60 % : pas de doublon ni de fausse expiration (expiration par entreprise, après sa
  collecte), mais les 40 % restants gardaient des offres périmées sans aucune trace. Pas de
  reprise (« checkpoint ») : la collecte est idempotente, tout relancer est juste, et une
  reprise ne ferait gagner que du temps. Pas de réordonnancement automatique de l'entreprise
  « poison » : les erreurs Python sont déjà isolées par entreprise ; à reconsidérer si un même
  employeur fait tomber le processus deux fois.
- **2026-11-04 · Filtrer côté serveur sur le pays quand l'ATS le permet.** Workday (facette
  `locationCountry`, à défaut `locations` avec les villes que reconnaît `geo`), Oracle
  (`location=Switzerland`) et Phenom (`qcountry`) restreignent la recherche à la Suisse ; le
  filtre de lieu GE/VD reste appliqué offre par offre. PwC : 3 800 offres dans le monde pour
  9 chez nous, JPMorgan : 7 100 pour 11. Vérifié : mêmes chiffres qu'avec le parcours complet,
  offres multi-sites comprises (la facette pays couvre tous les lieux d'une offre : Logitech,
  Alcon). Une facette sans valeur reconnue (pays traduit « Suisse », sites codés) ne prouve
  pas l'absence d'offre : on retombe alors sur le parcours complet (revue de la PR #6).
- **2026-11-04 · Quatre ATS de plus, et un site maison.** Oracle Recruiting Cloud (UBP, OIM,
  JPMorgan), Taleo (OMS, OMPI), Phenom (PMI, P&G, Givaudan), careers.un.org (Secrétariat de
  l'ONU). Le CERN a son propre connecteur (`cern`) : exception à « un connecteur par ATS »,
  justifiée par son volume ; les classes CSS d'un thème WordPress sont fragiles, d'où une
  erreur explicite si plus aucun article n'est lisible.
- **2026-11-04 · SuccessFactors : commune et canton en microdonnées avant l'URL.** Coop sépare
  `addressLocality` (« Aclens », inconnue de `geo`) et `addressRegion` (« Vaud ») : 127 → 209
  offres. Titre de repli `og:title` (l'UIT n'a pas d'`itemprop="title"`).
- **2026-11-03 · Sites maison : un connecteur JSON-LD générique** plutôt qu'un scraper par site.
  L'État de Genève publie ses offres sur ge.ch, chaque annonce balisée en JSON-LD JobPosting :
  le connecteur `jsonld` lit la page de liste (liens un niveau sous le board, `rel="next"`),
  puis le JSON-LD de chaque annonce, et archive ce JSON-LD. Pas de filtre de lieu (l'employeur
  est choisi parce qu'il est local ; ses lieux sont des adresses sans ville).
- **2026-11-03 · Canton de repli : celui de l'employeur**, dans la vue gold `jobs_view`
  (`coalesce`). La table `jobs` garde le canton déduit du lieu seul (25 offres sans canton) :
  l'information manquante reste visible en silver.
- **2026-11-03 · Le client HTTP réessaie aussi sur les pannes réseau** (connexion qui
  n'aboutit pas, timeout), avec le même backoff : ge.ch a été injoignable par intermittence.
- **2026-11-03 · SuccessFactors : le sitemap, puis les microdonnées.** Chaque employeur a son
  site (jobs.sicpa.com, careers.epfl.ch…), d'une génération ancienne (HTML) ou récente
  (JavaScript nourri par `/services/`, interdit par robots.txt). Point commun autorisé :
  `sitemap.xml` liste toutes les annonces, et chaque annonce porte des microdonnées schema.org
  (module partagé `schema_org.py`, aussi utilisé par SmartRecruiters). Génération récente : le
  lieu se lit dans l'URL (`/job/<Lieu>-<Titre>/<id>/`, ce qui précède le titre), la date dans
  `<lastmod>`. Au-delà de 300 annonces (Nestlé : 2 100), pré-filtre sur l'URL avant de
  télécharger. On n'archive que les balises de microdonnées (fixture : 162 Ko → 19 Ko).
- **2026-11-03 · SmartRecruiters : le site public, pas l'API.** Le connecteur lit
  `careers.smartrecruiters.com/<id>` (liste HTML paginée par `api/groups?page=N`) puis
  `jobs.smartrecruiters.com/<id>/<offre>` (annonce balisée en schema.org JobPosting, parsée avec
  BeautifulSoup). Ces hôtes ne publient pas de robots.txt (404) : tout y est permis par
  convention (RFC 9309). Seul `<main>` est archivé en bronze. Piège rencontré : chaque
  employeur groupe sa liste par service (HUG, lieu sur l'offre) ou par lieu (Vitol, lieu dans
  l'en-tête du groupe) ; on lit les deux. CERN redirige vers son propre site : marqué `maison`.
- **2026-11-02 · SmartRecruiters : contexte.** Son `robots.txt` interdit l'API à tous les robots
  sauf LinkedIn (`User-agent: * / Disallow: /`) : le `PoliteClient` refuse donc toute requête.
  Aucune fixture réelle ne peut être créée légitimement, d'où le checkpoint M1 à 7/8.
  Enjeu mesuré le 2026-11-03 (un relevé ponctuel, à la demande de Leif, robots.txt ignoré :
  une requête par employeur, rien de stocké) : 7 employeurs, 586 offres dont **au moins 121 en
  GE/VD** (HUG 47, CERN 33, Swissquote 28, Vitol 8, Nexthink 5 ; LDC 0 sur les 100 premières de
  365). Piste légitime : le site public `careers.smartrecruiters.com/<entreprise>` est, lui,
  autorisé par son robots.txt (HTML à parser au lieu de JSON).
- **2026-11-02 · Connecteur Greenhouse** (Proton) : une seule requête rapporte tout le board,
  descriptions comprises, et la langue déclarée de l'annonce.
- **2026-10-30 · La base vit sur le VPS de Leif, la collecte nocturne aussi** (timer systemd,
  voir [`deploy/`](deploy/README.md)). Faire tourner la collecte sur GitHub Actions aurait
  obligé à transférer `jobs.duckdb` dans les deux sens chaque nuit et à confier une clé SSH à
  GitHub. GitHub Actions servira à la CI (M8).
- **2026-10-30 · Expiration : on alerte, on ne bloque pas.** La base s'aligne toujours sur la
  source. Une disparition massive (plus de la moitié des offres actives et au moins 5, ou une
  collecte vide) est signalée (`ALERTE`, statut `suspect`, commande `quality`). Si c'était une
  panne, les offres reviennent à la collecte suivante avec leur `first_seen` d'origine.
- **2026-10-30 · Un fichier brut par collecte** (`<ats>__<entreprise>__<hhmmss>.json.gz`) :
  deux collectes le même jour ne s'écrasent plus.
- **2026-10-30 · Notes d'apprentissage dans Notion** plutôt que dans git : privées, durables,
  lisibles hors IDE ; le dépôt public n'en contient que le modèle.
- **2026-10-22 · Dédoublonnage par URL ou par empreinte « entreprise + titre + lieu ».**
  Compromis accepté : deux vrais postes identiques au même endroit peuvent fusionner.

## Contraintes à connaître

- **SuccessFactors, des descriptions maigres** (rapport qualité du VPS, 06.11) : 46 % des
  offres ont moins de 300 caractères de description et 25 % ne sont ni en français ni en
  anglais (surtout Coop, en allemand). Peu de mots en commun avec un CV : BM25 les classe mal.
- **Coop : des annonces sans description** (titre, taux, référence seulement : c'est ce que
  publie Coop). 209 offres sur 1 002, presque toutes classées « Autre » et en langue « other »
  (texte trop court pour la détection). À pondérer, voire à écarter, pour la recommandation.
  Vérifié le 04.11 sur la page elle-même : le bloc « description » ne contient que le titre.
  La page a en revanche des champs « libellé : valeur » (`data-careersite-propertyid`),
  archivés depuis le 04.11 (`details` dans le bronze) : « Spécialisation professionnelle »
  → colonne `category`, « Poste » → `level`. Coop ne les remplit que sur ~60 annonces sur
  204 (pas sur les apprentissages ni les stages d'orientation).
- **Sans connecteur possible pour l'instant** : UNIGE (contrôle anti-robot « Vérification de
  sécurité »), TPG (403), Edmond de Rothschild (offres suisses sans ville), OMC (lieu « CWR »),
  Ferring (pas d'offre suisse sur son board Workday), API WordPress du CERN (authentification).
  Romandie (04.11) : Université de Neuchâtel (Umantis, connecteur ajouté depuis), RHNe et BCN (annonces sur jobup
  seulement), Takeda (Avature), BMS (robots.txt l'interdit), Swatch Group (site qui ne
  répond pas au robot) ; État de Neuchâtel, État du Valais, Hôpital du Valais, canton du Jura,
  Syngenta, Tornos, Sonceboz : ATS non identifié (sites maison, à creuser).
- **Offres en allemand** depuis l'élargissement (Lonza, Coop Haut-Valais, État de Fribourg) :
  ~280 offres en langue « other », et des titres que les règles FR/EN ne classent pas.
  Quelques mots-clés allemands ajoutés ; le reste attend l'extraction par LLM (M5).
- **DuckDB : un seul processus écrivain à la fois.** Deux `crawl` en parallèle : le second échoue
  (fichier verrouillé). Collecter séquentiellement.
- **Phenom (P&G, PMI, Givaudan)** : sitemaps par pays, mais URL sans lieu ; il faudrait
  télécharger chaque annonce pour la situer (P&G : 870+ annonces). Pas encore fait.
- **Scan de secrets GitHub** : le HTML archivé peut embarquer des clés publiques de tiers (la
  carte Google Maps des annonces SmartRecruiters a déclenché une alerte le 2026-11-03, sans
  risque : ce n'est pas notre clé). On n'archive que le contenu utile de l'annonce.
- **SuccessFactors, cas non couverts** : SIG (ni lieu dans l'URL ni dans les microdonnées :
  0 offre), Tetra Pak (`sitemap.xml` est un flux RSS), Pictet, CICR-ancien et UNIL (sur
  `career*.successfactors.eu`, interdit par robots.txt). Givaudan est en réalité sur Phenom.
- **Carte des ATS (2026-11-03, `uv run job-rec-ai boards`)** : Workday 13, SuccessFactors 11,
  SmartRecruiters 7, Oracle 3, Phenom 2, et un employeur chacun pour Cornerstone, iCIMS, Workable
  et Softgarden ; 15 employeurs sans ATS identifié (sites maison : État et Ville de Genève, CHUV ;
  protégés : JTI derrière un contrôle anti-robot, Rolex ; Mercuria ne publie que sur LinkedIn).
  Les sites SuccessFactors des employeurs (`jobs.sicpa.com/search/`, `careers.epfl.ch`…)
  autorisent les robots ; les domaines `career*.successfactors.eu`, non.
- **Les URL de board ne sont fiables qu'après une collecte réelle.** Le 2026-11-02, Richemont
  (`wd3`, 404) et PMI (passé chez Phenom) étaient faux ; Caterpillar, Logitech, Medtronic et
  Edwards répondent. `uv run job-rec-ai boards` marque d'un « ? » les boards jamais vérifiés.
- **Le réseau des sessions Claude cloud bloque les ATS** (`*.myworkdayjobs.com`,
  `api.smartrecruiters.com`). Toute collecte réelle, et la création des fixtures
  (`uv run job-rec-ai fixture <entreprise>`), se fait sur le VPS ou en local.
- **Les notes vivent dans Notion** ([base privée](https://app.notion.com/p/b50dbb73996340038d720ae515550d33)).
  `docs/learnings/` (gitignoré) n'en est qu'une copie locale, à recréer depuis Notion en début de
  session : le test `test_premiere_note_de_savoir` en a besoin.

## Prochaines étapes

- **M4 : rendre le résultat robuste.** Une seule requête (un CV) et 10 offres notées 2 : seuls
  les écarts d'environ 0,1 ou plus se lisent. Ajouter les 3-4 CV anonymisés prévus en M3, puis
  relancer `eval --pool` (les nouvelles offres du pool sont à noter) et `eval --api`.
- **Hybride en prod : reste à faire.** Vérifier que la politique de confidentialité de DoxAI
  couvre l'envoi du profil à Infomaniak pour la recommandation (pages légales hors du
  conteneur, non lues). Surveiller `fallbacks` dans `/status` et la latence de l'API
  d'embeddings (113 ms à 2,5 s, 2 erreurs sur 16 appels le 01.12). Piste : garder en mémoire,
  jamais sur disque, le vecteur d'un `cv_text` déjà vu (un profil change rarement).

- Collecte de 3 h 17 : si elle s'allonge encore, collecter plusieurs hôtes en parallèle (délai : 6 h).
- Vérifier Cargill, Louis Dreyfus Company, Procter & Gamble et CSEM : 0 offre sans erreur le
  01.01.2027 ; site réellement vide ou connecteur cassé ?
- Les anciens chiffres de nDCG@10 ne valent pas mesure du corpus national.
- Coop : environ une offre sur cinq n'a encore que son titre (absente de Prospective).

1. Familles de métiers : 667 offres sur 1 884 dans « Autre » (Coop, Lonza, État de
   Fribourg) : enrichir `families.py` (allemand surtout) ou attendre l'extraction par LLM (M5).
2. Romandie : identifier l'ATS des États de Neuchâtel, du Valais et du Jura et de l'Hôpital
   du Valais (gros employeurs locaux, pas encore couverts).
3. Décider du sort des annonces sans description (Coop) et des offres d'agence (doublons
   avec l'employeur, client anonyme) pour la recommandation (M6).
4. Mesurer la couverture par employeur contre un agrégateur (expérience reportée par Leif) ;
   pistes restantes : État de Vaud, CHUV, Ville de Genève, Migros Genève/Vaud, HCR.
5. DoxAI : les offres recommandées, les routes `/jobs` et les logos sont en production. Relire
   quelques annonces réelles en Markdown (Coop, SuccessFactors) et regarder quelques logos.
6. Interpréter ensemble la première sortie de `uv run job-rec-ai quality` (elle est dans
   `journalctl -u job-rec-ai-crawl` sur le VPS) ; journaliser la collecte source par source
   au fil de l'eau (aujourd'hui : rien pendant 75 min, puis le résumé).
7. M3 : vérifier que BM25 généralise au-delà du profil de Leif. Contrainte (Leif,
   06.11) : il ne peut pas juger la pertinence d'offres pour des métiers qu'il n'a pas.
   Pistes : CV et notes de vrais amis (rejoint « faire tester par 3 amis » de M7), ou un
   LLM juge (M5) calibré d'abord sur les 38 notes de Leif (accord mesuré). Note « mesurer
   avant d'optimiser » écrite.
   Filtres durs à la requête tirés du profil DoxAI (Genève ou à distance, 80 % maximum).
   Plus tard : brancher `recommend` sur l'app DoxAI ; tests A/B/C (interleaving) en M4-M7.
8. Finir M0 : règles perso dans `CLAUDE.md`, Milestones GitHub.

## Journal des sessions

- **2027-01-02 (Hirslanden)** : bilan de la première collecte du VPS avec les PR #34 à #42,
  adresse de Hirslanden corrigée ; rien de déployé. Ruff valide, 670 tests.

- **2027-01-02 (revue de la PR #33)** : clés Adzuna masquées dans les erreurs et le journal,
  facettes pays Workday non standard retirées ; rien de déployé. Ruff valide, 670 tests.

- **2027-01-01 (mise en ligne)** : image `6a765b3` sur le VPS, collecte complète mesurée (3 h 17,
  9 640 offres), sauvegarde de nuit étendue à jobrec ; `deploy/README.md` aligné sur le serveur,
  garde « collecte en cours » corrigée (elle ne détectait rien).

- **2027-01-01 (textes Coop)** : texte des annonces Coop pris chez Prospective par code de
  référence ; rien de déployé. Ruff valide, 663 tests.

- **2027-01-01 (revue des PR 37 à 40)** : mémoire de l'API, délai de collecte et cinq défauts de
  collecte corrigés ; étapes dans `deploy/README.md` ; rien de déployé. Ruff valide, 661 tests.

- **2027-01-01 (employeurs de swissjobs.app)** : 20e connecteur (Solique), 41 employeurs, environ 2 300
  offres collectées en local ; rien de déployé. Ruff valide, 646 tests.

- **2027-01-01 (hôpitaux cantonaux)** : 18 hôpitaux lus, 4 connecteurs (umantis, hireserve,
  johdi, ksb) ; rien de déployé. Ruff valide, 629 tests.

- **2027-01-01 (TotalEnergies)** : 15e connecteur (Avature), 21 offres collectées en local ;
  rien de déployé. Jokers de robots.txt lus par Protego. Ruff valide, 597 tests.

- **2027-01-01 (Rocken)** : agence ajoutée à `companies.csv`, exclue (403 Cloudflare) ; aucune
  offre collectée, pas de code modifié.

- **2026-12-11 (Randstad, Michael Page)** : connecteur `jsonld` étendu, 629 offres collectées
  en local ; rien de déployé. Canton de repli retiré aux agences. Ruff valide, 572 tests.

- **2026-12-11 (Academic Work)** : 14e connecteur, 42 offres collectées en local ; rien de
  déployé. Corpus des relevés de `test_jobs_api.py` figé aux 13 fixtures d'origine, pour
  qu'une nouvelle fixture ne change plus les classements attendus. Ruff valide, 566 tests.

- **2026-12-03 (Workday)** : collecte du 03.12 : 232 offres expirées par la règle des
  14 jours (Richemont 141, Lombard Odier 51, WEF 15, Specitec 12, PwC 11, Julius Baer 2).
  Apports réels d'Adzuna mesurés ; facettes pays Workday reconnues sous leurs trois noms
  (retiré le 02.01.2027).
  Ruff valide, 561 tests réussis.

- **2026-12-02 (Adzuna)** : doc et conditions lues, 15 appels de test (10 restants),
  analyse de couverture et de qualité ; exception robots.txt pour l'API Adzuna.

- **2026-12-02 (déploiement PR #32)** : VPS passé de `ab3e6f5` à `902b6cc` (sauvegarde
  `.env.bak-20261202-902b6cc`), API saine en ~18 s, `hybrid`, 4 825 offres, 312 Mo sur 768.
  Première expiration à 14 jours attendue à la collecte du 03.12 (230 offres Workday).
  Suite décidée : demander une clé Adzuna pour mesurer la couverture des 15 employeurs
  Workday bloqués (Adzuna servait jusqu'ici d'étalon, pas de source).

- **2026-12-02 (Workday)** : diagnostic des 429 (défi Cloudflare sur l'IP du VPS, pas un
  débit), `BlockedByBotProtection`, expiration des offres non revues depuis 14 jours
  (`MAX_UNSEEN`), puis corrections de la revue (garde-fou sans succès, 429 sur une
  annonce, page de défi). Ruff valide, 558 tests réussis.

- **2026-12-02 (collecte et README)** : première collecte du VPS avec la PR #29 (1 h 44,
  03:17 → 05:01 UTC) : 4 628 → **4 825 offres actives**, 309 nouvelles, 154 expirées,
  68 employeurs, 26 cantons, 43 sans canton ; toutes encodées (0,02 CHF). Nouveaux employeurs :
  Roche 134, ABB 47, Swiss Re 25, Kuehne+Nagel 7, Clariant 2. Les 429 de Workday
  persistent : 15 sources en échec (Lonza, Julius Baer, Richemont, PwC, HP…), plus
  Specitec (robots.txt) ; leurs offres précédentes restent actives. README remis à jour
  (hybride en production, M4 et M6, `/status`, `/recommend`, commandes `embed` et `eval --api`).

- **2026-12-01 (déploiement PR #29)** : VPS passé de `4fd8e2b` à `ab3e6f5` (sauvegarde
  `.env.bak-20261201-ab3e6f5`), API saine en ~14 s ; `/status` : `hybrid`, 4 628 offres et
  vecteurs, 0 repli ; 327 Mo sur 768. Image vérifiée : les 5 employeurs sont dans
  `/app/companies.csv`, Phenom sans `s=1`. Premier effet attendu à la collecte du 02.12.

- **2026-12-01** (employeurs alémaniques) : ajout de Roche, ABB, Kuehne+Nagel (Phenom),
  Swiss Re et Clariant (SuccessFactors) ; Phenom ne trie plus (« s=1 » annulait le filtre
  suisse), pagination vérifiée stable sur Roche (136 offres = totalHits, deux parcours
  identiques) ; `RemoteProtocolError` réessayée avec backoff. Ruff valide, 551 tests réussis (après fusion de `main`).

- **2026-12-01 (revue de la PR #26)** : 7 points, 6 corrigés. Une ligne tronquée de
  `usage.jsonl` empêchait l'API entière de démarrer (elle est maintenant ignorée et signalée).
  Une lecture ratée du cache des vecteurs figeait BM25 jusqu'à la collecte suivante (elle est
  réessayée au rafraîchissement suivant). Le délai de 4 s valait par phase réseau, pas au total :
  il est désormais borné au total par un pool de threads, pour l'embedding comme pour le
  reranker. Scores -inf du reranker : erreur 500, l'ordre hybride est désormais gardé. Retrait
  du nom en évaluation : les particules (« de », « la ») effaçaient presque tout le CV. Ligne de
  tableau corrigée. Non corrigé : le plafond mensuel n'est pas atomique entre threads (au
  pire ~0,0001 CHF par requête simultanée au-delà du plafond).

- **2026-12-01 (déploiement)** : PR #26 fusionnée, VPS passé de `3c252af` à `2c68ee7` (sauvegardes
  `*.bak-20261201*` dans `/opt/job-rec-ai` et `/etc/systemd/system`). Encodage initial : 2 717
  textes distincts pour 4 628 offres, 0,125 CHF, 3 min 07 s. `/status` : `hybrid`, 4 628 vecteurs.
  Mémoire de l'API sous Linux : 330 Mo en BM25, 383 Mo en hybride (plafond 768 Mo) ; VPS :
  ~1,3 Go disponibles, 1 Go de swap utilisé. `/recommend` sur 16 profils fictifs : médiane
  ~0,5 s, de 136 ms à 4 s ; 2 replis BM25 (`ApiError` d'Infomaniak). La latence vient de l'API
  d'embeddings (113 ms à 2,5 s par appel), pas du calcul local. Coût d'une recommandation :
  ~0,000003 CHF.

- **2026-12-01** : les 54 offres restantes notées (en ~17 min, « rapidement » selon Leif : bruit
  d'étiquetage possible) sur la page de notation, republiée avec le texte complet des annonces
  (beaucoup de liens morts). Pool de 92 noté à 100 % (2 : 10, 1 : 25, 0 : 57). nDCG@10, requête
  `cv` (ce que reçoit `/recommend`) : `bm25` 0,578 ; `qwen3-8b` 0,626 ; `bm25+qwen3-8b` 0,667 ;
  `qwen3-8b-chunks` 0,704. Meilleure ligne : `bm25+qwen3-8b · profil` 0,727. Les 7 premières
  lignes utilisent toutes des embeddings. Rerankers : au mieux +0,02 (Qwen3, `cv`), sinon pertes
  jusqu'à −0,24, pour 10 à 20 fois le coût et 0,5 à 3 s : le garder éteint est confirmé. MiniLM
  seul 0,30 à 0,39 : l'avance provisoire de `bm25+minilm` venait des offres non notées. Notes
  sauvegardées dans `data/private/eval/sauvegardes/notes-m4-2026-12-01.json`. Dépensé : 0,49 CHF sur 3.

- **2026-11-25** : hybride branché sur `/recommend` (PR ouverte, rien de déployé). Essai réel sur
  5 216 offres : 182 à 327 ms (BM25 ~20 ms), 0,69 à 1,7 s avec reranker. Découvert : le pic de
  rechargement de BM25 seul (438 Mo sous Windows) dépasse déjà le plafond de 384 Mo du conteneur.
  `/recommend` ne connaît pas le nom de la personne (l'évaluation si) et ne peut pas retirer la
  ligne qui le porte : à l'appelant de ne pas l'envoyer. Page de notation publiée le 25 au lieu du
  23 (aperçu local bloqué). Dépensé : 0,484 CHF sur 3.

- **2026-11-23** : M4 par l'API Infomaniak (étapes 0 à 4). 5 modèles vérifiés par appel, corpus
  indexé (3 256 textes distincts), expérience « date de coupure ». Contraintes découvertes :
  le rerank facture la requête à chaque document ; MiniLM refuse plus de 128 tokens. Baseline
  mesurée sur le corpus national : `bm25 · cv` passe de 0,779 à 0,483 de nDCG@10 ; 4 offres
  de son top 10 n'y sont pas notées et comptent 0 (cause principale probable, l'idf change aussi). Pool étendu :
  92 offres, 54 à noter. Dépensé : 0,48 CHF sur 3.

- **2026-11-20** : langue des annonces corrigée (Coop « Verkäufer:in Food » sortait `en`) :
  mots-outils propres à une langue, de/it reconnus, texte d'abord puis langue déclarée par
  l'ATS (SuccessFactors, Prospective, Oracle), colonne `declared_language`, commande
  `backfill-language --dry-run`. Mesuré sur une copie de la base locale : 2 607 → 1 094
  offres `en`, 3 261 langues changées, second passage sans effet. Ruff valide, 517 tests.

- **2026-11-17** : familles de métier pour l'onboarding de DoxAI : filtre `families` sur
  `/jobs` et `/recommend`, facette `facets.families`, routes `GET /families` et
  `POST /classify` (règles, sans modèle) ; réponses inchangées sans le filtre (tests sur les
  13 fixtures relevés sur `main`). Ruff valide, 502 tests réussis.

- **2026-11-16** (relecture) : revue de la branche `codex/switzerland-crawl` ; géographie
  sur le répertoire officiel swisstopo, veto des homonymes étrangers étendu, Moutier → JU.
  Mesuré sur la base locale sans la modifier : 135 → 70 offres sans canton. Constat :
  les 2 651 offres Coop n'ont que leur titre (médiane 34 caractères), donc 1 506 sont
  détectées `en` à tort. Ruff valide, 487 tests réussis.

- **2026-11-16** : fin du crawl local et comparaison à la sauvegarde ; 4 961 offres au premier
  passage, puis 5 046 après reprise d'EY. Correctif du pré-filtre postal SuccessFactors,
  bilan détaillé, README et procédure VPS actualisés. Ruff valide, 453 tests réussis.

- **2026-11-15** : synchronisation GitHub ; périmètre de collecte étendu aux 26 cantons,
  Lonza réactivée, tests géographiques/connecteurs adaptés, documentation et roadmap
  alignées sur le VPS déjà déployé. Ruff valide, 447 tests réussis. Copie locale :
  1 692 offres actives (dernière collecte le 05.11), aucun nouveau volume national mesuré.
  Nouvelle collecte nationale à lancer après publication.

- **2026-11-07** (soir) : `company_domain` sur `/jobs`, `/jobs/{id}`, `/jobs/{id}/similar` et
  `/recommend` (logos de DoxAI) : colonne `domain` de `companies.csv` (65 sources),
  overrides, recherche logo.dev en cache, commande `resolve-domains` ; 391 tests.
- **2026-11-07** (suite) : routes `/jobs` pour les pages publiques d'offres de DoxAI
  (liste, détail en Markdown, offres semblables), `id` dans `/recommend`, colonne
  `description_markdown` et commande `backfill-markdown` ; 345 tests.
- **2026-11-07** : image publiée (PR #16, YAML du workflow réparé), API déployée sur le VPS,
  staging DoxAI branché ; README de déploiement corrigé d'après le terrain ; `/status` relit
  la base.
- **2026-11-06** (suite) : API FastAPI, Dockerfile, CI et image GHCR, déploiement Docker
  pour le VPS de DoxAI, contrat d'intégration ; checkpoint M8 (API) 3/3.
- **2026-11-06** : revue de PR #14, 9 corrections (requête sans coordonnées ni nombres,
  plancher du hasard mesuré, re-pooling idempotent) ; nDCG@10 0,779.
- **2026-11-05** (après-midi) : PR #12 et #13 fusionnées ; M3 commencé (cosinus, texte du
  CV, expérience du cosinus brut : l'offre visée 75ᵉ ; TF-IDF : 2ᵉ ; BM25 : 1ʳᵉ) ;
  métriques, pooling de 38 offres, page d'annotation, 38 notes de Leif : BM25 répété
  en tête (nDCG@10 0,775), devenu le système par défaut.
- **2026-11-05** (matin) : périmètre linguistique (Zermatt repéré par Leif) ; Haut-Valais,
  Singine, Morat et Seeland écartés ; 1 884 → 1 692 offres, Lonza exclue.
- **2026-11-05** (fin) : explorateur d'offres (`explore`, `data/offres.html`).
- **2026-11-05** (nuit, suite) : connecteur Prospective, Helvetia Baloise collectée (41).
  1 884 offres, 60 sources.
- **2026-11-05** (nuit) : revue de PR #9 et #10, 8 corrections ; le travail Romandie (PR #8,
  fusionnée dans une branche déjà fusionnée) ramené sur `main`.
- **2026-11-05** (soir) : connecteurs Workable et Cornerstone ; JSON-LD avec chemin
  d'annonces (softgarden, Radancy) ; Debiopharm, MSC, Groupe Mutuel, Vaudoise, Cargill
  collectés. 1 843 offres, 59 sources.
- **2026-11-05** (fin) : marqueur « agence » (`publisher_type`) ; Specitec collectée ;
  8 autres agences listées. 1 756 offres.
- **2026-11-05** (suite) : grands employeurs genevois et commerce de détail passés en revue
  (31 ajoutés à la liste, 5 collectés : Hirslanden, Zurich, Mobilière, HP, HPE) ; NPA comme
  indice de lieu ; étude des agences et jobboards. 1 741 offres, 53 employeurs.
- **2026-11-05** : revue de PR #7 et #8, corrections : séniorité (cadre, histoire de la maison,
  singulier), l'alerte « collecte interrompue » survit à une collecte partielle, `rederive` par
  noms de colonnes, case « Identifier l'ATS » décochée (24 employeurs sans ATS identifié) ;
  CSEM hors périmètre écarté, homonymes allemands et vaudois, canton tronqué de Coop.
- **2026-11-04** (nuit) : périmètre élargi à la Suisse romande ; 6 employeurs locaux ajoutés
  (État de Fribourg, Groupe E, HFR, UCB, Lonza, CSEM) ; 1 650 offres, 0 erreur ; graphique
  par canton dans le notebook.
- **2026-11-04** (soir) : version HTML du notebook (`docs/marche-emploi.html`) ; expérience du
  crash à 60 % ; alerte « collecte interrompue » dans `quality` (table `crawls`) ; séniorité
  par les années d'expérience + graphique ; pourquoi Coop n'a pas de description (il n'en
  écrit pas) et lecture de ses champs structurés ; mesure de l'élargissement à la Romandie.
- **2026-11-04** (fin) : livrables M1 et M2 : notebook `notebooks/marche-emploi.ipynb`
  (top 20 des employeurs, langues, familles, secteurs, âge des offres ; images dans
  `docs/img/`, deux dans le README). Lecture : 53 % d'offres en anglais, 43 % en « Autre »
  (dont 173 Coop), âge médian 15 jours, 26 offres de plus de 6 mois. CLI : sortie forcée en
  UTF-8 (`boards` plantait dans la console Windows sur « ✓ »).
- **2026-11-04** (suite) : objectif 1 000 atteint : **1 002 offres actives**, 42 employeurs,
  0 erreur. Connecteurs Oracle (UBP 50, JPMorgan 11, OIM 8), Taleo (OMPI 10, OMS 2), Phenom
  (Givaudan 14, PMI 5, P&G 2), careers.un.org (ONU 48), CERN (31) ; nouveaux employeurs sur
  les ATS existants : Coop 209, EY 36, UIT 18, Fonds mondial 12, PwC 9, IMAD 9, Hospice
  général 5, Clair Bois 3, Securitas 3, OIT 2 ; filtrage par pays côté serveur ; quartiers
  genevois et communes vaudoises ajoutés à `geo`. Revue de la PR #6 : 10 constats traités
  (facette Workday sans valeur reconnue → parcours complet, pagination Taleo selon le
  serveur, échappements JavaScript, dates Taleo et CERN via le flux RSS, pagination de la
  liste CERN, commune/canton SuccessFactors seulement s'ils sont complets).
- **2026-11-04** : revue des PR #3 à #5 (un sous-agent par PR), 10 constats corrigés :
  redirections soumises au robots.txt de leur cible, annonce retirée qui ne fait plus
  échouer l'employeur, veto géo lieu par lieu, pré-filtre Nestlé, dates Java CET, JSON-LD
  robuste et textes nettoyés, canton de repli limité aux sites maison. Collecte complète :
  514 offres actives, 0 erreur (24 vraies expirations depuis la veille).
- **2026-11-03** (suite) : objectif 500 atteint : **523 offres actives**. Richemont raccordé
  (board Workday corrigé : 74 offres), Alcon et Julius Baer ajoutés, connecteur JSON-LD pour
  l'État de Genève (82), canton de repli de l'employeur, réessai sur pannes réseau ;
  `replay` des archives bronze pour appliquer le nouveau parseur sans re-télécharger.
- **2026-11-03** (suite) : connecteur SuccessFactors (EPFL 67, Nestlé 60, BCV 31, CICR 17,
  SICPA 7, Genève Aéroport 1) : 364 offres actives ; correctif `geo` (tirets ≡ espaces,
  coquille Grand-Saconnex) ; alerte de secret GitHub traitée (clé Maps publique de
  SmartRecruiters retirée des archives) ; test d'enrichissement rendu déterministe.
- **2026-11-03** (suite) : connecteur SmartRecruiters réécrit sur le site public ; checkpoint
  M1 à 8/8 ; collecte réelle : 181 offres actives (HUG 47, Lombard Odier 47, Swissquote 28,
  WEF 12, Logitech 10, Trafigura 8, Vitol 8, Proton 7, Nexthink 5…) ; LDC vérifié : 331 offres,
  aucune en Suisse.
- **2026-11-03** (en local) : visite des pages carrière des 43 employeurs sans ATS (client HTTP
  puis navigateur) : 28 ATS identifiés, `companies.csv` complété ; 5 nouveaux boards Workday
  (Lombard Odier, Trafigura, Gunvor, Temenos, WEF) ; collecte réelle : 94 offres (Lombard Odier
  47) ; relevé ponctuel du volume SmartRecruiters.
- **2026-11-02** (en local, réseau ouvert) : fixture Workday réelle (Logitech) ; connecteur
  Greenhouse + fixture (Proton) ; correctif `geo` (les lieux multi-sites citant la Suisse et un
  pays étranger étaient écartés : 3 offres Proton sur 7 perdues) ; boards Richemont et PMI
  corrigés ; première vraie collecte : 24 offres (Logitech 12, Proton 7, Medtronic 4, Edwards 1,
  Caterpillar 0) ; découverte du blocage SmartRecruiters par robots.txt.
- **2026-10-30** : revue et fusion du travail M1/M2 ; première note (venv) ; contrôles qualité
  (alerte d'expiration, commande `quality`, bronze par collecte) ; timer systemd pour le VPS ;
  création de ce fichier ; notes migrées vers Notion ; PR #1 fusionnée.
- **2026-10-22** : M1/M2 : connecteurs Workday et SmartRecruiters, modèle `Job`, DuckDB,
  upsert idempotent, diff de collectes, CLI (`crawl`, `search`, `stats`, `benchmark`…).
