"""Client en lecture seule de SensCritique : un profil public, sans authentification.

Plan A : l'API GraphQL du site. Plan B (collection seulement) : la page HTML publique
de la collection, si le plan A échoue. Politesse non réglable : cache en mémoire, au plus
une requête par seconde, délai et taille de réponse bornés, User-Agent qui nomme ce dépôt.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from .requetes import REQUETES

HOTE_API = "apollo.senscritique.com"
HOTE_SITE = "www.senscritique.com"
AGENT = "senscritique-mcp/0.1 (+https://github.com/mgasque/senscritique-mcp)"

INTERVALLE_S = 1.0  # entre deux requêtes
DELAI_S = 15.0  # délai de chaque opération réseau (connexion, envoi, lecture), pas leur somme
TAILLE_MAX = 5_000_000  # octets lus au plus dans une réponse
CACHE_COLLECTION_S = 3600
CACHE_FICHE_S = 24 * 3600
CACHE_ENTREES = 256

PAGE_API = 100  # taille de page maximale utilisée sur l'API
PAGE_HTML = 18  # nombre d'œuvres dans la page HTML de collection
PAGES_SERIES = 50  # pages lues au plus pour filtrer les séries vues

# univers de l'outil -> (identifiant numérique, nom attendu par la variable « universe »)
UNIVERS = {
    "film": (1, "movie"),
    "livre": (2, "book"),
    "jeu": (3, "game"),
    "serie": (4, "tvShow"),
    "bd": (6, "comicBook"),
}
NOMS_UNIVERS = {
    1: "film",
    2: "livre",
    3: "jeu",
    4: "serie",
    5: "saison",
    6: "bd",
    7: "album",
    8: "morceau",
    32: "episode",
}
STATUTS = {"vu": "DONE", "envie": "WISH", "en_cours": "CURRENT"}
NOMS_STATUTS = {
    "DONE": "vu",
    "WISH": "envie",
    "CURRENT": "en_cours",
    "RATING": "note",
    "RECOMMEND": "coup_de_coeur",
}
TRIS = {
    "recent": "LAST_ACTION_DESC",
    "ma_note": "USER_RATING_DESC",
    "note_moyenne": "RATING_DESC",
    "sortie": "DATE_RELEASE_DESC",
    "popularite": "POPULARITY_DESC",
    "titre": "TITLE_ASC",
}

NOTE_SERIES = (
    "Le filtre « vu » du site ne compte pas les séries : "
    "pour les séries vues, demander univers=serie et statut=vu."
)
NOTE_PLAN_B = (
    "API de SensCritique indisponible : réponse tirée de la page HTML publique, "
    f"limitée aux {PAGE_HTML} premières œuvres."
)

journal = logging.getLogger("senscritique_mcp")

# (url, en-têtes, corps ou None) -> (code HTTP, corps de la réponse)
Envoi = Callable[[str, dict[str, str], bytes | None], tuple[int, bytes]]


class SensCritiqueErreur(Exception):
    """Toute erreur du client. Le message ne contient ni pseudo ni contenu de collection."""


class _Indisponible(SensCritiqueErreur):
    """Le plan A n'a pas pu répondre (réseau, HTTP, format) : le plan B peut être essayé."""


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # une redirection devient une erreur HTTP : aucun autre hôte n'est contacté


def _envoi_urllib() -> Envoi:
    ouvreur = urllib.request.build_opener(_SansRedirection)

    def envoyer(url: str, entetes: dict[str, str], corps: bytes | None) -> tuple[int, bytes]:
        requete = urllib.request.Request(url, data=corps, headers=entetes)
        try:
            with ouvreur.open(requete, timeout=DELAI_S) as reponse:
                return reponse.status, reponse.read(TAILLE_MAX + 1)
        except urllib.error.HTTPError as erreur:
            with erreur:
                return erreur.code, b""  # le corps d'une erreur HTTP ne sert pas

    return envoyer


