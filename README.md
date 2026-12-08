# senscritique-mcp

> **Non officiel, non affilié à SensCritique. Usage personnel, respectez les conditions d'utilisation du site.**

Serveur MCP en lecture seule : il lit la collection **publique** d'un profil SensCritique
(films, séries, livres, BD, jeux) pour qu'un agent s'en serve, par exemple pour recommander
quoi lire ou regarder. Aucune authentification, aucune écriture.

## Outils

| Outil | Arguments | Renvoie |
| --- | --- | --- |
| `ma_collection` | `univers` (tout, film, serie, livre, bd, jeu), `statut` (tout, vu, envie, en_cours), `note_min` (1 à 10), `tri` (recent, ma_note, note_moyenne, sortie, popularite, titre), `limite` (20 ; 1 à 100), `offset` | `total`, `oeuvres` (id, titre, titre_original, annee, univers, ma_note, note_moyenne, statut, date, url), `suivant` |
| `chercher_oeuvre` | `texte` (200 caractères au plus), `univers` | `total` et les 10 premières `oeuvres` du catalogue |
| `fiche_oeuvre` | `id` | détail de l'œuvre (genres, pays, auteurs, synopsis…) et `mon_rapport` si elle est dans la collection |
| `mes_stats` | aucun | `total`, `par_univers`, `par_statut`, `notes` (nombre d'œuvres par note de 1 à 10) |

Les sorties sont compactes : un champ vide est omis, `titre_original` aussi quand il répète
`titre`. Une `url` commence toujours par `https://www.senscritique.com/`. Une `note` en
clair accompagne une réponse partielle ou un piège connu (voir
[Limites connues](#limites-connues)).

## Installation

Python 3.11 ou plus récent.

```sh
pip install "git+https://github.com/mgasque/senscritique-mcp@<sha>"
```

Le paquet importable s'appelle `senscritique_mcp`. Sa seule dépendance est
`fastmcp>=4.1.1,<5` ; les requêtes HTTP passent par la bibliothèque standard.

## Configuration

Une seule variable d'environnement, lue par le serveur autonome et par lui seul :

| Variable | Rôle |
| --- | --- |
| `SENSCRITIQUE_PSEUDO` | pseudo du profil à lire (celui de l'adresse `senscritique.com/<pseudo>`). Le profil doit être public. |

## Brancher dans un client MCP

Le serveur autonome parle MCP sur l'entrée et la sortie standard (stdio) :

```json
{
  "mcpServers": {
    "senscritique": {
      "command": "senscritique-mcp",
      "env": { "SENSCRITIQUE_PSEUDO": "votre-pseudo" }
    }
  }
}
```

`python -m senscritique_mcp` fait la même chose que la commande `senscritique-mcp`.

## Embarquer dans un autre serveur

Le paquet sépare le client (`SensCritique`) des outils MCP. Un autre serveur FastMCP, avec
sa propre authentification, enregistre les 4 outils sans recopier ni leurs signatures ni
leurs descriptions, et fait passer chaque appel par une fonction à lui :

```python
import json

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from senscritique_mcp import SensCritique, SensCritiqueErreur, enregistrer_outils

serveur = FastMCP("mon serveur")  # votre serveur, votre authentification
client = SensCritique("votre-pseudo")  # un client par profil ; aucun appel réseau ici


async def passage(nom, appel):
    verifier_l_acces(nom)  # lever ici empêche toute requête vers SensCritique
    try:
        resultat = await appel()  # exécute l'outil
    except SensCritiqueErreur as erreur:
        raise ToolError(str(erreur)) from None
    journaliser(nom, len(json.dumps(resultat)))
    return resultat  # ce que reçoit l'agent


enregistrer_outils(serveur, client, passage=passage)
```

Le contrat, point par point :

1. **Enregistrement et passage.** `enregistrer_outils(serveur, client, *, passage=None)`
   ajoute `ma_collection`, `chercher_oeuvre`, `fiche_oeuvre` et `mes_stats` à `serveur`.
   `passage` est une fonction `async def passage(nom: str, appel) -> dict`, appelée une fois
   par appel d'outil, dans la coroutine de l'outil, après la validation des arguments par
   FastMCP. `nom` est le nom de l'outil ; `await appel()` exécute l'outil et renvoie son
   résultat, un `dict` sérialisable en JSON. Ce que `passage` renvoie part à l'agent, ce
   qu'il lève devient l'erreur de l'outil. Sans `passage`, l'outil s'exécute directement.
   Les arguments de l'appel ne sont pas transmis à `passage`.
2. **Import sans effet de bord.** Importer `senscritique_mcp` ne crée pas de serveur, ne lit
   pas l'environnement, n'appelle pas le réseau et ne charge pas `fastmcp`.
   `senscritique_mcp.serveur` (le serveur autonome) charge `fastmcp`, rien de plus.
3. **Disque.** Aucune écriture. Le cache est en mémoire, propre à chaque client
   (256 entrées au plus), perdu au redémarrage.
4. **Réseau.** Deux hôtes, en HTTPS, sans suivre de redirection :
   `apollo.senscritique.com` (API GraphQL, POST) et `www.senscritique.com` (page publique
   de la collection, GET, seulement si l'API échoue). Aucun outil ne prend d'URL en
   argument. Ni mot de passe, ni cookie, ni jeton : seuls le profil public configuré et le
   catalogue public sont lus. `urllib` suit les variables de proxy habituelles
   (`HTTPS_PROXY`…), lues à la création du client. Une réponse n'est lue que jusqu'à 5 Mo.
5. **Journaux et erreurs.** Le journal `senscritique_mcp` (module `logging`) n'écrit qu'un
   avertissement quand l'API échoue et que la page HTML prend le relais. Ni ce journal ni
   les messages d'erreur ne contiennent le pseudo, le contenu de la collection, ni aucune
   autre valeur tirée d'une réponse du site, hors son code HTTP.
6. **Exceptions.** Le client et les outils ne lèvent qu'un type, `SensCritiqueErreur`, quoi
   que réponde le site ; son message est fait pour être lu par un agent. À l'appelant de le
   convertir (plus haut, en `ToolError`). Un argument refusé par FastMCP (univers inconnu…)
   échoue avant `passage`.

Pour vos propres outils, le client s'utilise seul. Ses méthodes sont bloquantes et sûres
entre fils ; depuis du code asynchrone, `await asyncio.to_thread(client.fiche, 36054485)`.

```python
client.collection(univers="livre", statut="envie", note_min=None, tri=None, limite=20, offset=0)
client.chercher("nuit", univers="tout")
client.fiche(36054485)
client.stats()
```

Elles renvoient les mêmes `dict` que les outils.

## Politesse envers le site

Elle n'est pas réglable : cache en mémoire (collection, statistiques et recherche 1 heure,
fiches 24 heures), au plus une requête par seconde et une seule à la fois par client,
User-Agent `senscritique-mcp/0.1 (+https://github.com/mgasque/senscritique-mcp)`.

Le délai de 15 secondes vaut pour chaque opération réseau (connexion, envoi, chaque lecture),
pas pour la requête entière : un site qui répond au compte-gouttes peut la faire durer plus
longtemps, jusqu'aux 5 Mo au-delà desquels la réponse est refusée.

## Limites connues

- **API interne, non documentée.** SensCritique peut la changer sans prévenir. Une réponse
  de forme inattendue donne une erreur claire, jamais de données inventées.
- **Repli partiel.** Si l'API échoue, `ma_collection` et `mes_stats` lisent la page HTML
  publique de la collection : les 18 premières œuvres seulement, sans tri, sans `offset`,
  sans `note_min`, sans répartition des notes. `chercher_oeuvre` et `fiche_oeuvre` n'ont pas
  de repli.
- **Séries vues.** Le filtre « vu » du site ne compte pas les séries. `ma_collection` avec
  `univers=serie` et `statut=vu` les filtre lui-même, en lisant toutes les séries de la
  collection (une requête pour 100 séries, 50 requêtes au plus : au-delà de 5 000 séries,
  une erreur). Sans univers, `statut=vu` ne renvoie pas les
  séries et `mes_stats` ne les compte pas dans `vu` ; une `note` le rappelle.
- **`note_min`** trie toujours par note décroissante et ne donne pas de `total`.
- **Un seul profil par serveur**, public. Les outils ne prennent pas de pseudo en argument.
- **Musique** : les albums et morceaux apparaissent s'ils sont dans la collection, mais ne
  se filtrent pas par univers.

Détails, requêtes GraphQL et valeurs découvertes : [docs/api-senscritique.md](docs/api-senscritique.md).

## Développement

```sh
pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest
```

La CI lance ces contrôles avec Python 3.11 et 3.13, sur fastmcp 4.1.1 et sur la dernière 4.x.
Les tests ne touchent pas au réseau : ils rejouent des fixtures (`tests/fixtures/`)
fabriquées par `scripts/fixtures.py` à partir de vraies réponses, puis vidées de tout ce
qui vient du profil enregistré ([docs/fixtures.md](docs/fixtures.md)).

Documentation lue pour écrire ce paquet : FastMCP, <https://gofastmcp.com> (pages
« Tools » et « Middleware », lues le 08/12/2026, version 4.2.7 du 04/12/2026) ; Python,
<https://docs.python.org/3/library/> (`urllib.request`, `socket`, `http.client`, doc 3.15.2
lue le 08/12/2026) pour la portée du délai.

## Licence

[MIT](LICENSE).
