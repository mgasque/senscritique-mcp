import contextlib
import copy
import http.client
import http.server
import itertools
import json
import logging
import re
import subprocess
import sys
import threading

import pytest

from senscritique_mcp import SensCritique, SensCritiqueErreur, client

from .conftest import FIXTURES, PSEUDO

PAGE = f"https://www.senscritique.com/{PSEUDO}/collection"


class Horloge:
    def __init__(self) -> None:
        self.maintenant = 1000.0
        self.siestes: list[float] = []

    def monotonic(self) -> float:
        return self.maintenant

    def sleep(self, duree: float) -> None:
        self.siestes.append(duree)
        self.maintenant += duree


# --- collection ------------------------------------------------------------------------------


def test_collection_par_defaut(site, sc):
    site.api("UserCollection", "collection.json")

    reponse = sc.collection()

    assert site.appels == [
        (
            "UserCollection",
            {
                "username": PSEUDO,
                "universe": None,
                "action": None,
                "order": "LAST_ACTION_DESC",
                "limit": 20,
                "offset": 0,
            },
        )
    ]
    assert reponse["total"] == 240
    assert reponse["suivant"] == 20
    assert "note" not in reponse
    assert len(reponse["oeuvres"]) == 20
    assert reponse["oeuvres"][0] == {  # champs vides omis : ni titre original ni note moyenne
        "id": 10584158,
        "titre": "Nuit",
        "annee": 2008,
        "univers": "film",
        "url": "https://www.senscritique.com/film/nuit/10584158",
        "ma_note": 8,
        "statut": "vu",
        "date": "2024-03-09",
    }
    serie, livre, bd, jeu = reponse["oeuvres"][1:5]
    assert (serie["univers"], serie["statut"], serie["annee"]) == ("serie", "envie", 2023)
    assert (livre["univers"], livre["statut"], livre["note_moyenne"]) == ("livre", "vu", 8.2)
    assert livre["titre_original"] == "Nacht" and "ma_note" not in livre and "date" not in livre
    assert (bd["univers"], bd["statut"]) == ("bd", "en_cours")
    assert (jeu["univers"], jeu["ma_note"]) == ("jeu", 6)


def test_collection_filtree_par_univers_et_statut(site, sc):
    site.api("UserCollection", "collection_livre_envie.json", universe="book", action="WISH")

    reponse = sc.collection("livre", "envie", tri="titre", limite=50)

    assert site.appels[0][1]["order"] == "TITLE_ASC"
    assert reponse["total"] == 5 and "suivant" not in reponse
    assert {(o["univers"], o["statut"]) for o in reponse["oeuvres"]} == {("livre", "envie")}


def test_statut_vu_sans_univers_previent_pour_les_series(site, sc):
    site.api("UserCollection", "collection.json", action="DONE")

    assert "séries" in sc.collection(statut="vu")["note"]


def test_note_min_coupe_la_page_triee_par_note(site, sc):
    site.api("UserCollection", "collection_notes.json", action="RATING", order="USER_RATING_DESC")

    coupee = sc.collection(note_min=8)
    entiere = sc.collection(note_min=5)

    assert [o["ma_note"] for o in coupee["oeuvres"]] == [10, 10, 9, 9, 9, 8, 8, 8, 8, 8]
    assert "suivant" not in coupee and "total" not in coupee
    assert len(entiere["oeuvres"]) == 20 and entiere["suivant"] == 20


def test_series_vues_filtrees_par_le_client(site, sc, monkeypatch):
    # Le filtre DONE du site ne renvoie aucune série (docs/api-senscritique.md).
    monkeypatch.setattr(client, "PAGE_API", 3)
    site.api("UserCollection", "series_0.json", universe="tvShow", action=None, limit=3, offset=0)
    site.api("UserCollection", "series_1.json", universe="tvShow", action=None, limit=3, offset=3)

    reponse = sc.collection("serie", "vu", limite=3)

    assert len(site.appels) == 2
    assert reponse["total"] == 4 and reponse["suivant"] == 3
    assert [o["statut"] for o in reponse["oeuvres"]] == ["vu", "vu", "vu"]
    assert sc.collection("serie", "vu", limite=3, offset=3)["oeuvres"][0]["statut"] == "vu"


