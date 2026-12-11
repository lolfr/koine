/* MLN — rendu d'une Card (web). Extrait de hub.js le 14/11/2026 pour être partagé entre le hub
   et les surfaces (/vue/<surface>) : MÊME carte, même verre, deux pages. Ne connaît AUCUNE
   couleur : il pose --src/--tint + data-source/data-sev/data-stale, les tokens (CSS) traduisent.
   Chargé AVANT hub.js / vue.js (scripts classiques : ces const sont partagées). */
const SEV = { info: 0, ok: 1, warn: 2, crit: 3 };

const GLYPH = {
  infra: '<svg class=glyph viewBox="0 0 16 16" fill=none stroke=currentColor stroke-width=1.4><rect x=3.5 y=3.5 width=9 height=9 rx=1.5/><path d="M6 1.5v2M10 1.5v2M6 12.5v2M10 12.5v2M1.5 6h2M1.5 10h2M12.5 6h2M12.5 10h2"/></svg>',
  self: '<svg class=glyph viewBox="0 0 16 16"><circle cx=8 cy=8 r=4.5 fill=currentColor/></svg>',
  ai: '<svg class=glyph viewBox="0 0 16 16" fill=currentColor><path d="M8 1.5 10 6l4.5 2L10 10 8 14.5 6 10 1.5 8 6 6z"/></svg>',
  external: '<svg class=glyph viewBox="0 0 16 16" fill=none stroke=currentColor stroke-width=1.5><path d="M3 3l6 6M9 4v5H4"/></svg>',
  home: '<svg class=ic viewBox="0 0 16 16" fill=none stroke=currentColor stroke-width=1.4><rect x=2 y=2 width=5 height=5 rx=1/><rect x=9 y=2 width=5 height=5 rx=1/><rect x=2 y=9 width=5 height=5 rx=1/><rect x=9 y=9 width=5 height=5 rx=1/></svg>'
};
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const isStale = c => c.ttl && c.ts && (Date.now() - Date.parse(c.ts)) / 1000 > c.ttl;

// Intents de NAVIGATION (grammaire §intents) : ils ne partent JAMAIS à /api/intent,
// qui ne sait que mqtt:/cap:/qr: et répond 400 « scheme non géré » au reste
// (jusqu'au 30/09 : « Ouvrir R&R » ne faisait rien).
//  - url:https://… vers le hub lui-même → même fenêtre ; vers un autre hôte →
//    SAFARI (Laurent 30/09) : nouvel onglet, et en app iPhone (écran d'accueil)
//    schéma x-safari-https:// — target=_blank n'y est pas fiable (navigateur
//    intégré). iOS 15/17/18, pas 16. Aucun lien ne peut lancer une AUTRE web app
//    iOS (R&R…) : iOS réserve la capture de lien aux apps natives.
//  - app:<section> → onglet du hub (infra/self/ai/external/home).
// http(s) seulement : jamais de javascript: venu d'une carte.
const STANDALONE = window.navigator.standalone === true ||
  (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
const URL_RE = /^url:(https?):\/\/(\S+)$/i;
const APP_RE = /^app:([a-z]+)$/i;

function urlLink(u, label) {
  const href = `${u[1]}://${u[2]}`;
  const host = u[2].split(/[\/?#]/)[0].toLowerCase();
  if (host === window.location.host.toLowerCase()) return `<a class="btn" href="${esc(href)}">${esc(label)}</a>`;
  if (STANDALONE) return `<a class="btn" href="${esc('x-safari-' + href)}">${esc(label)}</a>`;
  return `<a class="btn" href="${esc(href)}" target="_blank" rel="noopener">${esc(label)}</a>`;
}

function actBtn(a) {
  const ghost = a.intent === 'dismiss';
  const u = URL_RE.exec(a.intent || '');
  if (u) return urlLink(u, a.label);
  const ap = APP_RE.exec(a.intent || '');
  if (ap) return `<button class="btn" data-nav="${esc(ap[1].toLowerCase())}">${esc(a.label)}</button>`;
  return `<button class="btn ${ghost ? 'ghost' : ''}" data-intent="${esc(a.intent)}">${esc(a.label)}</button>`;
}

function cardHTML(c) {
  const sev = c.severity && c.severity !== 'info' ? c.severity : '';
  const stale = isStale(c);
  const dot = sev ? `<span class="dot ${sev}"></span>` : '';
  let inner = '';
  if (c.kind === 'list') {
    inner = (c.items || []).map(it => {
      const s = it.severity && it.severity !== 'info' ? it.severity : '';
      const det = it.detail ? `<div class=cdetail>${esc(it.detail)}</div>` : '';
      if (it.carrier) {                              // rendu Colis : transporteur gras + nom + statut
        return `<div class=sub data-id="${esc(it.id)}">
          <div class=subhead><b class=p-carrier>${esc(it.carrier)}</b><span class=p-name>${esc(it.title)}</span><span class="sval p-status ${s}">${esc(it.value || '')}</span></div>
          ${det}</div>`;
      }
      const acts = it.actions ? `<div class=acts>${it.actions.map(actBtn).join('')}</div>` : '';
      return `<div class=sub data-id="${esc(it.id)}">
        <div class=subhead><span class="sdot ${s}"></span><span>${esc(it.title)}</span><span class=sval>${esc(it.value || '')}</span></div>
        ${det}${acts}</div>`;
    }).join('');
  } else {
    const val = c.value != null ? `<div class=cval>${esc(c.value)}${c.unit ? `<span class=unit>${esc(c.unit)}</span>` : ''}</div>` : '';
    const det = c.detail ? `<div class=cdetail>${esc(c.detail)}</div>` : '';
    const acts = c.actions ? `<div class=acts>${c.actions.map(actBtn).join('')}</div>` : '';
    inner = val + det + acts;
  }
  const meta = c.ts ? `<div class=cmeta>${new Date(Date.parse(c.ts)).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}${c.confidence ? ` · conf. ${c.confidence}` : ''}</div>` : '';
  const stag = stale ? '<span class=staletag>périmé</span>' : '';
  return `<article class=card style="--src:var(--src-${c.source});--tint:var(--tint-${c.source})"
      data-source="${c.source}" ${sev ? `data-sev="${sev}"` : ''} ${stale ? 'data-stale=1' : ''} data-id="${esc(c.id)}">
    <div class=chead>${GLYPH[c.source] || ''}<span class=ctitle>${esc(c.title)}</span>${stag}${dot}</div>
    ${inner}${meta}</article>`;
}

function sortCards(cs) {       // hierarchy.within_source : severity_desc, ts_desc
  return cs.slice().sort((a, b) =>
    (SEV[b.severity || 'info'] - SEV[a.severity || 'info']) ||
    (Date.parse(b.ts || 0) - Date.parse(a.ts || 0)));
}
