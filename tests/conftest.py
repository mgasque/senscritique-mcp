import json
from pathlib import Path

import pytest

from senscritique_mcp import SensCritique, client

FIXTURES = Path(__file__).parent / "fixtures"
PSEUDO = "profil-exemple"  # le profil fictif des fixtures, défini ici et nulle part ailleurs
ID_PROFIL = 100001


class FauxSite:
    """Tient lieu de SensCritique : rend les fixtures, note chaque requête reçue."""

    def __init__(self) -> None:
        self.appels: list[tuple[str, dict]] = []  # (opération GraphQL ou URL, variables)
        self.panne_api: Exception | tuple[int, bytes] | None = None
        self._api: list[tuple[str, dict, bytes]] = []
        self._pages: dict[str, bytes] = {}

    def api(self, operation: str, reponse: str | dict, **variables) -> None:
        """Réponse (fixture ou objet) à l'opération quand ses variables valent `variables`."""
        if isinstance(reponse, dict):
            brut = json.dumps(reponse).encode()
        else:
            brut = (FIXTURES / reponse).read_bytes()
        self._api.insert(0, (operation, variables, brut))

    def page(self, url: str, fixture: str) -> None:
        self._pages[url] = (FIXTURES / fixture).read_bytes()

    def __call__(self, url: str, entetes: dict, corps: bytes | None) -> tuple[int, bytes]:
        assert entetes["user-agent"] == client.AGENT
        if corps is None:
            self.appels.append((url, {}))
            assert url in self._pages, f"page inattendue : {url}"
            return 200, self._pages[url]
        assert url == "https://apollo.senscritique.com/"
        requete = json.loads(corps)
        recues = requete["variables"]
        self.appels.append((requete["operationName"], recues))
        if isinstance(self.panne_api, Exception):
            raise self.panne_api
        if self.panne_api:
            return self.panne_api
        for operation, attendues, brut in self._api:
            if operation == requete["operationName"] and all(
                recues.get(cle) == valeur for cle, valeur in attendues.items()
            ):
                return 200, brut
        raise AssertionError(f"requête inattendue : {requete['operationName']} {recues}")


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    monkeypatch.setattr(client, "INTERVALLE_S", 0)


@pytest.fixture
def site() -> FauxSite:
    return FauxSite()


@pytest.fixture
def sc(site) -> SensCritique:
    return SensCritique(PSEUDO, envoi=site)