def _series_au_total_faux(du_neuf: bool) -> tuple[SensCritique, list]:
    """Un site qui annonce un million de séries et ignore `offset`."""
    page = json.loads((FIXTURES / "series_0.json").read_text())
    page["data"]["user"]["collection"]["total"] = 10**6
    appels = []

    def envoi(url, entetes, corps):
        appels.append(url)
        assert len(appels) < 20, "le client ne s'arrête pas"
        for produit in page["data"]["user"]["collection"]["products"]:
            produit["id"] += du_neuf  # la même page à chaque fois, ou toujours d'autres œuvres
        return 200, json.dumps(page).encode()

    return SensCritique(PSEUDO, envoi=envoi), appels


def test_series_vues_la_lecture_s_arrete_si_une_page_n_apporte_rien():
    sc, appels = _series_au_total_faux(du_neuf=False)

    assert sc.collection("serie", "vu")["total"] == 2
    assert len(appels) == 2


def test_series_vues_le_nombre_de_pages_est_borne(monkeypatch):
    monkeypatch.setattr(client, "PAGES_SERIES", 4, raising=False)
    sc, appels = _series_au_total_faux(du_neuf=True)

    with pytest.raises(SensCritiqueErreur, match="séries"):
        sc.collection("serie", "vu")
    assert len(appels) == 4


@pytest.mark.parametrize(
    "arguments",
    [
        {"univers": "musique"},
        {"statut": "fini"},
        {"tri": "hasard"},
        {"limite": 0},
        {"limite": 101},
        {"offset": -1},
        {"note_min": 8, "statut": "envie"},
        {"note_min": 8, "tri": "titre"},
    ],
)
def test_arguments_invalides(site, sc, arguments):
    with pytest.raises(SensCritiqueErreur):
        sc.collection(**arguments)
    assert site.appels == []


# --- stats, fiche, recherche -----------------------------------------------------------------


def test_stats(site, sc):
    site.api("UserStats", "stats.json")

    reponse = sc.stats()

    assert reponse["total"] == 240
    assert reponse["par_univers"] == {"film": 120, "livre": 60, "jeu": 10, "serie": 35, "bd": 15}
    assert reponse["par_statut"] == {
        "en_cours": 3,
        "coup_de_coeur": 5,
        "envie": 30,
        "vu": 150,
        "note": 90,
    }
    assert reponse["notes"]["8"] == 26 and sum(reponse["notes"].values()) == 90
    assert list(reponse["notes"]) == [str(n) for n in range(1, 11)]


def test_fiche_hors_collection(site, sc):
    site.api("Product", "fiche.json", id=36054485, username=PSEUDO)

    fiche = sc.fiche(36054485)

    assert fiche == {
        "id": 36054485,
        "titre": "Nuit",
        "annee": 2018,
        "univers": "album",
        "note_moyenne": 6.9,
        "url": "https://www.senscritique.com/album/nuit/36054485",
        "categorie": "Album",
        "par": ["Jazzy Bazz"],
        "nombre_de_notes": 1498,
        "synopsis": "Synopsis fictif, pour les tests.",
    }


def test_fiche_d_une_oeuvre_de_la_collection(site, sc):
    site.api("Product", "fiche_suivie.json")

    assert sc.fiche(36054485)["mon_rapport"] == {"ma_note": 8, "statut": "vu", "date": "2024-03-09"}


def test_fiche_duree_en_minutes(site, sc):
    fiche = json.loads((FIXTURES / "fiche.json").read_text())
    fiche["data"]["product"]["duration"] = 3240  # le site compte en secondes
    site.api("Product", fiche)

    assert sc.fiche(36054485)["duree_min"] == 54


def test_fiche_inconnue(site, sc):
    site.api("Product", {"data": {"product": None}})

    with pytest.raises(SensCritiqueErreur, match="Aucune œuvre"):
        sc.fiche(999999999)


