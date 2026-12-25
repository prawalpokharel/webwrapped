"""Write the slides as one self-contained HTML file.

The page has no links to anything outside itself: no fonts, scripts, images or
analytics. A Content-Security-Policy tag makes the browser enforce that.
"""

from __future__ import annotations

import json
from pathlib import Path

from .cards import THEMES

_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<meta name="referrer" content="no-referrer">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; }
  body {
    background: #05060f; color: #fff; overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    display: flex; align-items: center; justify-content: center;
    -webkit-user-select: none; user-select: none;
  }
  #stage {
    position: relative; height: min(100vh, 177.78vw); width: min(100vw, 56.25vh);
    overflow: hidden; border-radius: min(3vh, 28px); font-size: min(0.52083vh, 0.92593vw);
    box-shadow: 0 30px 120px rgba(0,0,0,.6);
  }
  @media (max-aspect-ratio: 9/16) { #stage { border-radius: 0; } }
  .slide {
    position: absolute; inset: 0; padding: 23em 9em 21em; display: flex;
    flex-direction: column; justify-content: center; opacity: 0; visibility: hidden;
    transition: opacity .45s ease;
  }
  .slide.on { opacity: 1; visibility: visible; }
  .slide::before, .slide::after {
    content: ""; position: absolute; border-radius: 50%; background: rgba(255,255,255,.08);
  }
  .slide::before { width: 70em; height: 70em; right: -24em; top: -24em; }
  .slide::after { width: 64em; height: 64em; left: -28em; bottom: -14em; background: rgba(255,255,255,.05); }
  .slide > * { position: relative; z-index: 1; }
  .eyebrow {
    position: absolute !important; top: 3.4em; left: 2.37em; font-size: 3.8em; font-weight: 800;
    letter-spacing: .14em; text-transform: uppercase; color: var(--accent);
  }
  h1 { font-size: 7.4em; line-height: 1.12; font-weight: 800; margin-bottom: .55em; }
  .big {
    font-weight: 900; line-height: 1.02; color: var(--accent); letter-spacing: -.02em;
    font-size: 23em; white-space: nowrap;
  }
  .big.words { font-size: 12.5em; line-height: 1.08; white-space: normal; }
  .unit { font-size: 6em; font-weight: 800; margin-top: .25em; }
  .lines { margin-top: 4em; }
  .lines p { font-size: 5em; line-height: 1.32; color: rgba(255,255,255,.78); margin-bottom: .45em; }
  .chart { display: flex; align-items: flex-end; gap: .8em; height: 33em; margin-top: 6em; }
  .chart i {
    flex: 1; align-self: flex-end; background: rgba(255,255,255,.3); border-radius: .8em; min-height: 1em;
    transform-origin: bottom; transform: scaleY(0); transition: transform .7s cubic-bezier(.2,.9,.3,1.2);
  }
  .chart i.peak { background: var(--accent); }
  .on .chart i { transform: scaleY(1); }
  .ticks { display: flex; font-size: 3.4em; color: rgba(255,255,255,.7); margin-top: .5em; }
  .ticks span { flex: 1; }
  ol { list-style: none; margin-top: 3.5em; }
  li { margin-bottom: 5em; opacity: 0; transform: translateY(2em); transition: all .5s ease; }
  .on li { opacity: 1; transform: none; }
  .row { display: flex; align-items: baseline; gap: .7em; font-size: 5.8em; font-weight: 800; }
  .rank { color: var(--accent); width: 1em; flex: none; }
  .label { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .value { color: rgba(255,255,255,.75); flex: none; }
  .track { height: 1.25em; border-radius: 1em; background: rgba(255,255,255,.16); margin: 1.9em 0 0 9.9em; overflow: hidden; }
  .track b { display: block; height: 100%; width: 0; border-radius: 1em; background: var(--accent); transition: width .9s ease .2s; }
  li.plain { margin-bottom: 0; padding: 2.6em 0; border-bottom: .18em solid rgba(255,255,255,.2); }
  li.plain .label { font-weight: 400; font-size: .9em; color: rgba(255,255,255,.75); }
  li.plain .value { color: #fff; }
  .note { font-size: 4.4em; color: rgba(255,255,255,.75); margin-top: -0.5em; }
  .footer { position: absolute !important; left: 9em; bottom: 6em; }
  .footer strong { display: block; font-size: 3.8em; margin-bottom: .2em; }
  .footer span { font-size: 3.4em; color: rgba(255,255,255,.66); }
  #bars { position: absolute; z-index: 5; top: 5em; left: 5em; right: 5em; display: flex; gap: 1.2em; }
  #bars div { flex: 1; height: .9em; border-radius: 1em; background: rgba(255,255,255,.28); overflow: hidden; }
  #bars b { display: block; height: 100%; width: 0; background: #fff; }
  #hint {
    position: fixed; bottom: 16px; left: 16px; width: calc((100vw - 56.25vh) / 2 - 32px);
    font-size: 13px; line-height: 1.5; color: rgba(255,255,255,.45); pointer-events: none;
  }
  @media (max-aspect-ratio: 1/1) { #hint { display: none; } }
  @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
</head>
<body>
<main id="stage" aria-live="polite"><div id="bars"></div></main>
<p id="hint">Click or press the arrow keys to move. Space pauses.</p>
<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  var data = JSON.parse(document.getElementById('data').textContent);
  var stage = document.getElementById('stage');
  var bars = document.getElementById('bars');
  var SECONDS = 6, slides = [], fills = [], at = 0, started = 0, elapsed = 0, paused = false;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function rgb(c) { return 'rgb(' + c.join(',') + ')'; }

  data.slides.forEach(function (s) {
    var theme = data.themes[s.key] || data.themes.intro;
    var sec = el('section', 'slide');
    sec.style.background = 'linear-gradient(180deg,' + rgb(theme[0]) + ',' + rgb(theme[1]) + ')';
    sec.style.setProperty('--accent', rgb(theme[2]));
    sec.appendChild(el('div', 'eyebrow', s.eyebrow));
    sec.appendChild(el('h1', '', s.title));
    if (s.big) {
      var numeric = /^[\d,]+$/.test(s.big);
      var big = el('div', 'big' + (/^[\d,:.]+( [ap]m)?$/.test(s.big) ? '' : ' words'), s.big);
      if (numeric) big.dataset.count = s.big.replace(/,/g, '');
      sec.appendChild(big);
      if (s.unit) sec.appendChild(el('div', 'unit', s.unit));
    }
    if (s.lines.length) {
      var lines = el('div', 'lines');
      s.lines.forEach(function (t) { lines.appendChild(el('p', '', t)); });
      sec.appendChild(lines);
    }
    if (s.hours) {
      var chart = el('div', 'chart'), top = Math.max.apply(null, s.hours) || 1;
      s.hours.forEach(function (n, h) {
        var bar = el('i', h === s.peak ? 'peak' : '');
        bar.style.height = Math.max(3, 100 * n / top) + '%';
        bar.style.transitionDelay = (h * 25) + 'ms';
        chart.appendChild(bar);
      });
      sec.appendChild(chart);
      var ticks = el('div', 'ticks');
      ['12 am', '6 am', '12 pm', '6 pm'].forEach(function (t) { ticks.appendChild(el('span', '', t)); });
      sec.appendChild(ticks);
    }
    if (s.items.length) {
      var list = el('ol');
      s.items.forEach(function (item, i) {
        var ranked = item.frac !== null;
        var li = el('li', ranked ? '' : 'plain');
        li.style.transitionDelay = (150 + i * 120) + 'ms';
        var row = el('div', 'row');
        if (ranked) row.appendChild(el('span', 'rank', String(i + 1)));
        row.appendChild(el('span', 'label', item.label));
        row.appendChild(el('span', 'value', item.value));
        li.appendChild(row);
        if (ranked) {
          var track = el('div', 'track'), fill = el('b');
          fill.dataset.width = Math.max(3, 100 * item.frac) + '%';
          track.appendChild(fill);
          li.appendChild(track);
        }
        list.appendChild(li);
      });
      sec.appendChild(list);
    }
    if (s.note) sec.appendChild(el('p', 'note', s.note));
    var foot = el('div', 'footer');
    foot.appendChild(el('strong', '', 'webwrapped'));
    foot.appendChild(el('span', '', s.footer));
    sec.appendChild(foot);
    stage.appendChild(sec);
    slides.push(sec);
    var seg = el('div'), fill2 = el('b');
    seg.appendChild(fill2); bars.appendChild(seg); fills.push(fill2);
  });

  function countUp(node) {
    var target = +node.dataset.count, t0 = performance.now();
    (function tick(now) {
      var p = Math.min(1, (now - t0) / 900), eased = 1 - Math.pow(1 - p, 3);
      node.textContent = Math.round(target * eased).toLocaleString('en-US');
      if (p < 1 && node.closest('.on')) requestAnimationFrame(tick);
      else node.textContent = target.toLocaleString('en-US');
    })(t0);
  }

  function show(i) {
    at = Math.max(0, Math.min(slides.length - 1, i));
    slides.forEach(function (s, n) {
      s.classList.toggle('on', n === at);
      fills[n].style.width = n < at ? '100%' : '0';
      s.querySelectorAll('.track b').forEach(function (b) { b.style.width = n === at ? b.dataset.width : '0'; });
    });
    slides[at].querySelectorAll('[data-count]').forEach(countUp);
    started = performance.now(); elapsed = 0;
  }

  function frame(now) {
    if (!paused) {
      var p = (elapsed + now - started) / (SECONDS * 1000);
      fills[at].style.width = Math.min(100, p * 100) + '%';
      if (p >= 1 && at < slides.length - 1) show(at + 1);
    }
    requestAnimationFrame(frame);
  }

  function pause(on) {
    if (on === paused) return;
    var now = performance.now();
    if (on) elapsed += now - started; else started = now;
    paused = on;
  }

  stage.addEventListener('click', function (e) {
    var box = stage.getBoundingClientRect();
    show(at + ((e.clientX - box.left) < box.width * 0.3 ? -1 : 1));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowRight' || e.key === 'Enter') show(at + 1);
    else if (e.key === 'ArrowLeft') show(at - 1);
    else if (e.key === ' ') { e.preventDefault(); pause(!paused); }
  });
  document.addEventListener('visibilitychange', function () { pause(document.hidden); });

  // Shrink a long number until it fits on one line.
  document.querySelectorAll('.big:not(.words)').forEach(function (node) {
    var size = 23;
    while (size > 8 && node.scrollWidth > node.clientWidth) {
      size -= 1; node.style.fontSize = size + 'em';
    }
  });

  if (slides.length) { show(0); requestAnimationFrame(frame); }
})();
</script>
</body>
</html>
"""


def render_story(slides: list[dict], title: str = "Web Wrapped") -> str:
    """Return the full HTML page for a list of slides."""
    payload = {
        "slides": slides,
        "themes": {key: [list(colour) for colour in theme] for key, theme in THEMES.items()},
    }
    # "<" is escaped so text from a page title or search can never close the
    # script block.
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;")
    return _TEMPLATE.replace("__TITLE__", safe_title).replace("__DATA__", data)


def save_story(slides: list[dict], path: Path, title: str = "Web Wrapped") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_story(slides, title), encoding="utf-8")
    return path
