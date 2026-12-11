/* MLN hub — composant « Discuter avec Jarvis » (couche ambiante, voix ai).
   Nœud DOM persistant ré-attaché à chaque load() (comme le mandala) : la saisie
   et le scroll survivent au rebuild 30s de la grille. Parle au proxy hub. */
const MlnChat = (() => {
  let host = null, feed = null, input = null, busy = false;

  function sid() {
    let s = localStorage.getItem("mln.chat.session");
    if (!s) { s = "hub-" + Math.random().toString(36).slice(2, 10); localStorage.setItem("mln.chat.session", s); }
    return s;
  }
  function bubble(role, text) {
    const d = document.createElement("div");
    d.className = "bubble " + (role === "user" ? "me" : "j");
    d.textContent = text;
    feed.appendChild(d);
    feed.scrollTop = feed.scrollHeight;
    return d;
  }
  function build() {
    host = document.createElement("article");
    host.className = "card chat-card";
    host.style = "--src:var(--src-ai);--tint:var(--tint-ai)";
    host.innerHTML =
      "<div class=chead>" +
      "<svg class=glyph viewBox=\"0 0 16 16\" fill=currentColor><path d=\"M8 1.5 10 6l4.5 2L10 10 8 14.5 6 10 1.5 8 6 6z\"/></svg>" +
      "<span class=ctitle>DISCUTER AVEC JARVIS</span></div>" +
      "<div class=chat></div>" +
      "<div class=composer><input type=text placeholder=\"Écris à Jarvis…\" aria-label=\"Message à Jarvis\">" +
      "<button class=send aria-label=Envoyer><svg viewBox=\"0 0 16 16\" fill=none stroke=currentColor stroke-width=1.6 stroke-linecap=round stroke-linejoin=round><path d=\"M2 8h10M8 4l4 4-4 4\"/></svg></button></div>";
    feed = host.querySelector(".chat");
    input = host.querySelector("input");
    host.querySelector(".send").addEventListener("click", send);
    input.addEventListener("keydown", e => { if (e.key === "Enter") send(); });
  }
  async function loadHistory() {
    try {
      const r = await fetch("/api/jarvis/chat/history?session_id=" + encodeURIComponent(sid()));
      if (!r.ok) throw new Error("HTTP " + r.status);
      const j = await r.json();
      (j.turns || []).forEach(t => bubble(t.role, t.content));
      if (!(j.turns || []).length) bubble("assistant", "Salut, je t’écoute.");
    } catch { bubble("assistant", "Jarvis indisponible pour le moment."); }
  }
  async function send() {
    const text = input.value.trim();
    if (!text || busy) return;
    busy = true; input.value = "";
    bubble("user", text);
    const typing = document.createElement("div");
    typing.className = "typing"; typing.innerHTML = "<span></span><span></span><span></span>";
    feed.appendChild(typing); feed.scrollTop = feed.scrollHeight;
    try {
      const r = await fetch("/api/jarvis/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sid(), text })
      });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const j = await r.json();
      typing.remove();
      bubble("assistant", j.reply_fr || "Jarvis indisponible.");
    } catch { typing.remove(); bubble("assistant", "Jarvis indisponible."); }
    busy = false; input.focus();
  }
  function mount() {
    const col = document.querySelector(".col[data-src=\"ai\"] .stack");
    if (!col) return;
    if (!host) { build(); col.prepend(host); loadHistory(); }
    else { col.prepend(host); }          // ré-attache le nœud vivant (saisie/scroll intacts)
  }
  return { mount };
})();