def test_chercher(site, sc):
    site.api("SearchProductExplorer", "recherche.json")

    reponse = sc.chercher(" nuit ")
    sc.chercher("nuit", "livre")

    assert site.appels[0][1] == {
        "query": "nuit",
        "limit": 10,
        "offset": 0,
        "sortBy": "RELEVANCE",
        "filters": [],
    }
    assert site.appels[1][1]["filters"] == [{"identifier": "universe", "termValues": ["book"]}]
    assert reponse["total"] == 10878 and len(reponse["oeuvres"]) == 10
    originaux = [o["titre_original"] for o in reponse["oeuvres"] if "titre_original" in o]
    assert originaux == [
        "Nacht",
        "La nuit est à elles : Paris 1919-1939",
    ]  # omis quand il répète le titre
    assert reponse["oeuvres"][1] == {
        "id": 472059,
        "titre": "Nuit",
        "titre_original": "Nacht",
        "annee": 1964,
        "univers": "livre",
        "note_moyenne": 8.2,
        "url": "https://www.senscritique.com/livre/nuit/472059",
    }


def test_recherche_vide_ou_trop_longue(site, sc):
    for texte in ("  ", "x" * 201):
        with pytest.raises(SensCritiqueErreur):
            sc.chercher(texte)
    assert site.appels == []


def test_une_url_qui_sortirait_du_site_est_omise(site, sc):
    recherche = json.loads((FIXTURES / "recherche.json").read_text())
    recherche["data"]["searchProductExplorer"]["items"][0]["url"] = "@exemple.invalid/film/1"
    site.api("SearchProductExplorer", recherche)

    premiere, deuxieme = sc.chercher("nuit")["oeuvres"][:2]

    assert "url" not in premiere and deuxieme["url"].startswith("https://www.senscritique.com/")


# --- bascule du plan A (API) au plan B (page HTML) -------------------------------------------

PANNES = [
    (500, b"erreur"),
    TimeoutError("délai dépassé"),
    http.client.IncompleteRead(b'{"data"', 993),  # réponse coupée : pas une OSError
    http.client.BadStatusLine("pas du HTTP"),
    (200, b"<html>maintenance</html>"),
    (200, json.dumps({"errors": [{"message": "Cannot query field"}]}).encode()),
    (200, json.dumps({"data": {"user": {"collection": {"total": 3}}}}).encode()),  # format changé
    (200, b"[" * 100_000 + b"]" * 100_000),  # trop imbriqué : RecursionError
]


@pytest.mark.parametrize("panne", PANNES)
def test_bascule_sur_la_page_html_si_l_api_echoue(site, sc, panne, caplog):
    site.panne_api = panne
    site.page(PAGE, "page.html")

    with caplog.at_level(logging.WARNING, logger="senscritique_mcp"):
        reponse = sc.collection()

    assert [appel[0] for appel in site.appels] == ["UserCollection", PAGE]
    assert reponse["total"] == 240 and len(reponse["oeuvres"]) == 18
    assert reponse["oeuvres"][0]["titre"] == "Nuit" and reponse["oeuvres"][0]["ma_note"] == 8
    assert "page HTML" in reponse["note"] and "suivant" not in reponse
    assert "plan B" in caplog.text and PSEUDO not in caplog.text


def test_plan_b_filtre_par_statut_et_univers(site, sc):
    site.panne_api = (503, b"")
    site.page(PAGE + "?action=WISH&universe=2", "page_livre_envie.html")

    reponse = sc.collection("livre", "envie", limite=3)

    assert reponse["total"] == 5 and len(reponse["oeuvres"]) == 3
    assert {(o["univers"], o["statut"]) for o in reponse["oeuvres"]} == {("livre", "envie")}


@pytest.mark.parametrize("arguments", [{"tri": "titre"}, {"offset": 20}, {"note_min": 8}])
def test_plan_b_dit_ce_qu_il_ne_sait_pas_faire(site, sc, arguments):
    site.panne_api = (503, b"")

    with pytest.raises(SensCritiqueErreur, match="HTTP 503.*page HTML de secours"):
        sc.collection(**arguments)
    assert len(site.appels) == 1  # aucune page demandée


