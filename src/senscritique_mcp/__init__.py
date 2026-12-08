"""Lecture seule de la collection publique d'un profil SensCritique, pour serveurs MCP.

Non officiel, non affilié à SensCritique. Importer ce paquet ne crée pas de serveur,
ne lit pas l'environnement et n'appelle pas le réseau.
"""

from .client import SensCritique, SensCritiqueErreur
from .outils import enregistrer_outils

__all__ = ["SensCritique", "SensCritiqueErreur", "enregistrer_outils"]
