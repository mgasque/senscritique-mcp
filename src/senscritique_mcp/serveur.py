"""Serveur MCP autonome : `senscritique-mcp` ou `python -m senscritique_mcp` (stdio)."""

from __future__ import annotations

import os
import sys
from collections.abc import Awaitable, Callable

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from .client import SensCritique, SensCritiqueErreur
from .outils import enregistrer_outils

VARIABLE_PSEUDO = "SENSCRITIQUE_PSEUDO"


async def _erreurs_lisibles(nom: str, appel: Callable[[], Awaitable[dict]]) -> dict:
    try:
        return await appel()
    except SensCritiqueErreur as erreur:
        raise ToolError(str(erreur)) from None


def creer_serveur(pseudo: str) -> FastMCP:
    """Serveur FastMCP avec les 4 outils, pour le profil public `pseudo`."""
    serveur = FastMCP(
        "SensCritique",
        instructions="Lecture seule de la collection SensCritique publique de l'utilisateur.",
    )
    enregistrer_outils(serveur, SensCritique(pseudo), passage=_erreurs_lisibles)
    return serveur


def main() -> None:
    pseudo = os.environ.get(VARIABLE_PSEUDO)
    if not pseudo:
        sys.exit(f"Variable d'environnement {VARIABLE_PSEUDO} manquante (pseudo SensCritique).")
    try:
        serveur = creer_serveur(pseudo)
    except SensCritiqueErreur as erreur:
        sys.exit(str(erreur))
    serveur.run()
