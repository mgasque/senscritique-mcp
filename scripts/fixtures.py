"""Fabrique les fixtures de test à partir de vraies réponses de SensCritique.

    SENSCRITIQUE_PSEUDO=<pseudo> python -m scripts.fixtures enregistrer <dossier hors dépôt>
    python -m scripts.fixtures anonymiser <dossier hors dépôt>

À lancer depuis la racine du dépôt : le profil fictif est celui de tests/conftest.py.

« enregistrer » interroge le site (une requête par seconde, environ 25 requêtes) et garde
les réponses brutes dans le dossier, avec `interdits.txt` : les valeurs du profil qui ne
doivent jamais entrer dans le dépôt. Ce dossier reste hors du dépôt.

« anonymiser » écrit tests/fixtures/. Rien du profil n'y survit : les réponses gardent leur
forme exacte (mêmes champs, vérifié), mais les œuvres viennent d'une recherche générique
dans le catalogue public, et rapports, dates, notes et comptes sont inventés.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from senscritique_mcp import SensCritique, client
from tests.conftest import FIXTURES, ID_PROFIL, PSEUDO

MOTS = ["nuit", "océan", "montagne", "hiver", "jardin"]  # recherches génériques candidates

# Valeurs inventées, communes à toutes les fixtures.
PAR_UNIVERS = {"1": 120, "2": 60, "3": 10, "4": 35, "6": 15}
PAR_STATUT = {"CURRENT": 3, "RECOMMEND": 5, "SHOPPING_LIST": 0, "WISH": 30, "DONE": 150}
PAR_STATUT["RATING"] = 90
NOTES = {1: 0, 2: 1, 3: 2, 4: 3, 5: 6, 6: 12, 7: 24, 8: 26, 9: 12, 10: 4}

VU_NOTE = {"isDone": True, "rating": 8, "dateDone": "2024-03-09T00:00:00.000Z"}
VU = {"isDone": True}
ENVIE = {"isWished": True}
EN_COURS = {"isCurrent": True}


# --- enregistrer -----------------------------------------------------------------------------


def enregistrer(dossier: Path) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    pseudo = os.environ["SENSCRITIQUE_PSEUDO"]
    envoi = client._envoi_urllib()
    nom = ""

    def envoyer(url: str, entetes: dict, corps: bytes | None) -> tuple[int, bytes]:
        code, brut = envoi(url, entetes, corps)
        (dossier / (nom + (".json" if corps else ".html"))).write_bytes(brut)
        return code, brut

    sc = SensCritique(pseudo, envoi=envoyer)

    def garder(nouveau_nom: str, lecture, *arguments):
        nonlocal nom
        nom = nouveau_nom
        return lecture(*arguments)

    recent = client.TRIS["recent"]
    urls: set[str] = set()
    page, lues = None, 0
    while page is None or lues < page["total"]:
        page = garder(f"tout_{lues}", sc._page, "tout", None, recent, client.PAGE_API, lues)
        if not page["oeuvres"]:
            break
        urls |= {o["url"] for o in page["oeuvres"]}
        lues += len(page["oeuvres"])

    suivie = garder("collection", sc.collection)["oeuvres"][0]["id"]
    garder("collection_livre_envie", sc.collection, "livre", "envie")
    garder("collection_notes", sc.collection, "tout", "tout", 1)
    garder("series_0", sc._page, "serie", None, recent, 3, 0)
    garder("series_1", sc._page, "serie", None, recent, 3, 3)
    garder("stats", sc.stats)
    garder("fiche_suivie", sc.fiche, suivie)
    for mot in MOTS:
        resultats = garder("recherche", sc.chercher, mot)["oeuvres"]
        if not {o["url"] for o in resultats} & urls:
            (dossier / "recherche.mot").write_text(mot)
            garder("fiche", sc.fiche, resultats[0]["id"])
            break
    else:
        sys.exit("Aucune recherche candidate n'est disjointe de la collection : ajouter des mots.")
    for univers, (_, nom_api) in client.UNIVERS.items():
        variables = {
            "query": mot,
            "limit": 40,
            "offset": 0,
            "sortBy": "RELEVANCE",
            "filters": [{"identifier": "universe", "termValues": [nom_api]}],
        }
        garder(f"catalogue_{univers}", sc._api, "SearchProductExplorer", variables, 0)
    garder("page", sc._page_html, "tout", None)
    garder("page_livre_envie", sc._page_html, "livre", "WISH")

    interdits = _interdits(dossier, pseudo)
    (dossier / "interdits.txt").write_text("\n".join(sorted(interdits)) + "\n")
    print("réponses gardées :", len([*dossier.glob("*.json"), *dossier.glob("*.html")]))
    print("valeurs interdites :", len(interdits))


def _oeuvres_reelles(dossier: Path) -> set[str]:
    return {
        p["url"]
        for fichier in dossier.glob("tout_*.json")
        for p in json.loads(fichier.read_text())["data"]["user"]["collection"]["products"]
    }


def _interdits(dossier: Path, pseudo: str) -> set[str]:
    """Ce qui ne doit jamais être publié : identité du profil et adresses de ses œuvres."""
    etat = _etat((dossier / "page.html").read_text())
    profil = next(v for c, v in etat.items() if c.startswith("User:"))
    rapports = [v for c, v in etat.items() if c.startswith("ProductUserInfos:")]
    interdits = {pseudo, str(profil["id"]), *(str(r["id"]) for r in rapports)}
    interdits |= _oeuvres_reelles(dossier)
    for valeur in _feuilles({c: v for c, v in profil.items() if not c.startswith("collection")}):
        if isinstance(valeur, str) and "/missing/" not in valeur:  # image par défaut du site
            interdits.add(valeur)
            interdits.add(valeur.rsplit("/", 1)[-1])
    return {i for i in interdits if len(i) > 3}


# --- anonymiser ------------------------------------------------------------------------------


def anonymiser(dossier: Path) -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    reelles = _oeuvres_reelles(dossier)
    donneurs = {}
    for univers, (numero, _) in client.UNIVERS.items():
        brut = json.loads((dossier / f"catalogue_{univers}.json").read_text())
        items = brut["data"]["searchProductExplorer"]["items"]
        donneurs[numero] = [p for p in items if p["url"] not in reelles]
    curseurs = dict.fromkeys(donneurs, 0)

    def oeuvre(numero: int) -> dict:
        curseurs[numero] += 1
        return dict(donneurs[numero][curseurs[numero] - 1])

    def collection(nom: str, univers: list[int], rapports: list[dict], total: int) -> dict:
        """`total` inventé ; au plus `total` œuvres gardées (le nombre réel ne se publie pas)."""
        brut = json.loads((dossier / f"{nom}.json").read_text())
        c = json.loads(json.dumps(brut))["data"]["user"]["collection"]
        modele = c["products"][0]["otherUserInfos"]
        c["products"] = [
            {
                **oeuvre(univers[i % len(univers)]),
                "otherUserInfos": {
                    **dict.fromkeys(modele, None),
                    "isCurrent": False,
                    "isDone": False,
                    "isWished": False,
                    **rapports[i % len(rapports)],
                },
            }
            for i in range(min(len(c["products"]), total))
        ]
        c["total"] = total
        c["filters"]["universe"] = [{"count": n, "value": v} for v, n in PAR_UNIVERS.items()]
        c["filters"]["action"] = [{"count": n, "value": v} for v, n in PAR_STATUT.items()]
        anonyme = {"data": {"user": {"collection": c}}}
        _meme_forme(brut, anonyme, nom)
        _ecrire(f"{nom}.json", json.dumps(anonyme, ensure_ascii=False, indent=1))
        return c

    melange = [VU_NOTE, ENVIE, VU, EN_COURS, {**VU_NOTE, "rating": 6, "dateDone": None}]
    defaut = collection("collection", [1, 4, 2, 6, 3], melange, sum(PAR_UNIVERS.values()))
    envies = collection("collection_livre_envie", [2], [ENVIE], 5)
    notes = [10, 10, 9, 9, 9, 8, 8, 8, 8, 8, 7, 7, 7, 7, 7, 6, 6, 6, 5, 5]
    collection("collection_notes", [2, 6, 1, 4], [{**VU_NOTE, "rating": n} for n in notes], 90)
    collection("series_0", [4], [VU, ENVIE, {**VU_NOTE, "rating": 7}], 6)
    collection("series_1", [4], [EN_COURS, VU, VU], 6)

    brut = json.loads((dossier / "stats.json").read_text())
    stats = json.loads(json.dumps(brut))
    utilisateur = stats["data"]["user"]
    utilisateur["collection"]["total"] = sum(PAR_UNIVERS.values())
    utilisateur["collection"]["filters"] = defaut["filters"]
    utilisateur["ratingsStats"] = {f"rating{n}": c for n, c in NOTES.items()}
    _meme_forme(brut, stats, "stats")
    _ecrire("stats.json", json.dumps(stats, ensure_ascii=False, indent=1))

    # Catalogue public : gardé tel quel, sauf le synopsis (texte du site, non republié).
    _ecrire("recherche.json", (dossier / "recherche.json").read_text())
    fiche = json.loads((dossier / "fiche.json").read_text())
    fiche["data"]["product"]["synopsis"] = "Synopsis fictif, pour les tests."
    _ecrire("fiche.json", json.dumps(fiche, ensure_ascii=False, indent=1))
    brut = json.loads((dossier / "fiche_suivie.json").read_text())
    suivie = json.loads(json.dumps(fiche))
    suivie["data"]["product"]["otherUserInfos"] = {
        **dict.fromkeys(brut["data"]["product"]["otherUserInfos"], None),
        "isCurrent": False,
        "isWished": False,
        "numberEpisodeDone": 0,
        **VU_NOTE,
    }
    _meme_forme(brut, suivie, "fiche_suivie")
    _ecrire("fiche_suivie.json", json.dumps(suivie, ensure_ascii=False, indent=1))

    _page(dossier, "page", defaut)
    _page(dossier, "page_livre_envie", envies)
    print("fixtures écrites dans", FIXTURES.relative_to(FIXTURES.parent.parent))


def _page(dossier: Path, nom: str, collection: dict) -> None:
    """Page HTML réduite à son bloc __NEXT_DATA__, lui-même réduit aux entités lues."""
    etat = _etat((dossier / f"{nom}.html").read_text())
    racine = etat["ROOT_QUERY"]
    (cle_profil,) = [c for c in racine if c.startswith("user(")]
    profil = etat[racine[cle_profil]["__ref"]]
    (cle_collection,) = [c for c in profil if c.startswith("collection")]
    reelle = profil[cle_collection]
    produit = etat[reelle["products"][0]["__ref"]]
    (cle_rapport,) = [c for c in produit if c.startswith("otherUserInfos(")]
    rapport = etat[produit[cle_rapport]["__ref"]]
    manquants = {"total", "filters", "products"} - set(reelle)
    manquants |= set(collection["products"][0]) - {"otherUserInfos"} - set(produit)
    manquants |= set(collection["products"][0]["otherUserInfos"]) - set(rapport)
    if manquants:
        sys.exit(f"{nom} : la page réelle n'a plus les champs {sorted(manquants)}")

    def fictif(cle: str) -> str:
        return re.sub(r'"username":"[^"]*"', f'"username":"{PSEUDO}"', cle)

    oeuvres = collection["products"][: len(reelle["products"])]
    anonyme: dict = {
        "ROOT_QUERY": {
            "__typename": "Query",
            fictif(cle_profil): {"__ref": f"User:{ID_PROFIL}"},
        },
        f"User:{ID_PROFIL}": {
            "__typename": "User",
            "id": ID_PROFIL,
            "username": PSEUDO,
            fictif(cle_collection): {
                "__typename": reelle["__typename"],
                "total": collection["total"],
                "filters": collection["filters"],
                "products": [{"__ref": f"Product:{p['id']}"} for p in oeuvres],
            },
        },
    }
    for rang, p in enumerate(oeuvres):
        anonyme[f"Product:{p['id']}"] = {
            "__typename": "Product",
            **{c: v for c, v in p.items() if c != "otherUserInfos"},
            fictif(cle_rapport): {"__ref": f"ProductUserInfos:{900000 + rang}"},
        }
        anonyme[f"ProductUserInfos:{900000 + rang}"] = {
            "__typename": "ProductUserInfos",
            "id": 900000 + rang,
            "productId": p["id"],
            "userId": ID_PROFIL,
            **p["otherUserInfos"],
        }
    donnees = {
        "props": {"pageProps": {"__APOLLO_STATE__": anonyme}},
        "page": "/[username]/collection",
    }
    bloc = json.dumps(donnees, ensure_ascii=False, indent=1).replace("</", "<\\/")
    _ecrire(
        f"{nom}.html",
        "<!DOCTYPE html><html><body>\n"
        f'<script id="__NEXT_DATA__" type="application/json">{bloc}</script>\n'
        "</body></html>\n",
    )


def _etat(html: str) -> dict:
    bloc = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(bloc.group(1))["props"]["pageProps"]["__APOLLO_STATE__"]


def _feuilles(objet):
    if isinstance(objet, dict):
        for cle, valeur in objet.items():
            if cle != "__typename":
                yield from _feuilles(valeur)
    elif isinstance(objet, list):
        for valeur in objet:
            yield from _feuilles(valeur)
    else:
        yield objet


def _formes_egales(a, b) -> bool:
    """Mêmes champs à tous les niveaux ; seules les valeurs et la longueur des listes changent."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_formes_egales(a[c], b[c]) for c in a)
    if isinstance(a, list) and isinstance(b, list):
        return not a or not b or _formes_egales(a[0], b[0])
    feuilles = not isinstance(a, dict | list) and not isinstance(b, dict | list)
    return feuilles or a is None or b is None  # un champ nul peut être un objet ailleurs


def _meme_forme(brut: dict, anonyme: dict, nom: str) -> None:
    if not _formes_egales(brut, anonyme):
        sys.exit(f"{nom} : la fixture anonymisée n'a pas la forme de la réponse réelle")


def _ecrire(nom: str, texte: str) -> None:
    (FIXTURES / nom).write_text(texte if texte.endswith("\n") else texte + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("enregistrer", "anonymiser"):
        sys.exit(__doc__)
    {"enregistrer": enregistrer, "anonymiser": anonymiser}[sys.argv[1]](Path(sys.argv[2]))
