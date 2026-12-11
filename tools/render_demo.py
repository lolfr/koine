#!/usr/bin/env python3
"""Render a static, self-contained demo of the Koiné hub into docs/demo.html.

No network, no services: the dialects in patois/ are compiled UNCHANGED, their
`fetch` answered from examples/demo/fixtures.yaml; adapter output comes from
examples/demo/adapter-cards.yaml. Every card goes through the same grammar guard
as the live hub (app/validate.py) before being rendered with the real tokens,
hub.css and mln-cards.js.

    python compile_tokens.py && python tools/render_demo.py
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import patois  # noqa: E402
from validate import validate_stream  # noqa: E402

DEMO = ROOT / "examples" / "demo"
OUT = ROOT / "docs" / "demo.html"


def build_cards(now=None):
    """Compile the demo stream. Returns (cards, grammar)."""
    grammar = yaml.safe_load((ROOT / "spec" / "mln-card.grammar.yaml").read_text(encoding="utf-8"))
    fixtures = yaml.safe_load((DEMO / "fixtures.yaml").read_text(encoding="utf-8"))
    now = now or datetime.now(patois.TZ)
    cards = yaml.safe_load((DEMO / "adapter-cards.yaml").read_text(encoding="utf-8"))
    for i, c in enumerate(cards):
        c["ts"] = (now - timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S")
    real_get = patois._get
    patois._get = lambda url, **_kw: fixtures.get(url)          # the only thing that is mocked
    try:
        for p in patois.load_patois():
            cards += patois.compile_patois(p)
    finally:
        patois._get = real_get
    return cards, grammar


def main():
    cards, grammar = build_cards()
    errs, warns = validate_stream(cards, grammar)
    if errs:
        sys.exit("grammar guard refused the demo:\n  " + "\n  ".join(errs))

    static = ROOT / "app" / "static"
    tokens_css = static / "mln-tokens.css"
    if not tokens_css.exists():
        sys.exit("run `python compile_tokens.py` first")
    css = tokens_css.read_text(encoding="utf-8") + "\n" + (static / "hub.css").read_text(encoding="utf-8")
    js = (static / "mln-cards.js").read_text(encoding="utf-8")
    html = PAGE.replace("/*CSS*/", css).replace("/*CARDS_JS*/", js) \
               .replace("/*DATA*/", json.dumps(cards, ensure_ascii=False)) \
               .replace("{{grammar}}", grammar["meta"]["grammar_version"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(cards)} cards, 0 grammar errors, {len(warns)} warnings")


PAGE = """<!DOCTYPE html><html lang=fr data-theme=light><head>
<meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Koiné · static demo</title>
<style>/*CSS*/</style></head><body>
<div class=wrap>
  <header class=top>
    <h1>Koiné <small>demo · grammaire {{grammar}} · données synthétiques</small></h1>
    <button class=toggle id=theme>clair / sombre</button>
  </header>
  <div id=grid class=cols></div>
</div>
<script>/*CARDS_JS*/</script>
<script>
const SRC_ORDER = ['infra', 'self', 'ai', 'external'];
const SRC_LABEL = { infra: 'Infra', self: 'Moi', ai: 'IA', external: 'Monde' };
const CARDS = /*DATA*/;
const html = document.documentElement;
const q = new URLSearchParams(location.search);
if (q.get('theme')) html.dataset.theme = q.get('theme');
document.getElementById('theme').onclick = () => {
  html.dataset.theme = html.dataset.theme === 'light' ? 'dark' : 'light'; };
document.getElementById('grid').innerHTML = SRC_ORDER.map(src => {
  const items = sortCards(CARDS.filter(c => c.source === src));
  const body = items.length ? items.map(cardHTML).join('') : '<div class=empty>—</div>';
  return `<div class=col data-src="${src}"><h2 style="color:var(--src-${src})">${SRC_LABEL[src]}</h2>
    <div class=stack>${body}</div></div>`;
}).join('');
</script></body></html>"""


if __name__ == "__main__":
    main()
