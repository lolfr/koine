/* MLN hub — renderer (web). Ne connaît AUCUNE couleur : il pose --src/--tint +
   data-source/data-sev/data-stale, les tokens (CSS) traduisent. Pour la Watch/pet,
   on réécrit CE fichier, pas la grammaire. */
const SRC_ORDER = ['infra', 'self', 'ai', 'external'];
const SRC_LABEL = { infra: 'Infra', self: 'Moi', ai: 'Jarvis', external: 'Monde' };
// SEV, GLYPH, esc, isStale, actBtn, cardHTML, sortCards : dans mln-cards.js (chargé avant),
// partagés avec les surfaces (/vue/<surface>) depuis le 14/11.

function goSection(key) {
  CURRENT = key;
  if (SRC_ORDER.includes(CURRENT)) {                       // ouvrir une section = la marquer vue
    try { localStorage.setItem('mln.seen.' + CURRENT, String(Date.now())); } catch (e2) {}
  }
  load();
}

// Signal de fraîcheur d'un onglet (variante C, pas de nombre) :
//   crit/warn = alerte (condition, ne se clear jamais) ; 'new' = contenu plus récent
//   que la dernière visite de la section (localStorage). Sinon ''.
function dotFor(s, bySrc) {
  if (s.alert === 'crit') return 'crit';
  if (s.alert === 'warn') return 'warn';
  const src = s.source;
  if (!src) return '';
  try {
    const cards = bySrc[src] || [];
    const newest = cards.reduce((m, c) => Math.max(m, c.ts ? Date.parse(c.ts) : 0), 0);
    const key = 'mln.seen.' + src;
    const seen = parseInt(localStorage.getItem(key) || '0', 10);
    if (!seen) { localStorage.setItem(key, String(Date.now())); return ''; }  // 1re visite : rien de neuf
    return newest > seen ? 'new' : '';
  } catch (e) { return ''; }                                                   // localStorage indispo → pas de point
}

let CURRENT = 'home';

// (14/11/2026) Le mandala — portrait santé de la voix self — est RETIRÉ de Koiné, décision
// Laurent (« on le vire carrément ») : /api/portrait servait ses scores santé à tout le LAN.

async function load() {
  const [cardsR, navR] = await Promise.all([
    fetch('/api/cards').then(r => r.json()),
    fetch('/api/nav').then(r => r.json())
  ]);
  // grille par source (ordre = hierarchy.source_order)
  const grid = document.getElementById('grid');
  grid.innerHTML = SRC_ORDER.map(src => {
    const items = sortCards((cardsR.cards || []).filter(c => c.source === src));
    const body = items.length ? items.map(cardHTML).join('') : '<div class=empty>—</div>';
    return `<div class="col ${CURRENT !== 'home' && CURRENT !== src ? 'hide' : ''}" data-src="${src}">
      <h2 style="color:var(--src-${src})">${SRC_LABEL[src]}</h2><div class=stack>${body}</div></div>`;
  }).join('');
  grid.querySelectorAll('.btn[data-intent]').forEach(b =>
    b.addEventListener('click', () => fireIntent(b)));
  grid.querySelectorAll('.btn[data-nav]').forEach(b =>
    b.addEventListener('click', () => goSection(b.dataset.nav)));
  if (typeof MlnChat !== "undefined") MlnChat.mount();   // carte « Discuter avec Jarvis » (voix ai)
  // barre nav
  const bar = document.getElementById('bar');
  const bySrc = {};
  (cardsR.cards || []).forEach(c => { (bySrc[c.source] = bySrc[c.source] || []).push(c); });
  bar.innerHTML = (navR.nav_sections || []).map(s => {
    const srcVar = s.source ? `var(--src-${s.source})` : 'var(--src-nav)';
    const dot = dotFor(s, bySrc);
    const key = s.source || 'home';
    return `<a href="#" class=tab data-key="${key}" style="--src:${srcVar}" ${dot ? `data-dot="${dot}"` : ''} ${CURRENT === key ? 'aria-current=page' : ''}>${GLYPH[key] || ''}<span>${esc(s.label)}</span></a>`;
  }).join('');
  bar.querySelectorAll('.tab').forEach(t => t.addEventListener('click', e => {
    e.preventDefault();
    goSection(t.dataset.key);
  }));
}

async function fireIntent(btn) {
  const intent = btn.dataset.intent;
  if (intent === 'dismiss') {                       // UI locale : masque l'item (sinon la carte)
    (btn.closest('.sub') || btn.closest('.card')).style.display = 'none';
    return;
  }
  const old = btn.textContent; btn.textContent = '…';
  try {
    const r = await fetch('/api/intent', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ intent })
    });
    const j = await r.json();
    btn.textContent = j.ok ? '✓' : '✗';
    if (j.ok && intent.startsWith('cap:')) { setTimeout(load, 600); return; }   // re-render : l'action résolue disparaît
  } catch { btn.textContent = '✗'; }
  setTimeout(() => { btn.textContent = old; }, 1800);
}

// thème (persisté)
const html = document.documentElement;
html.dataset.theme = localStorage.getItem('mln.theme') || 'light';
document.getElementById('theme').onclick = () => {
  html.dataset.theme = html.dataset.theme === 'light' ? 'dark' : 'light';
  localStorage.setItem('mln.theme', html.dataset.theme);
};

load();
setInterval(load, 30000);   // rafraîchit (recalcule stale + re-fetch)