def test_stats_en_plan_b_sans_repartition_des_notes(site, sc):
    site.panne_api = (503, b"")
    site.page(PAGE, "page.html")

    reponse = sc.stats()

    assert reponse["par_univers"]["film"] == 120 and reponse["par_statut"]["envie"] == 30
    assert "notes" not in reponse and "Répartition des notes indisponible" in reponse["note"]


def test_les_deux_plans_en_echec(site, sc):
    site.panne_api = (503, b"")
    site.page(PAGE, "fiche.json")  # une page sans bloc __NEXT_DATA__

    with pytest.raises(SensCritiqueErreur, match="format inattendu"):
        sc.collection()


def test_un_message_d_erreur_ne_recopie_rien_de_la_reponse():
    html = (FIXTURES / "page.html").read_text().replace('"User:100001": {', '"Perdu:100001": {')
    sc = SensCritique(
        PSEUDO, envoi=lambda u, e, corps: (503, b"") if corps else (200, html.encode())
    )

    with pytest.raises(SensCritiqueErreur, match="format inattendu") as erreur:
        sc.collection()
    assert "100001" not in str(erreur.value)


def test_profil_introuvable_sans_bascule(site, sc):
    site.api("UserCollection", {"data": {"user": None}})
    site.api("UserStats", {"data": {"user": None}})

    for lecture in (sc.collection, sc.stats):
        with pytest.raises(SensCritiqueErreur, match="introuvable ou non public"):
            lecture()
    assert [appel[0] for appel in site.appels] == ["UserCollection", "UserStats"]


# --- politesse, erreurs, effets de bord ------------------------------------------------------


def test_cache_une_heure_pour_la_collection_un_jour_pour_les_fiches(site, sc, monkeypatch):
    horloge = Horloge()
    monkeypatch.setattr(client, "time", horloge)
    site.api("UserCollection", "collection.json")
    site.api("Product", "fiche.json")

    def demandes() -> int:
        sc.collection()
        sc.fiche(36054485)
        return len(site.appels)

    assert demandes() == 2
    assert demandes() == 2  # tout vient du cache
    horloge.maintenant += 3601
    assert demandes() == 3  # la collection a expiré, pas la fiche
    horloge.maintenant += 24 * 3600
    assert demandes() == 5


def test_une_erreur_n_est_pas_mise_en_cache(site, sc):
    site.panne_api = (500, b"")
    with pytest.raises(SensCritiqueErreur):
        sc.fiche(1)
    site.panne_api = None
    site.api("Product", "fiche.json")

    assert sc.fiche(1)["titre"] == "Nuit"


def test_au_plus_une_requete_par_seconde(site, sc, monkeypatch):
    horloge = Horloge()
    monkeypatch.setattr(client, "time", horloge)
    monkeypatch.setattr(client, "INTERVALLE_S", 1.0)
    site.api("Product", "fiche.json")

    for id in (1, 2, 3):
        sc.fiche(id)
    horloge.maintenant += 5
    sc.fiche(4)

    assert horloge.siestes == [1.0, 1.0]


@pytest.mark.parametrize(
    "panne",
    [
        ConnectionError(f"échec vers https://www.senscritique.com/{PSEUDO}/collection"),
        http.client.IncompleteRead(b"{"),  # une HTTPException : urllib ne l'enveloppe pas
    ],
)
def test_une_panne_de_reseau_est_une_erreur_du_client_sans_le_pseudo(panne, caplog):
    def envoi(url, entetes, corps):
        raise panne

    sc = SensCritique(PSEUDO, envoi=envoi)
    with caplog.at_level(logging.DEBUG, logger="senscritique_mcp"):
        for lecture in (sc.collection, sc.stats, lambda: sc.fiche(1), lambda: sc.chercher("x")):
            with pytest.raises(SensCritiqueErreur) as erreur:
                lecture()
            assert f"injoignable ({type(panne).__name__})" in str(erreur.value)
            assert PSEUDO not in str(erreur.value)
            assert erreur.value.__suppress_context__ and erreur.value.__cause__ is None
    assert PSEUDO not in caplog.text


