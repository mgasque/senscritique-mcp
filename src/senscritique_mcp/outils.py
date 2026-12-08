"""Les quatre outils MCP, à enregistrer sur n'importe quel serveur FastMCP."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Literal

from .client import SensCritique

if TYPE_CHECKING:
    from fastmcp import FastMCP

Univers = Literal["tout", "film", "serie", "livre", "bd", "jeu"]
Statut = Literal["tout", "vu", "envie", "en_cours"]
Tri = Literal["recent", "ma_note", "note_moyenne", "sortie", "popularite", "titre"]

# passage(nom_de_l_outil, appel) : `await appel()` exécute l'outil et renvoie son résultat.
Passage = Callable[[str, Callable[[], Awaitable[dict]]], Awaitable[dict]]


def enregistrer_outils(
    serveur: FastMCP, client: SensCritique, *, passage: Passage | None = None
) -> None:
    """Enregistre les 4 outils sur `serveur`.

    Chaque appel d'outil passe par `passage`, s'il est donné : à lui de contrôler l'accès,
    d'appeler `await appel()`, de journaliser, et de renvoyer le résultat.
    """

    async def executer(nom: str, lecture: Callable[..., dict], *arguments: Any) -> dict:
        async def appel() -> dict:
            return await asyncio.to_thread(lecture, *arguments)  # le client est bloquant

        return await (appel() if passage is None else passage(nom, appel))

    async def ma_collection(
        univers: Univers = "tout",
        statut: Statut = "tout",
        note_min: int | None = None,
        tri: Tri | None = None,
        limite: int = 20,
        offset: int = 0,
    ) -> dict:
        """Œuvres de ma collection SensCritique (films, séries, livres, BD, jeux).

        statut : vu, envie (liste d'envies) ou en_cours. note_min : ne garder que mes notes
        (de 1 à 10) au moins égales, triées de la meilleure à la moins bonne. tri : recent
        (défaut), ma_note, note_moyenne, sortie, popularite, titre. limite : 1 à 100.
        Renvoie total, oeuvres (id, titre, titre_original, annee, univers, ma_note,
        note_moyenne, statut, date où je l'ai finie, url ; champs vides omis) et suivant,
        l'offset de la page suivante s'il en reste.
        """
        return await executer(
            "ma_collection", client.collection, univers, statut, note_min, tri, limite, offset
        )

    async def chercher_oeuvre(texte: str, univers: Univers = "tout") -> dict:
        """Cherche une œuvre dans le catalogue SensCritique par son titre.

        Renvoie total et les 10 premières oeuvres (id, titre, titre_original, annee, univers,
        note_moyenne, url). L'id sert à fiche_oeuvre.
        """
        return await executer("chercher_oeuvre", client.chercher, texte, univers)

    async def fiche_oeuvre(id: int) -> dict:
        """Détail d'une œuvre SensCritique : genres, pays, auteurs, synopsis, note moyenne.

        mon_rapport (ma_note, statut, date) n'est présent que si l'œuvre est dans ma collection.
        """
        return await executer("fiche_oeuvre", client.fiche, id)

    async def mes_stats() -> dict:
        """Ma collection SensCritique en chiffres.

        Renvoie total, par_univers, par_statut (vu, envie, en_cours, note, coup_de_coeur)
        et notes, le nombre d'œuvres pour chacune de mes notes de 1 à 10.
        """
        return await executer("mes_stats", client.stats)

    for outil in (ma_collection, chercher_oeuvre, fiche_oeuvre, mes_stats):
        serveur.tool(annotations={"readOnlyHint": True, "openWorldHint": True})(outil)
