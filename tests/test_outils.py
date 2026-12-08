import asyncio
import json

import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from senscritique_mcp import SensCritiqueErreur, enregistrer_outils
from senscritique_mcp import serveur as autonome

from .conftest import PSEUDO

NOMS = ["ma_collection", "chercher_oeuvre", "fiche_oeuvre", "mes_stats"]


@pytest.fixture
def site_complet(site):
    site.api("UserCollection", "collection.json")
    site.api("UserStats", "stats.json")
    site.api("Product", "fiche_suivie.json")
    site.api("SearchProductExplorer", "recherche.json")
    return site


def _appeler(serveur: FastMCP, nom: str, arguments: dict | None = None) -> dict:
    return asyncio.run(serveur.call_tool(nom, arguments or {})).structured_content


def test_les_quatre_outils_sont_enregistres_avec_leur_description(sc):
    serveur = FastMCP("essai")
    enregistrer_outils(serveur, sc)

    outils = {outil.name: outil for outil in asyncio.run(serveur.list_tools())}

    assert sorted(outils) == sorted(NOMS)
    for outil in outils.values():
        assert "SensCritique" in outil.description
        assert outil.annotations.read_only_hint is True
    schema = outils["ma_collection"].parameters["properties"]
    assert list(schema) == ["univers", "statut", "note_min", "tri", "limite", "offset"]
    assert schema["univers"]["enum"] == ["tout", "film", "serie", "livre", "bd", "jeu"]
    assert schema["statut"]["enum"] == ["tout", "vu", "envie", "en_cours"]
    assert schema["limite"]["default"] == 20
    assert outils["fiche_oeuvre"].parameters["required"] == ["id"]
    assert outils["mes_stats"].parameters["properties"] == {}


def test_les_outils_rendent_ce_que_rend_le_client(site_complet, sc):
    serveur = FastMCP("essai")
    enregistrer_outils(serveur, sc)

    assert _appeler(serveur, "ma_collection") == sc.collection()
    assert _appeler(serveur, "ma_collection", {"univers": "livre", "limite": 5})["total"] == 240
    assert site_complet.appels[-1][1] == {
        "username": PSEUDO,
        "universe": "book",
        "action": None,
        "order": "LAST_ACTION_DESC",
        "limit": 5,
        "offset": 0,
    }
    assert _appeler(serveur, "chercher_oeuvre", {"texte": "nuit"}) == sc.chercher("nuit")
    assert _appeler(serveur, "fiche_oeuvre", {"id": 36054485}) == sc.fiche(36054485)
    assert _appeler(serveur, "mes_stats") == sc.stats()


def test_chaque_appel_passe_par_la_fonction_de_l_appelant(site_complet, sc):
    journal = []

    async def passage(nom, appel):
        resultat = await appel()
        journal.append((nom, len(json.dumps(resultat))))
        return resultat

    serveur = FastMCP("essai")
    enregistrer_outils(serveur, sc, passage=passage)
    arguments = {"chercher_oeuvre": {"texte": "nuit"}, "fiche_oeuvre": {"id": 36054485}}

    for nom in NOMS:
        _appeler(serveur, nom, arguments.get(nom))

    assert [nom for nom, _ in journal] == NOMS
    assert all(taille > 50 for _, taille in journal)


def test_le_passage_peut_refuser_avant_toute_requete(site, sc):
    async def passage(nom, appel):
        raise ToolError(f"accès refusé à {nom}")

    serveur = FastMCP("essai")
    enregistrer_outils(serveur, sc, passage=passage)

    with pytest.raises(ToolError, match="accès refusé à mes_stats"):
        _appeler(serveur, "mes_stats")
    assert site.appels == []


def test_serveur_autonome_convertit_les_erreurs_en_erreurs_d_outil():
    async def appel():
        raise SensCritiqueErreur("Profil SensCritique introuvable ou non public.")

    with pytest.raises(ToolError, match="introuvable ou non public"):
        asyncio.run(autonome._erreurs_lisibles("mes_stats", appel))


def test_serveur_autonome(monkeypatch):
    serveur = autonome.creer_serveur(PSEUDO)
    assert sorted(outil.name for outil in asyncio.run(serveur.list_tools())) == sorted(NOMS)

    monkeypatch.delenv(autonome.VARIABLE_PSEUDO, raising=False)
    with pytest.raises(SystemExit, match="SENSCRITIQUE_PSEUDO manquante"):
        autonome.main()
