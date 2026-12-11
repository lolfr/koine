#!/usr/bin/env python3
"""MLN — compilateur de tokens.  spec/mln-tokens.yaml -> app/static/mln-tokens.css

3 couches (primitive -> semantic -> component). Le renderer ne référence QUE des
vars semantic/component ; on ne hardcode jamais une couleur. Changer de thème =
réécrire la couche 1 (primitives) + le mapping mode. Les couches 2/3 ne bougent pas.

Plus tard : une cible Swift réutilisera le même YAML (la peau est mutualisée).
"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
TOKENS = ROOT / "spec" / "mln-tokens.yaml"
OUT = ROOT / "app" / "static" / "mln-tokens.css"


def resolve(val, prim):
    """Résout un alias 'primitive.x.y' vers sa valeur ; sinon littéral."""
    if isinstance(val, str) and val.startswith("primitive."):
        cur = prim
        for k in val.split(".")[1:]:
            cur = cur[k]
        return cur
    return val


def emit_primitives(prim):
    out = ["  /* couche 1 — primitives (la palette brute) */"]
    for k, v in prim["neutral"].items():
        out.append(f"  --n{k}:{v};")
    for name in ("cyan", "amber", "iris", "slate"):
        out.append(f"  --{name}:{prim[name]['base']}; --{name}-soft:{prim[name]['soft']};")
    for name in ("green", "orange", "red"):
        out.append(f"  --{name}:{prim[name]};")
    return out


def emit_component(comp):
    card, nav = comp["card"], comp["nav"]
    g = card["glass"]
    return [
        "  /* couche 3 — component (matériau, défaut web) */",
        f"  --card-radius:{card['radius']}; --card-pad:{card['pad']}; --card-gap:{card['gap']};",
        f"  --glass-tint-alpha:{g['tint_alpha']}; --glass-blur:{g['blur']}; --glass-sat:{g['saturate']};",
        f"  --glass-hi:{g['border_top']}; --glass-shadow:{g['shadow']};",
        f"  --line-w:{card['line_width']}; --stale-op:{card['stale_opacity']};",
        f"  --nav-h:{nav['height']}; --nav-blur:{nav['glass']['blur']};",
    ]


def emit_mode(mode, sem, prim, glass, navglass):
    s = sem[mode]
    L = [f'html[data-theme="{mode}"]{{', "  /* couche 2 — semantic */"]
    L.append(f"  --bg-base:{resolve(s['bg']['base'], prim)}; --bg-raised:{resolve(s['bg']['raised'], prim)};")
    L.append(f"  --tx-1:{resolve(s['text']['primary'], prim)}; "
             f"--tx-2:{resolve(s['text']['secondary'], prim)}; "
             f"--tx-3:{resolve(s['text']['muted'], prim)};")
    for src in ("infra", "self", "ai", "external"):
        acc = resolve(s["source"][src]["accent"], prim)
        tnt = resolve(s["source"][src]["tint"], prim)
        L.append(f"  --src-{src}:{acc}; --tint-{src}:{tnt};")
    L.append(f"  --src-nav:{resolve(s['chrome']['nav']['accent'], prim)};")
    # matériau dépendant du mode (verre clair vs sombre)
    bg = glass["bg"] if mode == "light" else glass["bg_dark"]
    nbg = navglass["bg"] if mode == "light" else navglass["bg_dark"]
    L.append(f"  --glass-bg:{bg}; --nav-bg:{nbg};")
    L.append("}")
    return L


def main():
    t = yaml.safe_load(TOKENS.read_text(encoding="utf-8"))
    prim, sem, comp = t["primitive"], t["semantic"], t["component"]
    css = [f"/* MLN tokens — compilé depuis spec/mln-tokens.yaml (v{t['meta']['version']}). NE PAS éditer à la main. */",
           ":root{"]
    css += emit_primitives(prim)
    css += emit_component(comp)
    css.append("}")
    css += emit_mode("light", sem, prim, comp["card"]["glass"], comp["nav"]["glass"])
    css += emit_mode("dark", sem, prim, comp["card"]["glass"], comp["nav"]["glass"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(css) + "\n", encoding="utf-8")
    print(f"✓ {OUT.relative_to(ROOT)} ({len(css)} lignes) depuis tokens v{t['meta']['version']}")


if __name__ == "__main__":
    sys.exit(main())