class SensCritique:
    """Lit le profil public `pseudo`. Méthodes bloquantes, utilisables depuis plusieurs fils."""

    def __init__(self, pseudo: str, *, envoi: Envoi | None = None) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", pseudo or ""):
            raise SensCritiqueErreur("Pseudo SensCritique absent ou invalide.")
        self._pseudo = pseudo
        self._envoi = envoi or _envoi_urllib()
        self._verrou = threading.Lock()
        self._prochaine = 0.0
        self._cache: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    # --- les quatre lectures -------------------------------------------------------------

    def collection(
        self,
        univers: str = "tout",
        statut: str = "tout",
        note_min: int | None = None,
        tri: str | None = None,
        limite: int = 20,
        offset: int = 0,
    ) -> dict:
        """Œuvres de la collection : {"total", "oeuvres", "suivant"?, "note"?}."""
        _choix("univers", univers, ("tout", *UNIVERS))
        _choix("statut", statut, ("tout", *STATUTS))
        if tri is not None:
            _choix("tri", tri, tuple(TRIS))
        if not 1 <= limite <= PAGE_API or offset < 0:
            raise SensCritiqueErreur(f"limite doit être entre 1 et {PAGE_API}, offset positif.")

        if note_min is not None:
            if statut not in ("tout", "vu") or tri not in (None, "ma_note"):
                raise SensCritiqueErreur(
                    "note_min ne se combine qu'avec statut=vu ou tout, et tri=ma_note."
                )
            # Triée par note décroissante, la page se coupe à la première note trop basse.
            page = self._page(univers, "RATING", TRIS["ma_note"], limite, offset)
            oeuvres = [o for o in page["oeuvres"] if o.get("ma_note", 0) >= note_min]
            reponse: dict = {"oeuvres": oeuvres}
            fin = offset + len(oeuvres)
            if oeuvres and len(oeuvres) == len(page["oeuvres"]) and fin < page["total"]:
                reponse["suivant"] = fin
            return reponse

        ordre = TRIS[tri or "recent"]
        if univers == "serie" and statut == "vu":
            # Le filtre DONE du site ne renvoie aucune série : on lit tout et on filtre.
            series: dict[int | None, dict] = {}
            for _ in range(PAGES_SERIES):
                page = self._page(univers, None, ordre, PAGE_API, len(series))
                connues = len(series)
                series.update((o.get("id"), o) for o in page["oeuvres"])
                if len(series) == connues or len(series) >= page["total"]:
                    break  # rien de neuf dans la page, ou tout est lu
            else:
                raise SensCritiqueErreur(
                    f"Plus de {PAGES_SERIES * PAGE_API} séries annoncées : lecture abandonnée."
                )
            vues = [o for o in series.values() if o.get("statut") == "vu"]
            return _reponse(vues[offset : offset + limite], offset, len(vues))

        page = self._page(univers, STATUTS.get(statut), ordre, limite, offset)
        note_series = NOTE_SERIES if statut == "vu" and univers == "tout" else None
        return _reponse(page["oeuvres"], offset, page["total"], page.get("note"), note_series)

    def stats(self) -> dict:
        """Comptes par univers et par statut, répartition des notes de 1 à 10."""
        try:
            donnees = self._api("UserStats", {"username": self._pseudo}, CACHE_COLLECTION_S)
            page = _lire(_stats, donnees)
        except _Indisponible as echec:
            journal.warning("SensCritique : plan A en échec (%s), essai du plan B", echec)
            page = self._page_html("tout", None)
            page["note"] += " Répartition des notes indisponible."
        return {
            "total": page["total"],
            "par_univers": page["par_univers"],
            "par_statut": page["par_statut"],
            **({"notes": page["notes"]} if "notes" in page else {}),
            "note": " ".join(n for n in (NOTE_SERIES, page.get("note")) if n),
        }

    def fiche(self, id: int) -> dict:
        """Détail d'une œuvre et rapport du profil à elle (`mon_rapport`, absent si aucun)."""
        variables = {"id": id, "username": self._pseudo}
        return _lire(_fiche, self._api("Product", variables, CACHE_FICHE_S), id)

    def chercher(self, texte: str, univers: str = "tout") -> dict:
        """Recherche dans le catalogue : {"total", "oeuvres"} (10 premières)."""
        _choix("univers", univers, ("tout", *UNIVERS))
        texte = texte.strip()
        if not 0 < len(texte) <= 200:
            raise SensCritiqueErreur("Texte de recherche vide ou de plus de 200 caractères.")
        variables = {
            "query": texte,
            "limit": 10,
            "offset": 0,
            "sortBy": "RELEVANCE",
            "filters": []
            if univers == "tout"
            else [{"identifier": "universe", "termValues": [UNIVERS[univers][1]]}],
        }
        return _lire(_recherche, self._api("SearchProductExplorer", variables, CACHE_COLLECTION_S))

    # --- accès ---------------------------------------------------------------------------

    def _page(self, univers: str, action: str | None, ordre: str, limite: int, offset: int) -> dict:
        variables = {
            "username": self._pseudo,
            "universe": UNIVERS[univers][1] if univers != "tout" else None,
            "action": action,
            "order": ordre,
            "limit": limite,
            "offset": offset,
        }
        try:
            donnees = self._api("UserCollection", variables, CACHE_COLLECTION_S)
            return _lire(lambda: _collection(_utilisateur(donnees["user"])["collection"]))
        except _Indisponible as echec:
            journal.warning("SensCritique : plan A en échec (%s), essai du plan B", echec)
            if offset or ordre != TRIS["recent"] or action == "RATING":
                raise SensCritiqueErreur(
                    f"{echec} La page HTML de secours ne donne que les {PAGE_HTML} premières "
                    "œuvres : réessayer sans tri, sans note_min et sans offset "
                    "(et, pour les séries, sans statut=vu)."
                ) from None
            page = self._page_html(univers, action)
            page["oeuvres"] = page["oeuvres"][:limite]
            return page

    def _api(self, operation: str, variables: dict, duree: float) -> dict:
        def charger() -> dict:
            corps = json.dumps(
                {"operationName": operation, "query": REQUETES[operation], "variables": variables}
            ).encode()
            entetes = {"content-type": "application/json"}
            reponse = _lire(json.loads, self._requete(f"https://{HOTE_API}/", entetes, corps))
            if not isinstance(reponse, dict) or reponse.get("errors") or "data" not in reponse:
                raise _Indisponible(
                    "L'API de SensCritique a refusé la requête : son format a pu changer."
                )
            return reponse["data"] or {}

        return self._en_cache(operation + json.dumps(variables, sort_keys=True), duree, charger)

    def _page_html(self, univers: str, action: str | None) -> dict:
        # Seules formes d'URL de collection que robots.txt autorise (docs/api-senscritique.md).
        parametres = [f"action={action}"] if action else []
        if univers != "tout":
            parametres.append(f"universe={UNIVERS[univers][0]}")
        url = f"https://{HOTE_SITE}/{self._pseudo}/collection"
        if parametres:
            url += "?" + "&".join(parametres)

        def charger() -> str:
            return self._requete(url, {"accept": "text/html"}, None).decode("utf-8", "replace")

        page = _lire(_collection_html, self._en_cache(url, CACHE_COLLECTION_S, charger))
        page["note"] = NOTE_PLAN_B
        return page

    def _requete(self, url: str, entetes: dict[str, str], corps: bytes | None) -> bytes:
        attente = self._prochaine - time.monotonic()
        if attente > 0:
            time.sleep(attente)
        self._prochaine = time.monotonic() + INTERVALLE_S
        try:
            code, brut = self._envoi(url, {"user-agent": AGENT, **entetes}, corps)
        # OSError : réseau, DNS, TLS, délai dépassé. HTTPException : réponse coupée ou
        # illisible (IncompleteRead, BadStatusLine…), que urllib laisse passer telle quelle.
        except (OSError, http.client.HTTPException) as erreur:
            # « from None » : l'exception d'origine peut contenir l'URL, donc le pseudo.
            raise _Indisponible(
                f"SensCritique est injoignable ({type(erreur).__name__})."
            ) from None
        if code != 200:
            raise _Indisponible(f"SensCritique a répondu HTTP {code}.")
        if len(brut) > TAILLE_MAX:
            raise _Indisponible("Réponse de SensCritique trop volumineuse.")
        return brut

    def _en_cache(self, cle: str, duree: float, charger: Callable[[], Any]) -> Any:
        with self._verrou:  # sérialise aussi les requêtes : une seule à la fois
            entree = self._cache.get(cle)
            if entree and entree[0] > time.monotonic():
                return entree[1]
            valeur = charger()
            self._cache[cle] = (time.monotonic() + duree, valeur)
            self._cache.move_to_end(cle)
            while len(self._cache) > CACHE_ENTREES:
                self._cache.popitem(last=False)
            return valeur


