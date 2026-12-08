# Fixtures de test

Les tests rejouent `tests/fixtures/` sans toucher au réseau. Ces fichiers viennent de
vraies réponses de SensCritique, puis `scripts/fixtures.py` en retire tout ce qui vient du
profil enregistré.

## Refaire les fixtures

```sh
SENSCRITIQUE_PSEUDO=<pseudo> python -m scripts.fixtures enregistrer <dossier hors dépôt>
python -m scripts.fixtures anonymiser <dossier hors dépôt>
SENSCRITIQUE_INTERDITS=<dossier hors dépôt>/interdits.txt pytest tests/test_anonymisation.py
```

`enregistrer` fait environ 25 requêtes, une par seconde, avec le client du paquet : les
fixtures sont donc les réponses aux requêtes que le code envoie vraiment. Le dossier des
réponses brutes ne doit jamais entrer dans le dépôt.

## Ce que fait l'anonymisation

| Dans la réponse réelle | Dans la fixture |
| --- | --- |
| pseudo, identifiant du profil, identifiants de ses rapports aux œuvres | valeurs fictives (`profil-exemple`, `100001`, `900000`…) |
| œuvres de la collection | œuvres du catalogue public, tirées d'une recherche générique et absentes de la collection réelle |
| statuts, notes, dates | inventés |
| totaux et comptes par univers et par statut, répartition des notes | inventés |
| nombre d'œuvres d'une page filtrée | réduit à un nombre inventé |
| synopsis d'une fiche | remplacé (texte du site, non republié) |
| page HTML | réduite à son bloc `__NEXT_DATA__`, lui-même réduit aux entités et champs que le client lit ; nom, avatar et réglages du profil n'y sont plus |

La forme est gardée : mêmes champs à tous les niveaux que la réponse réelle, et le script
s'arrête si ce n'est plus le cas. La recherche (`recherche.json`) et la fiche hors
collection (`fiche.json`) sont du catalogue public, gardées telles quelles hors synopsis.

## Deux garde-fous

- `test_les_fixtures_ne_portent_que_le_profil_fictif` tourne partout, CI comprise.
- `test_aucune_valeur_du_profil_reel_dans_le_depot` cherche, dans tous les fichiers du
  dépôt, les valeurs listées dans `interdits.txt` (pseudo, identifiants, dates du compte,
  adresses des œuvres de la collection réelle). Cette liste est écrite par `enregistrer`,
  hors dépôt ; le test est sauté quand `SENSCRITIQUE_INTERDITS` est absent, donc en CI.
  En cas d'échec il ne montre jamais les valeurs, seulement leur numéro de ligne.
