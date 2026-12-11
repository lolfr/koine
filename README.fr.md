# Koiné

> **Koiné** (κοινή) — *la langue commune née de la fusion des dialectes.*
> Chaque objet parle son **patois** ; Koiné les fond en une langue unique
> qui s'affiche partout.

Un **langage déclaratif** (grammaire + tokens + patois) qui transforme des données
éparses (infra, moi, AI, monde) en **cartes**, rendues sur toutes les surfaces —
sans bricoler du HTML page par page.

*Premier client : un hub domestique (le tableau de bord unifié d'un homelab personnel).*

> Version française d'origine, assainie. La référence est le [README anglais](README.md).

Posé en **strangler-fig** par-dessus le vieux site : on remplace une surface à la
fois, on débranche l'ancien à la fin.

## L'idée en trois couches

| Couche | Rôle | Analogie |
|---|---|---|
| **Grammaire** (`spec/mln-card.grammar.yaml`) | ce qu'**est** une carte : `source` · `kind` · `severity` · `intent`. Du **sens**, jamais de l'apparence. | la *langue* (universelle) |
| **Tokens** (`spec/mln-tokens.yaml`) | comment ça se *prononce* : verre, watch, pet… 3 sous-couches (primitive → semantic → component). | les *vêtements* |
| **Patois** (`patois/*.patois.yaml`) | le *dialecte* d'un type d'objet : ses champs/actions → leur mapping en cartes. | l'*accent local* |

Le but final : **chaque objet déclare son patois (~15 lignes), le hub compile
`patois + état live → cartes valides`, les tokens les habillent.** Ajouter un
device = écrire un dialecte, pas coder une vue. On passe de *N objets × M surfaces*
à *N + M*.

## Les invariants (le contrat fort — 8 dans la grammaire, les 5 premiers ici)

1. Un nœud déclare du **sens**, jamais de l'apparence (pas de couleur/pixel/police).
2. Le glyphe et la teinte **dérivent de `source`** — jamais déclarés.
3. Aucun état dérivé n'est stocké (`stale` = `now > ts+ttl`, calculé au rendu).
4. `intent` est une **intention nommée**, pas une exécution (`mqtt:` fire-and-forget
   sur MQTT · `cap:` requête/réponse via l'assistant · `app:` · `url:` · `dismiss`).
5. Il y a **4 voix** de contenu (infra/self/ai/external) ; la nav les range, elle
   n'en est pas une.

`app/validate.py` est le **garde-fou** : il apprend le vocab *depuis* la grammaire
(zéro valeur en dur) et refuse toute fuite d'apparence. Rien ne sort du hub sans
passer la grammaire.

## Structure

```
spec/        grammaire + tokens  (la source de vérité)
app/         service Flask : adaptateurs → /api/cards (validé) + /api/feed + /api/nav + /api/intent
  static/    renderer verre (hub.css/js) ; mln-tokens.css = compilé, non versionné
  validate.py
compile_tokens.py   spec/mln-tokens.yaml → app/static/mln-tokens.css
examples/    maquettes d'origine (styleguide, nav) + flux de démo (valide / invalide)
tools/       render_demo.py : démo statique → docs/demo.html
Dockerfile · docker-compose.yml
```

## Lancer

```bash
# en conteneur (compile les tokens au build)
docker compose up -d            # → http://127.0.0.1:5086  (à mettre derrière un reverse proxy + SSO)

# en local
pip install -r requirements.txt
python compile_tokens.py        # génère app/static/mln-tokens.css
cd app && python app.py         # → http://127.0.0.1:5090
```

## Valider un flux contre la grammaire

```bash
python app/validate.py examples/sample-flux.yaml --grammar spec/mln-card.grammar.yaml
# exit 0 si conforme, 1 sinon (utilisable en pre-push)
```

## Surfaces partagées — la vue par niveau (grammaire 0.6, 14/11/2026)

Une surface (tablette murale partagée) n'affiche que ce que le **niveau de qui la
regarde** autorise.

| portée | niveau | qui |
|---|---|---|
| `public` | 1 — quelqu'un est là | tout le monde |
| `perso` | 2 — sujet reconnu | seulement `pour` |
| `prive` | 3 — sujet seul, vivant, téléphone proche | seulement `pour` |

- Chaque patois déclare `portee`/`pour` ; les cartes d'adaptateurs sont classées dans `vue/vue.yaml`.
  **Sans portée = jamais montrée** sur une surface (`/api/feed` n'est pas filtré).
- `GET /api/vue/<surface>` (`Authorization: Bearer <jeton>`) : le hub résout le niveau (un juge
  de présence publié en MQTT, sinon le repli déclaré — jamais le privé), filtre, édite le flux.
- `GET /vue/<surface>#t=<jeton>` : la page murale. Le jeton est rangé puis retiré de l'URL ; à la
  moindre erreur la page **vide** le flux.
- Plafond par personne et liste des sujets : un JSON exporté par le registre des personnes,
  chemin `KOINE_SUJETS` (absent → tout le monde plafonné au public).

⚠️ La vue protège ce qu'**un écran partagé montre aux gens de la pièce**. Elle ne ferme pas le
hub : `/api/feed` reste lisible sans SSO sur le port publié (dette connue, à traiter à part).

## État

- **M0 — le tronc** : service + tokens compilés + renderer verre + agrégateur validé
  + nav dérivée + intents câblés. ✅
- **M1** : adaptateurs réels par voix (infra → external → self → ai), puis le
  **format de patois** + compilateur générique `patois → cartes` (8 dialectes). ✅
- **0.5 / 0.6** : édition du flux (mortalité, nouveauté, quotas), puis vue par surface. ✅

Licence : AGPL-3.0-or-later.

---
*Grammaire & tokens : conception Laurent. Implémentation de référence : ce repo.*