def _abimees(objet):
    """Copies de `objet` où une valeur, une seule, a changé de forme."""
    cles = (
        objet if isinstance(objet, dict) else range(len(objet)) if isinstance(objet, list) else ()
    )
    for cle in cles:
        for valeur in itertools.chain((None, "x", 7, [], {}), _abimees(objet[cle])):
            copie = copy.copy(objet)
            copie[cle] = valeur
            yield copie


@pytest.mark.parametrize(
    ("fixture", "lecture"),
    [
        ("series_0.json", lambda sc: sc.collection()),
        ("series_0.json", lambda sc: sc.collection(note_min=5)),
        ("series_0.json", lambda sc: sc.collection("serie", "vu")),
        ("stats.json", lambda sc: sc.stats()),
        ("fiche_suivie.json", lambda sc: sc.fiche(1)),
        ("recherche.json", lambda sc: sc.chercher("nuit")),
        ("page_livre_envie.html", lambda sc: sc.collection()),  # plan B : l'API est en panne
    ],
)
def test_une_reponse_abimee_ne_leve_que_l_erreur_du_client(fixture, lecture):
    """Chaque valeur de la réponse, tour à tour, devient nulle ou change de type."""
    tete, bloc, queue = re.fullmatch(
        r"(?s)(.*?)(\{.*\})(.*)", (FIXTURES / fixture).read_text()
    ).groups()
    for abimee in _abimees(json.loads(bloc)):
        brut = (tete + json.dumps(abimee) + queue).encode()

        def envoi(url, entetes, corps, brut=brut):
            return (200, brut) if (corps is None) == fixture.endswith(".html") else (503, b"")

        with contextlib.suppress(SensCritiqueErreur):
            assert isinstance(lecture(SensCritique(PSEUDO, envoi=envoi)), dict)


@contextlib.contextmanager
def _serveur_local(code: int, corps: bytes = b"", **entetes: str):
    class Reponse(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(code)
            for nom, valeur in entetes.items():
                self.send_header(nom, valeur)
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *args):
            pass

    serveur = http.server.HTTPServer(("127.0.0.1", 0), Reponse)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{serveur.server_port}/"
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_une_reponse_trop_volumineuse_n_est_pas_lue_en_entier(monkeypatch):
    monkeypatch.setattr(client, "TAILLE_MAX", 1000, raising=False)
    with _serveur_local(200, b"x" * 5000) as url:
        code, brut = client._envoi_urllib()(url, {}, None)
    assert code == 200 and len(brut) == 1001  # un octet de trop suffit à le savoir

    sc = SensCritique(PSEUDO, envoi=lambda *_: (200, brut))
    with pytest.raises(SensCritiqueErreur, match="trop volumineuse"):
        sc.fiche(1)


@pytest.mark.parametrize("pseudo", ["", "a/b", "a?b=c", "../x", "a b"])
def test_pseudo_invalide(pseudo):
    with pytest.raises(SensCritiqueErreur):
        SensCritique(pseudo)


def test_aucune_redirection_suivie():
    with _serveur_local(302, location="http://exemple.invalid/ailleurs") as url:
        assert client._envoi_urllib()(url, {}, None) == (302, b"")


def test_importer_le_paquet_n_ouvre_aucune_connexion_et_ne_cree_aucun_serveur():
    programme = """
import socket, sys
def interdit(*a, **k): raise AssertionError("réseau appelé à l'import")
class SansReseau(socket.socket):
    connect = connect_ex = bind = interdit
socket.socket, socket.getaddrinfo = SansReseau, interdit
import senscritique_mcp
assert "fastmcp" not in sys.modules, "fastmcp chargé par le simple import du paquet"
import senscritique_mcp.serveur as serveur
import fastmcp
assert not [v for v in vars(serveur).values() if isinstance(v, fastmcp.FastMCP)]
"""
    subprocess.run([sys.executable, "-c", programme], check=True)
