# Ce qu'on sait de l'API de SensCritique

Tout ce qui suit a été lu dans les bundles JavaScript publics du site ou observé sur de
vraies réponses, le **08/12/2026** (build `6OLvTejjYW-yorwEUxaQM` du site). SensCritique n'a
pas d'API officielle : rien ici n'est garanti dans le temps.

## Plan utilisé

**Plan A : l'API GraphQL du site**, `POST https://apollo.senscritique.com/`, corps JSON
`{"operationName", "query", "variables"}`, en-tête `content-type: application/json`. Elle
répond sans authentification pour un profil public et accepte une requête libre (pas de
liste fermée de requêtes).

**Plan B : la page HTML** `https://www.senscritique.com/<pseudo>/collection`. Elle est
rendue côté serveur : `<script id="__NEXT_DATA__">` contient
`props.pageProps.__APOLLO_STATE__`, le cache Apollo normalisé (`ROOT_QUERY` → `User:<id>` →
`collection:{…}` → `Product:<id>` → `ProductUserInfos:<id>`). Le client y passe seul quand
le plan A échoue (réseau, HTTP autre que 200, réponse non JSON, `errors`, forme inattendue,
réponse de plus de 5 Mo).
Un profil introuvable ne déclenche pas le plan B.

Le plan B ne couvre que `ma_collection` et `mes_stats` : la page de recherche est interdite
aux robots, et la fiche d'une œuvre n'a pas été jugée nécessaire.

## Requêtes

Les requêtes du site se lisent dans ses bundles JS publics (`/_next/static/chunks/*.js`, champ
`loc.source.body` de chaque document GraphQL compilé). Leur texte n'est pas reproduit dans ce
dépôt ; voici les opérations dont le client s'inspire :

| Opération du site | Rôle |
| --- | --- |
| `UserCollection` | **la requête de collection du site**, avec ses fragments `UserMinimal`, `UserNano`, `ProfileStats`, `UserStatsData`, `ProductList`, `ProductUserInfos` |
| `UserStats` | page de statistiques : `ratingsStats` (nombre de notes de 1 à 10) |
| `Product` | fiche d'une œuvre, avec `ProductMinimal`, `CommonProductMinimalInfos`, `ProductNano` |
| `SearchProductExplorer` | recherche d'œuvres |

Ce que le client envoie est dans `src/senscritique_mcp/requetes.py`. Ce sont les mêmes
opérations, **réduites aux champs que les outils renvoient**. Deux raisons :

- la requête du site demande le profil complet (`UserMinimal` : nom affiché, prénom, nom,
  courriel, date de naissance, code postal, avatar) et l'API le renvoie en partie pour un
  profil public. Le client n'en a pas besoin, donc ne le demande pas ;
- moins de travail pour le site.

Deux requêtes envoyées combinent des champs vus dans deux requêtes du site, sur le même
type :

- `Product` ajoute `otherUserInfos(username:)`, champ de `Product` pris dans
  `UserCollection`, pour connaître le rapport du profil à l'œuvre sans être connecté
  (`currentUserInfos`, que demande le site, exige une session) ;
- `UserStats` demande `collection { total filters }` comme `UserCollection`, et
  `ratingsStats` comme la requête d'origine.

Chaque champ envoyé a été vérifié sur une vraie réponse.

## Valeurs de `universe`

Correspondance complète, lue dans le bundle :