# --- lecture des réponses : toute forme inattendue devient une erreur du client --------------


def _choix(nom: str, valeur: str, permis: tuple[str, ...]) -> None:
    if valeur not in permis:
        raise SensCritiqueErreur(f"{nom} invalide : choisir parmi {', '.join(permis)}.")


def _lire(lecture: Callable[..., Any], *arguments: Any) -> Any:
    """Seul passage vers le contenu d'une réponse : quoi qu'elle contienne, une erreur du client."""
    try:
        return lecture(*arguments)
    except SensCritiqueErreur:
        raise
    except Exception as erreur:
        # Ni cause ni détail : l'exception d'origine peut citer une valeur de la réponse.
        raise _Indisponible(
            f"Réponse de SensCritique au format inattendu ({type(erreur).__name__})."
        ) from None


def _entier(valeur: Any) -> int:
    if type(valeur) is not int:
        raise TypeError
    return valeur


def _utilisateur(utilisateur: dict | None) -> dict:
    if utilisateur is None:
        raise SensCritiqueErreur("Profil SensCritique introuvable ou non public.")
    return utilisateur


def _oeuvre(p: dict) -> dict:
    annee = p["yearOfProduction"] or int((p["dateRelease"] or "0")[:4])
    return _compact(
        {
            "id": _entier(p["id"]),
            "titre": p["title"],
            "titre_original": p["originalTitle"] if p["originalTitle"] != p["title"] else None,
            "annee": annee or None,
            "univers": NOMS_UNIVERS.get(p["universe"], f"univers {p['universe']}"),
            "note_moyenne": p["rating"],
            # Un chemin du site, rien d'autre : « @autre.hote/… » mènerait ailleurs.
            "url": f"https://{HOTE_SITE}{p['url']}" if str(p["url"]).startswith("/") else None,
        }
    )


