"""Requêtes GraphQL envoyées à SensCritique.

Chacune est un sous-ensemble des champs d'une requête que le site envoie lui-même
(opérations d'origine et correspondances : docs/api-senscritique.md). On ne demande que
ce que les outils renvoient : en particulier aucun champ de profil (nom, courriel,
avatar), que la requête du site demande et que l'API renvoie.
"""

_OEUVRE = "id title originalTitle universe dateRelease yearOfProduction rating url"
_RAPPORT = "dateDone isCurrent isDone isWished rating"
_COMPTES = "total filters { action { count value } universe { count value } }"

REQUETES = {
    "UserCollection": f"""
query UserCollection(
  $action: ProductAction $limit: Int $offset: Int $order: CollectionSort
  $universe: String $username: String!
) {{
  user(username: $username) {{
    collection(action: $action limit: $limit offset: $offset order: $order universe: $universe) {{
      {_COMPTES}
      products {{ {_OEUVRE} otherUserInfos(username: $username) {{ {_RAPPORT} }} }}
    }}
  }}
}}""",
    "UserStats": f"""
query UserStats($username: String!) {{
  user(username: $username) {{
    collection(limit: 1) {{ {_COMPTES} }}
    ratingsStats {{
      rating1 rating2 rating3 rating4 rating5 rating6 rating7 rating8 rating9 rating10
    }}
  }}
}}""",
    "Product": f"""
query Product($id: Int!, $username: String!) {{
  product(id: $id) {{
    {_OEUVRE} subtitle category duration synopsis numberOfSeasons
    genresInfos {{ label }} countries {{ name }}
    artists {{ name }} authors {{ name }} creators {{ name }}
    developers {{ name }} directors {{ name }} pencillers {{ name }}
    stats {{ ratingCount }}
    otherUserInfos(username: $username) {{ {_RAPPORT} numberEpisodeDone }}
  }}
}}""",
    "SearchProductExplorer": f"""
query SearchProductExplorer(
  $query: String $offset: Int $limit: Int
  $filters: [SearchFilter] $sortBy: SearchProductExplorerSort
) {{
  searchProductExplorer(
    query: $query filters: $filters sortBy: $sortBy offset: $offset limit: $limit
  ) {{ total items {{ {_OEUVRE} }} }}
}}""",
}