| Id | Nom (`universe` de l'API) | Libellé du site | Univers de l'outil |
| --- | --- | --- | --- |
| 1 | `movie` | Films | `film` |
| 2 | `book` | Livres | `livre` |
| 3 | `game` | Jeux vidéo | `jeu` |
| 4 | `tvShow` | Séries | `serie` |
| 5 | `tvShowSeason` | (saison) | lu comme `saison` |
| 6 | `comicBook` | BD | `bd` |
| 7 | `musicAlbum` | Albums | lu comme `album` |
| 8 | `musicTrack` | Morceaux | lu comme `morceau` |
| 26 | `contact` | Personnalités | (pas une œuvre) |
| 32 | `tvShowEpisode` | (épisode) | lu comme `episode` |

L'écriture change selon l'endroit :

- la variable `universe` de `UserCollection` attend le **nom** (`tvShow`). Une valeur
  inconnue, par exemple l'id `"4"`, est **ignorée sans erreur** : l'API renvoie alors toute
  la collection ;
- le champ `Product.universe` et les facettes `filters.universe[].value` donnent l'**id**
  (un entier dans le premier cas, une chaîne dans le second) ;
- le paramètre `universe` de l'URL de la page de collection attend l'**id**
  (`?universe=4`) ;
- la recherche filtre par nom : `filters: [{identifier: "universe", termValues: ["book"]}]`.

## Valeurs de `order` (`CollectionSort`)

| Valeur | Libellé du site | Tri de l'outil |
| --- | --- | --- |
| `LAST_ACTION_DESC` | Dernière action (tri par défaut de la page) | `recent` |
| `USER_RATING_DESC` | Note de l'utilisateur | `ma_note` |
| `RATING_DESC` | Note globale | `note_moyenne` |
| `DATE_RELEASE_DESC` | Date de sortie | `sortie` |
| `POPULARITY_DESC` | Popularité | `popularite` |
| `TITLE_ASC` | Titre | `titre` |
| `MY_RATING_DESC` | Ma note (réservé aux connectés sur le site) | non utilisé |

Les sept ont répondu sans authentification. Une valeur hors de l'énumération donne HTTP 400.

## Valeurs de `action` (`ProductAction`)

| Valeur | Libellé de la facette | Statut de l'outil |
| --- | --- | --- |
| `DONE` | Achevés | `vu` |
| `WISH` | Envies | `envie` |
| `CURRENT` | En cours | `en_cours` |
| `RATING` | Notés | sert à `note_min` ; `note` dans `par_statut` |
| `RECOMMEND` | Coups de cœur | `coup_de_coeur` dans `par_statut` |
| `SHOPPING_LIST` | Liste d'achats | non utilisé |
| `RECENT` | (pas de facette) | non utilisé |

`DONE`, `WISH`, `CURRENT` et `RATING` ont été essayés comme filtres. `RECOMMEND`,
`SHOPPING_LIST` et `RECENT` sont lus dans le bundle, pas essayés.

## Comportements observés

- **Pagination** : `limit` et `offset`. Sans `limit`, l'API renvoie 12 œuvres ; le site en
  demande 18 ; 100 est accepté (au-delà : pas essayé).
- **`total`** tient compte de `universe` et de `action`.
- **Facettes** (`filters.universe`, `filters.action`) : chacune est calculée avec l'autre
  filtre appliqué, pas le sien. Avec `action: WISH`, `filters.universe` donne les envies par
  univers ; avec `universe: book`, `filters.action` donne les livres par statut.
- **Séries et `DONE`** : une série marquée vue a `isDone: true`, mais le filtre
  `action: DONE` ne renvoie aucune série et la facette « Achevés » vaut 0 pour l'univers
  des séries. Le client filtre donc lui-même `isDone` pour `univers=serie, statut=vu`.
  Observé sur un seul profil : à confirmer sur d'autres.
- **`ratingsStats`** peut différer de quelques unités de la facette `RATING`.
- **Dates** : `dateDone` est un horodatage ISO (`2024-03-09T00:00:00.000Z`) ou `null` ;
  `dateRelease` est `AAAA-MM-JJ`, parfois avec mois et jour à `00`, ou `null` ;
  `yearOfProduction` peut être `null` quand `dateRelease` est connue.
- **`duration`** est en secondes ; l'outil la rend en minutes.
- **Profil inconnu** : `{"data": {"user": null}}`. **Œuvre inconnue** :
  `{"data": {"product": null}}`.
- **Hôte de l'API** : un `GET` y est refusé (HTTP 400, protection CSRF d'Apollo) ; il n'a
  pas de `robots.txt`.

## `robots.txt` et plan B

Le `robots.txt` de `www.senscritique.com` (lu le 08/12/2026) interdit à tous les robots,
entre autres : `/recherche`, `/*?order=*`, `/*?page=*`, `/*&page=*`, `/*&action=*`,
`/*?filter=*`, `/*?type=*`. Il interdit tout le site à une liste de robots nommés, dont
`httplib`.

Le plan B ne demande donc que des adresses qu'il autorise :
`/<pseudo>/collection`, `…?universe=<id>`, `…?action=<ACTION>` et
`…?action=<ACTION>&universe=<id>`. Conséquence : pas de tri (`?order=`) ni de pages
suivantes (`?page=`) en plan B, d'où ses 18 œuvres.

## Conditions générales d'utilisation du site

Lues le 08/12/2026 (page liée depuis `www.senscritique.com/apropos/cgu`, 11 articles, sans
date affichée). Elles ne parlent ni de robots, ni d'accès automatisé, ni d'API. L'article 8
dit :

> « Tous les droits sont réservés, aussi l'exploitation quelle qu'elle soit de tout ou
> partie de ce Site sur tout support quel qu'il soit est formellement interdite sauf
> autorisation expresse du directeur de la publication de la Société. »

Ce paquet lit, à la demande et pour son propriétaire, une collection que le site publie. Il
ne republie rien. Savoir si cela reste hors de cette « exploitation » n'est pas tranché ici :
c'est à chaque utilisateur d'en juger, et c'est la raison du bandeau du README.

## Limites et points ouverts

- Le comportement de `DONE` pour les séries n'est vu que sur un profil.
- Jeux vidéo : la recherche filtrée sur `game` a été essayée, pas le filtre de collection.
- Un profil privé n'a pas été observé : on suppose qu'il répond comme un profil inconnu.
