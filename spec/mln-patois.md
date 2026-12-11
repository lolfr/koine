# MLN — format de patois (v0.1.0)

Un **patois** est le *dialecte déclaratif* d'un type d'objet : il dit **où lire**
son état et **comment** cet état devient des `Card` de la grammaire
(`mln-card.grammar.yaml`). Aucune ligne de code par objet — ajouter un device au
hub = écrire un fichier `patois/<objet>.patois.yaml`.

Le compilateur (`app/patois.py`) charge tous les patois, `fetch` leur état,
interpole, dérive severity + actions, et émet des Cards **passées par la garde
grammaticale** (`validate.py`) avant d'être servies. Le rendu reste l'affaire des
tokens (couche verre) — un patois ne décrit **jamais** d'apparence (invariant 1).

## Structure

```yaml
patois_version: 0.1.0
object: <id>                 # identifiant du type d'objet
label: "<nom lisible>"
source: infra|self|ai|external   # la VOIX dans laquelle tombent les cartes

fetch:                       # le hub GET chaque URL → un espace de noms homonyme
  state:  http://.../state   #   → state.*
  device: http://.../device  #   → device.*
  ttl: 60                    # fraîcheur (s) appliquée à chaque carte (optionnel)

cards:                       # liste de gabarits → une Card chacun
  - id: <id.unique>
    kind: action|status|metric|list|message
    title: "..."
    value:  "{state.champ}"          # interpolation par chemin pointé
    detail: "... {device.x.y} ..."   # idem ; champ absent → vide
    severity:                        # règles top-down, 1er match gagne ; sinon `info`
      - when: { state.flag: false }  #   égalités simples (ET logique)
        level: warn
    actions:                         # boutons → intents de la grammaire
      - { label: "...", intent: "mqtt:topic/...", when: { state.flag: true } }
```

## Règles du compilateur

- **Interpolation** `{espace.chemin}` : lecture d'un chemin pointé dans l'état
  fetché (`state.wifi.ssid`). Champ absent → chaîne vide. S'applique à
  `title`/`value`/`detail`/`label`.
- **severity** : liste de règles ; chaque règle `when` est un dict d'**égalités**
  (toutes doivent être vraies). La première qui matche fixe le niveau ; sinon
  `info`. Jamais de couleur ici — juste `info|ok|warn|crit`.
- **actions** : `when` (optionnel, mêmes égalités) conditionne l'**affichage** du
  bouton. `intent` suit la grammaire (`mqtt:` fire-and-forget, `cap:` Jarvis,
  `app:`, `url:`, `dismiss`).
- **fetch en échec** : si AUCUNE source ne répond, le patois n'émet **aucune**
  carte (pas de carte vide/mensongère). Si une source répond et pas l'autre, les
  champs manquants s'interpolent en vide.
- **source `file://`** : une source `fetch` peut être un fichier local
  (`file:///srv/status/x.json`, via un volume RO) au lieu d'une URL http — utile
  pour un état écrit par un autre process (ex. détecteur backup). Même règle : fichier
  absent → aucune carte.
- **`auth_token`/`auth_header`** (dans `fetch`) : ajoute un header d'auth (token lu via
  le courtier `/run/secrets`) aux GET http.

## Cartes conditionnelles & listes dynamiques

- **`when` au niveau d'une carte** (mêmes égalités) : la carte n'est émise **que si**
  `when` est vrai — sinon **silence total** (invariant 6 : le défaut est de ne rien
  dire). Idéal pour un patois d'**alerte** qui n'apparaît qu'en cas de souci.
- **`items_from` + `item`** : une carte `kind: list` construit ses `items` en
  **itérant** sur un tableau résolu de l'état (`items_from: state.problems`). Chaque
  élément est exposé sous `item.*` dans le gabarit `item:` (id/kind/title/value/detail).
  Tableau vide/absent → pas de carte. La sévérité par-item n'est pas dérivée (les items
  sont `info`) ; la **carte parente** porte la couleur (via ses règles `severity`).

## Sûreté

Pas d'`eval`, pas de code injecté : `when` = comparaisons d'égalité, interpolation
= lecture de chemin. Un patois est donnée pure, pas un programme.

## Premier specimen

`patois/syncbox.patois.yaml` — Philips Hue Play HDMI Sync Box 8K (voix `infra`) :
une carte `action` « TV sync » (mode/entrée/luminosité + boutons Activer/Couper/
Vidéo/Musique/Jeu via `mqtt:syncbox/...`) et une carte `status` « Sync Box »
(modèle/firmware). Les intents `mqtt:syncbox/...` sont exécutés par le consumer
`mln-syncbox-mqtt` (Mosquitto → API locale mln-syncbox).

`patois/backup.patois.yaml` — **alerte SAUVEGARDES** (restic → station de backup). Specimen d'un patois d'**alerte** : une carte `list` « Sauvegardes »
avec `when: {state.has_problem: true}` (silence si tout à jour) et `items_from:
state.problems` (une ligne par backup en échec/pause/retard). Source =
`file:///srv/status/backup-status.json`, écrit par un **détecteur** côté backup (le
moteur ne calcule pas le temps ; « retard »/« échec »/« pause » sont décidés en
amont). Le contrat du JSON est documenté en tête du fichier patois.
