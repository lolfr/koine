/* Koiné — page d'une SURFACE partagée (iPad du salon…), 14/11/2026.
   La page ne décide RIEN : elle affiche ce que /api/vue/<surface> lui sert, filtré par le hub
   selon le niveau de qui regarde. Règles :
   - le jeton arrive une fois dans le fragment (#t=…) — jamais envoyé au serveur ni journalisé —,
     il est rangé en localStorage puis retiré de la barre d'adresse ;
   - à la MOINDRE erreur (réseau, 401, 5xx), le flux est VIDÉ : un écran qui garderait la dernière
     vue afficherait peut-être un contenu que le niveau courant n'autorise plus ;
   - le niveau se dit en TEXTE (daltonisme : jamais une teinte seule). */
const SURFACE = document.body.dataset.surface;
const CLE = 'koine.surface.' + SURFACE + '.jeton';
const CADENCE_MS = 5000;     // v0 : relève périodique. Argos branché → poussée (SSE), cf. cadrage L2.

function jeton() {
  const m = /(?:^#|&)t=([^&]+)/.exec(window.location.hash || '');
  if (m) {
    try { localStorage.setItem(CLE, decodeURIComponent(m[1])); } catch (e) {}
    history.replaceState(null, '', window.location.pathname);    // le jeton quitte la barre d'adresse
    return decodeURIComponent(m[1]);
  }
  try { return localStorage.getItem(CLE) || ''; } catch (e) { return ''; }
}

const JOURS = { weekday: 'long', day: 'numeric', month: 'long' };
function horloge() {
  const d = new Date();
  document.getElementById('heure').textContent = d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  document.getElementById('date').textContent = d.toLocaleDateString('fr-FR', JOURS);
}

const NIVEAU_TXT = { 2: '', 3: ' · privé' };
function vider(message) {
  document.getElementById('flux').innerHTML = '';
  document.getElementById('qui').textContent = '';
  document.getElementById('pied').textContent = message || '';
}

async function releve() {
  const t = jeton();
  if (!t) return vider('surface sans jeton — ouvrir /vue/' + SURFACE + '#t=<jeton>');
  let r;
  try {
    r = await fetch('/api/vue/' + encodeURIComponent(SURFACE), {
      headers: { Authorization: 'Bearer ' + t }, cache: 'no-store' });
  } catch (e) { return vider('hub injoignable'); }
  if (!r.ok) {
    let titre = 'erreur ' + r.status;
    try { titre = (await r.json()).title || titre; } catch (e) {}
    return vider(titre);
  }
  const v = await r.json();
  const qui = v.niveau >= 2 && v.nom_sujet ? v.nom_sujet + (NIVEAU_TXT[v.niveau] || '') : '';
  document.getElementById('qui').textContent = qui;
  document.body.dataset.niveau = String(v.niveau);
  const flux = document.getElementById('flux');
  flux.innerHTML = (v.feed || []).map(cardHTML).join('');
  flux.querySelectorAll('.btn[data-intent]').forEach(b => b.addEventListener('click', () => intention(b)));
  document.getElementById('pied').textContent = v.origine === 'argos' ? '' : 'sans capteur · ' + v.origine;
}

async function intention(btn) {
  const intent = btn.dataset.intent;
  if (intent === 'dismiss') { (btn.closest('.sub') || btn.closest('.card')).style.display = 'none'; return; }
  const old = btn.textContent; btn.textContent = '…';
  try {
    // le jeton de la surface autorise `mqtt:` seulement (garde.py) : jamais qr:/cap:, qui agissent
    // au nom de quelqu'un — une carte qui en porterait répondra 403, honnêtement affiché ✗.
    const r = await fetch('/api/intent', { method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + jeton() },
      body: JSON.stringify({ intent }) });
    let ok = false;
    try { ok = r.ok && (await r.json()).ok; } catch (e) {}
    btn.textContent = ok ? '✓' : '✗';                        // acks véridiques : ✓ seulement si le hub l'a dit
  } catch (e) { btn.textContent = '✗'; }
  setTimeout(() => { btn.textContent = old; releve(); }, 1500);
}

// Écran mural : rester allumé (Screen Wake Lock, iPadOS ≥ 16.4) ; le verrou tombe quand la page
// passe en arrière-plan, on le reprend au retour.
async function eveil() {
  try { if (navigator.wakeLock && document.visibilityState === 'visible') await navigator.wakeLock.request('screen'); } catch (e) {}
}
document.addEventListener('visibilitychange', () => { eveil(); if (document.visibilityState === 'visible') releve(); });

horloge(); setInterval(horloge, 1000);
releve(); setInterval(releve, CADENCE_MS);
eveil();
