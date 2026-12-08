"""Rien du profil réel qui a servi à enregistrer les fixtures ne doit entrer dans le dépôt."""

import os
import re
import subprocess
from pathlib import Path

import pytest

from .conftest import FIXTURES, ID_PROFIL, PSEUDO

RACINE = FIXTURES.parent.parent

# Chemin d'un fichier hors dépôt, une valeur interdite par ligne (scripts/fixtures.py l'écrit).
INTERDITS = os.environ.get("SENSCRITIQUE_INTERDITS")


def _fichiers_du_depot() -> list[Path]:
    sortie = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"],
        cwd=RACINE,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [RACINE / nom for nom in sortie.split("\0") if nom and (RACINE / nom).is_file()]


@pytest.mark.skipif(not INTERDITS, reason="SENSCRITIQUE_INTERDITS absent : liste hors dépôt")
def test_aucune_valeur_du_profil_reel_dans_le_depot():
    interdits = [v for v in Path(INTERDITS).read_text().splitlines() if v.strip()]
    assert interdits, "liste des valeurs interdites vide"
    fuites = []
    for fichier in _fichiers_du_depot():
        texte = fichier.read_text(errors="replace").lower()
        # Les valeurs ne sont jamais affichées : seulement leur ligne dans la liste.
        lignes = [n for n, valeur in enumerate(interdits, 1) if valeur.lower() in texte]
        if lignes:
            fuites.append(f"{fichier.relative_to(RACINE)} : lignes {lignes[:5]} de la liste")
    assert not fuites, "valeurs du profil réel trouvées :\n" + "\n".join(fuites)


def test_les_fixtures_ne_portent_que_le_profil_fictif():
    # pytest.fail sans trace : une valeur réelle ne doit pas s'afficher dans un journal de CI.
    for fichier in sorted(FIXTURES.iterdir()):
        texte = fichier.read_text().replace('\\"', '"')
        pseudos = set(re.findall(r'"username"\s*:\s*"([^"]*)"', texte))
        if pseudos - {PSEUDO}:
            pytest.fail(f"{fichier.name} : pseudo non fictif", pytrace=False)
        ids = set(re.findall(r'"userId"\s*:\s*(\d+)', texte)) | set(
            re.findall(r"User:(\d+)", texte)
        )
        if ids - {str(ID_PROFIL)}:
            pytest.fail(f"{fichier.name} : identifiant de profil non fictif", pytrace=False)
        for champ in ("avatar", "backdrop", "email", "firstName", "lastName", "review", "lists"):
            if f'"{champ}"' in texte:
                pytest.fail(f"{fichier.name} : champ personnel « {champ} »", pytrace=False)