def _rapport(infos: dict | None) -> dict:
    if not infos:
        return {}
    if infos["isCurrent"]:
        statut = "en_cours"
    elif infos["isDone"]:
        statut = "vu"
    else:
        statut = "envie" if infos["isWished"] else None
    note = _entier(infos["rating"] or 0)
    return _compact({"ma_note": note, "statut": statut, "date": (infos["dateDone"] or "")[:10]})


def _collection(c: dict) -> dict:
    facettes = c["filters"]
    return {
        "total": _entier(c["total"]),
        "par_univers": {
            NOMS_UNIVERS.get(int(f["value"]), f"univers {f['value']}"): f["count"]
            for f in facettes["universe"] or []
        },
        "par_statut": {
            NOMS_STATUTS[f["value"]]: f["count"]
            for f in facettes["action"] or []
            if f["value"] in NOMS_STATUTS
        },
        "oeuvres": [{**_oeuvre(p), **_rapport(p["otherUserInfos"])} for p in c["products"] or []],
    }


def _stats(donnees: dict) -> dict:
    utilisateur = _utilisateur(donnees["user"])
    page = _collection({**utilisateur["collection"], "products": []})
    notes = utilisateur["ratingsStats"]
    page["notes"] = {str(n): notes[f"rating{n}"] for n in range(1, 11)}
    return page


def _recherche(donnees: dict) -> dict:
    resultat = donnees["searchProductExplorer"]
    return {"total": _entier(resultat["total"]), "oeuvres": [_oeuvre(p) for p in resultat["items"]]}


def _fiche(donnees: dict, id: int) -> dict:
    p = donnees["product"]
    if p is None:
        raise SensCritiqueErreur(f"Aucune œuvre SensCritique n'a l'id {id}.")
    personnes = [
        personne["name"]
        for role in ("directors", "authors", "creators", "developers", "artists", "pencillers")
        for personne in p[role] or []
    ]
    fiche = {
        **_oeuvre(p),
        **_compact(
            {
                "sous_titre": p["subtitle"],
                "categorie": p["category"],
                "genres": [g["label"] for g in p["genresInfos"] or []],
                "pays": [c["name"] for c in p["countries"] or []],
                "par": list(dict.fromkeys(personnes)),
                "duree_min": (p["duration"] or 0) // 60,  # le site compte en secondes
                "saisons": p["numberOfSeasons"],
                "nombre_de_notes": p["stats"]["ratingCount"],
                "synopsis": p["synopsis"],
            }
        ),
    }
    rapport = _rapport(p["otherUserInfos"])
    if rapport:
        rapport.update(_compact({"episodes_vus": p["otherUserInfos"]["numberEpisodeDone"]}))
        fiche["mon_rapport"] = rapport
    return fiche


def _collection_html(html: str) -> dict:
    """Extrait la collection du cache Apollo que la page publique embarque."""
    bloc = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    etat = json.loads(bloc.group(1))["props"]["pageProps"]["__APOLLO_STATE__"]

    def suivre(valeur: Any) -> Any:
        return etat[valeur["__ref"]] if isinstance(valeur, dict) and "__ref" in valeur else valeur

    def un(objet: dict, prefixe: str) -> Any:
        (cle,) = [c for c in objet if c.startswith(prefixe)]
        return suivre(objet[cle])

    collection = un(_utilisateur(un(etat["ROOT_QUERY"], "user(")), "collection")
    produits = [suivre(ref) for ref in collection["products"] or []]
    return _collection(
        {
            **collection,
            "products": [{**p, "otherUserInfos": un(p, "otherUserInfos(")} for p in produits],
        }
    )


def _reponse(oeuvres: list[dict], offset: int, total: int, *notes: str | None) -> dict:
    reponse: dict = {"total": total, "oeuvres": oeuvres}
    if oeuvres and offset + len(oeuvres) < total and NOTE_PLAN_B not in notes:
        reponse["suivant"] = offset + len(oeuvres)  # offset de la page suivante
    if any(notes):
        reponse["note"] = " ".join(n for n in notes if n)
    return reponse


def _compact(objet: dict) -> dict:
    return {cle: valeur for cle, valeur in objet.items() if valeur not in (None, "", [], 0)}
