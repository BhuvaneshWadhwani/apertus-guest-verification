// Click-through story engine: boxes, arrows and bars appear step by step, new arrows draw themselves and
// carry a dot, the camera zooms to the current step, and the panel explains it. Mechanics inspired by the
// Alpine Descent team's kev-story (github.com/KTFish/alpine-descent). No libraries.
//
// Story.mount({title, nodes, edges, notes, chart, steps, focus})
//   nodes: {s, x, y, w, h, title, tag?, lines?, kind?: ok|warn|info|apertus|deny}   s = step it appears in
//   edges: {s, d (SVG path), label?, lx?, ly?, tone?: 'blue', dash?: true}
//   notes: {s, x, y, lines, red?, anchor?}
//   chart: {x0, base, top, gw, bw, series, groups: [{s, label: [..], vals: [a, b, c]}]}
//   steps: [{k, t, p, num?, numLabel?}]    focus: per step [x, y, zoom?] or null (whole picture)
window.Story = { mount(cfg) {
  const W = 1280, H = 720, NS = 'http://www.w3.org/2000/svg';
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const text = (x, y, arr, cls, lh, anchor = 'middle') =>
    `<text class="${cls}" x="${x}" y="${y}" text-anchor="${anchor}">` +
    [].concat(arr).map((l, i) => `<tspan x="${x}" dy="${i ? lh : 0}">${esc(l)}</tspan>`).join('') + '</text>';

  document.title = cfg.title;
  document.body.innerHTML = `
    <header><span class="mark">${esc(cfg.mark || 'CatLovers')}</span><h1>${esc(cfg.title)}</h1><span class="count" id="count"></span></header>
    <main>
      <figure id="fig" title="Click for the next step">
        <svg id="svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(cfg.title)}">
          <defs>
            <pattern id="hatch" width="11" height="11" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
              <line x1="0" y1="0" x2="0" y2="11" stroke="#F08C00" stroke-width="2.2" stroke-opacity=".55"/></pattern>
            ${['ink:#1F1D1A', 'red:#C92A2A', 'blue:#1864AB', 'grey:#A8A49B'].map(m => { const [id, c] = m.split(':');
              return `<marker id="ah-${id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="${c}"/></marker>`; }).join('')}
          </defs>
          <g id="cam"><g id="layer"></g><g id="dots"></g></g>
        </svg>
      </figure>
      <aside><div class="panel" id="panel" aria-live="polite"></div></aside>
    </main>
    <footer><button id="prev" type="button">← Back</button><button id="next" type="button" class="primary">Next →</button>
      <nav class="prog" id="nav" aria-label="Steps"></nav><span class="hint">Click, Space or → · ← back · F full screen</span></footer>`;

  let html = '';
  (cfg.edges || []).forEach(e => {
    html += `<g class="item e ${e.tone || ''} ${e.dash ? 'dash' : ''}" data-s="${e.s}"><path d="${e.d}" pathLength="1"/>`;
    if (e.label) html += text(e.lx, e.ly, e.label, 'lab', 19);
    html += '</g>';
  });
  (cfg.nodes || []).forEach(n => {
    const cx = n.x + n.w / 2;
    let ty = n.y + 38;
    html += `<g class="item n ${n.kind || ''}" data-s="${n.s}">` +
      `<rect class="sh" x="${n.x + 6}" y="${n.y + 7}" width="${n.w}" height="${n.h}" rx="4"/>` +
      `<rect class="box" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="4"/>` +
      (n.kind === 'apertus' ? `<rect class="hatch" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="4"/>` : '');
    if (n.tag) { html += `<text class="tag" x="${cx}" y="${n.y + 28}" text-anchor="middle">${esc(n.tag)}</text>`; ty = n.y + 58; }
    html += `<text class="t" x="${cx}" y="${ty}" text-anchor="middle">${esc(n.title)}</text>`;
    if (n.lines) html += text(cx, ty + 30, n.lines, 'l', 21);
    html += '</g>';
  });
  (cfg.notes || []).forEach(n => {
    html += `<g class="item" data-s="${n.s}">${text(n.x, n.y, n.lines, 'note' + (n.red ? ' red' : ''), 23, n.anchor || 'middle')}</g>`;
  });
  if (cfg.chart) {
    const c = cfg.chart, h = c.base - c.top;
    html += '<g class="item" data-s="0">';
    [0, 25, 50, 75, 100].forEach(v => {
      const y = c.base - h * v / 100;
      html += `<line class="grid" x1="${c.x0}" x2="${W - 30}" y1="${y}" y2="${y}"/>`;   // every bar carries its own value
    });
    c.series.forEach((name, i) => {
      const lx = c.x0 + i * 250;
      html += `<rect class="bar s${i}" x="${lx}" y="${c.top - 62}" width="22" height="22"/>` +
              `<text class="leg" x="${lx + 32}" y="${c.top - 45}">${esc(name)}</text>`;
    });
    html += '</g>';
    c.groups.forEach((g, gi) => {
      const gx = c.x0 + gi * c.gw + 18, span = 3 * c.bw + 20;
      html += `<g class="item bars" data-s="${g.s}">`;
      g.vals.forEach((v, si) => {
        const bx = gx + si * (c.bw + 10), bh = Math.max(h * v / 100, 1);
        html += `<rect class="bar s${si}" x="${bx}" y="${c.base - bh}" width="${c.bw}" height="${bh}" style="transition-delay:${si * 110}ms"/>` +
                `<text class="val" x="${bx + c.bw / 2}" y="${c.base - bh - 10}" text-anchor="middle">${v}%</text>`;
      });
      html += text(gx + span / 2, c.base + 32, g.label, 'glab', 23) + '</g>';
    });
  }
  const layer = document.getElementById('layer'), dotsG = document.getElementById('dots'), cam = document.getElementById('cam');
  layer.innerHTML = html;
  const items = [...layer.querySelectorAll('[data-s]')];

  const S = cfg.steps, total = S.length;
  let step = 1, prev = 0, token = 0;
  const panel = document.getElementById('panel'), nav = document.getElementById('nav');
  nav.innerHTML = S.map((s, i) => `<button type="button" data-i="${i + 1}" aria-label="Step ${i + 1}: ${esc(s.t)}"><i></i></button>`).join('');
  const easeIO = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

  function camera() {
    const f = cfg.focus[step - 1];
    if (!f || reduce) { cam.style.transform = 'translate(0px,0px) scale(1)'; return; }
    const z = f[2] || 1.35;
    const tx = Math.min(0, Math.max(W - W * z, W / 2 - f[0] * z)), ty = Math.min(0, Math.max(H - H * z, H / 2 - f[1] * z));
    cam.style.transform = `translate(${tx}px,${ty}px) scale(${z})`;
  }
  function runDot(path, delay, my) {
    if (reduce) return;
    setTimeout(() => {
      if (my !== token) return;
      const len = path.getTotalLength(), c = document.createElementNS(NS, 'circle');
      c.setAttribute('r', '6'); c.setAttribute('class', 'dot'); dotsG.append(c);
      const t0 = performance.now(), dur = Math.min(1200, 500 + len * 1.2);
      const tick = now => {
        if (my !== token) { c.remove(); return; }
        const t = Math.min(1, (now - t0) / dur), p = path.getPointAtLength(easeIO(t) * len);
        c.setAttribute('cx', p.x); c.setAttribute('cy', p.y);
        c.style.opacity = t > .85 ? String((1 - t) / .15) : '1';
        if (t < 1) requestAnimationFrame(tick); else c.remove();
      };
      requestAnimationFrame(tick);
    }, delay);
  }
  function marker(path, g, cur, last) {
    const id = cur ? 'red' : (last ? (g.classList.contains('blue') ? 'blue' : 'ink') : 'grey');
    path.setAttribute('marker-end', `url(#ah-${id})`);
  }
  function fillPanel() {
    const d = S[step - 1];
    panel.innerHTML = `<p class="k">${esc(d.k)}</p><h2>${esc(d.t)}</h2><p>${esc(d.p)}</p>` +
      (d.num ? `<div class="num"><b>${esc(d.num)}</b><span>${esc(d.numLabel || '')}</span></div>` : '');
    [...panel.children].forEach((c, i) => { c.style.transitionDelay = (i * 60) + 'ms'; });
  }
  function render(first) {
    const my = ++token, forward = step > prev, last = step === total;
    dotsG.innerHTML = '';
    let ei = 0, ni = 0;
    items.forEach(g => {
      const s = +g.dataset.s, vis = s <= step, was = s <= prev, cur = !last && s === step && s > 0;
      const path = g.classList.contains('e') ? g.querySelector('path') : null;
      if (vis && !was && !first) {
        const d = path ? 250 + (ei++) * 140 : (ni++) * 70;
        g.style.transitionDelay = d + 'ms';
        if (path) {
          path.style.transitionDelay = d + 'ms'; path.removeAttribute('marker-end');
          setTimeout(() => { if (my === token) marker(path, g, cur, last); }, reduce ? 0 : d + 600);
          if (forward) runDot(path, d + 520, my);
        }
      } else {
        g.style.transitionDelay = '0ms';
        if (path) { path.style.transitionDelay = '0ms'; if (vis) marker(path, g, cur, last); else path.removeAttribute('marker-end'); }
      }
      g.classList.toggle('off', !vis);
      g.classList.toggle('cur', vis && cur);
      g.classList.toggle('dim', vis && !cur && !last && s > 0);
    });
    camera();
    document.getElementById('count').textContent = `Step ${step} of ${total}`;
    [...nav.children].forEach((b, i) => { b.classList.toggle('on', i + 1 === step); b.classList.toggle('seen', i + 1 < step); });
    document.getElementById('prev').disabled = step === 1;
    document.getElementById('next').disabled = step === total;
    if (first) fillPanel();
    else {
      panel.classList.add('out');
      setTimeout(() => {
        if (my !== token) return;
        fillPanel(); panel.classList.remove('out'); panel.classList.add('pre');
        requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.remove('pre')));
      }, reduce ? 0 : 150);
    }
    prev = step;
  }
  const embedded = parent !== window;
  // In a deck: stepping past the first/last step hands control back to the deck (index.html).
  function go(n) {
    if (embedded && (n < 1 || n > total)) return parent.postMessage({ atEdge: n < 1 ? 'start' : 'end' }, '*');
    n = Math.max(1, Math.min(total, n)); if (n !== step) { step = n; render(false); }
  }
  function key(k) {
    if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'].includes(k)) go(step + 1);
    else if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(k)) go(step - 1);
    else if (k === 'Home') go(1);
    else if (k === 'End') go(total);
    else return false;
    return true;
  }
  document.getElementById('fig').addEventListener('click', () => go(step + 1));
  document.getElementById('prev').addEventListener('click', () => go(step - 1));
  document.getElementById('next').addEventListener('click', () => go(step + 1));
  nav.addEventListener('click', e => { const b = e.target.closest('button'); if (b) go(+b.dataset.i); });
  addEventListener('keydown', e => {
    if (e.target.closest && e.target.closest('button') && (e.key === ' ' || e.key === 'Enter')) return;
    if (!embedded && (e.key === 'f' || e.key === 'F')) { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen?.().catch(() => {}); return; }
    if (embedded) { e.preventDefault(); parent.postMessage({ deckKey: e.key }, '*'); return; }  // the deck decides
    if (key(e.key)) e.preventDefault();
  });
  addEventListener('message', e => {
    const d = e.data || {};
    if (d.storyKey) key(d.storyKey);                                   // a key routed here by the deck
    if (d.storyGo) { step = d.storyGo === 'last' ? total : 1; render(false); }   // entering from behind / ahead
  });
  render(true);
} };
