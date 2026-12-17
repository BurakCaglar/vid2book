(function () {
'use strict';
var DATA = JSON.parse(document.getElementById('data').textContent);
var UI = DATA.ui, S = DATA.sections, IDX = {}, ART = {}, PAGES = {};
S.forEach(function (s, i) { IDX[s.id] = i; });
var root = document.documentElement;

/* ---------- helpers ---------- */
function $(q, r) { return (r || document).querySelector(q); }
function $$(q, r) { return Array.prototype.slice.call((r || document).querySelectorAll(q)); }
function el(tag, cls, text) {
  var n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}
function btn(cls, text, label) {
  var b = el('button', cls, text);
  b.type = 'button';
  if (label) b.setAttribute('aria-label', label);
  return b;
}
function t(key, vals) {
  var s = UI[key] != null ? UI[key] : key;
  if (vals) Object.keys(vals).forEach(function (k) { s = s.split('{' + k + '}').join(vals[k]); });
  return s;
}
function norm(s) {
  try { return s.toLocaleLowerCase(DATA.lang); } catch (e) { return s.toLowerCase(); }
}
function dec(s) { try { return decodeURIComponent(s); } catch (e) { return s; } }
function store(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* private mode */ } }
function load(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
function loadJson(key) {
  try { var v = JSON.parse(load(key) || '{}'); return v && typeof v === 'object' ? v : {}; } catch (e) { return {}; }
}
function isWeb(u) { return /^https?:\/\//i.test(u); }
function isFile(u) { return /^file:\/\//i.test(u); }
/* vid2book serve puts local media next to the language folders, so the path is relative */
var MEDIA = '../_media/';
function mediaBase(key) { return MEDIA + encodeURIComponent(key.slice(0, key.lastIndexOf('@'))); }
function mediaUrl(key, fileUrl) {
  var hash = fileUrl.indexOf('#');
  return mediaBase(key) + (hash < 0 ? '' : fileUrl.slice(hash));
}

$$('article.section').forEach(function (a) { ART[a.dataset.id] = a; });
$$('article.page').forEach(function (a) { PAGES[a.dataset.route] = a; });
var home = $('#v-home'), searchView = $('#v-search');

var READ_KEY = 'v2b:read:' + DATA.bookKey, QUIZ_KEY = 'v2b:quiz:' + DATA.bookKey;
var read = loadJson(READ_KEY), quiz = loadJson(QUIZ_KEY);
var QSTATE_KEY = 'v2b:qstate:' + DATA.bookKey, NOTES_KEY = 'v2b:notes:' + DATA.bookKey;
var REVIEW_KEY = 'v2b:review:' + DATA.bookKey, POS_KEY = 'v2b:pos:' + DATA.bookKey;
var qstate = loadJson(QSTATE_KEY), review = loadJson(REVIEW_KEY), VIEW = loadJson('v2b:view');
var notes = loadJson(NOTES_KEY);
['highlights', 'cards', 'bookmarks'].forEach(function (k) { if (!Array.isArray(notes[k])) notes[k] = []; });
function saveNotes() { store(NOTES_KEY, JSON.stringify(notes)); refreshBadges(); }
function uid() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }
function today() { var d = new Date(); return Math.floor((d.getTime() - d.getTimezoneOffset() * 60000) / 86400000); }
function isSec(id) { return typeof id === 'string' && Object.prototype.hasOwnProperty.call(IDX, id); }
function paged() { return root.getAttribute('data-layout') === 'paged'; }

/* search text is taken before any DOM enhancement */
var TEXT = S.map(function (s) {
  var b = ART[s.id] && $('.sec-body', ART[s.id]);
  return b ? b.textContent.replace(/\s+/g, ' ') : '';
});

/* ---------- theme ---------- */
function setTheme(name) {
  root.setAttribute('data-theme', name);
  store('v2b:theme', name);
  $$('.theme-btn').forEach(function (b) {
    b.textContent = name === 'dark' ? '☀ ' + t('theme_light') : '☾ ' + t('theme_dark');
  });
}
$$('.theme-btn').forEach(function (b) {
  b.addEventListener('click', function () {
    setTheme(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
  });
});
setTheme(root.getAttribute('data-theme'));

/* ---------- reveal a node that sits inside collapsed parts ---------- */
function reveal(node) {
  var art = node && node.closest && node.closest('article.section'), pg = pageOf(node);
  if (art && pg !== null && String(pg) !== art.dataset.page) setPage(art, pg);
  var n = node;
  while (n && n !== document.body) {
    if (n.tagName === 'DETAILS') n.open = true;
    if (n.classList && n.classList.contains('is-collapsed')) {
      n.classList.remove('is-collapsed');
      var tg = n.querySelector(':scope > .sub-head > .sub-toggle');
      if (tg) tg.setAttribute('aria-expanded', 'true');
    }
    n = n.parentNode;
  }
}

/* ---------- compact layout: collapsed blocks ---------- */
function foldWrap(target, kind, nodes, extra) {
  var d = el('details', 'fold fold-' + kind);
  d.dataset.fold = kind;
  if (extra) d.classList.add('is-extra');
  var s = el('summary');
  nodes.forEach(function (n) { s.appendChild(n); });
  target.parentNode.insertBefore(d, target);
  d.appendChild(s);
  d.appendChild(target);
  return d;
}
function headNodes(head) {
  return head ? Array.prototype.slice.call(head.childNodes).map(function (n) { return n.cloneNode(true); }) : [];
}
$$('aside.block-supplement').forEach(function (b) {
  var nodes = headNodes($('.block-head', b));
  nodes.push(el('span', 'fold-note', t('supplement_note')));
  foldWrap(b, 'supplement', nodes, true);
});
$$('section.lb[data-origin=model]').forEach(function (b) {
  if (b.classList.contains('lb-correction') || b.parentNode.classList.contains('fold')) return;
  foldWrap(b, 'supplement', headNodes($('.lb-head', b)), true);
});
$$('aside.block-pitfall').forEach(function (b) {
  foldWrap(b, 'pitfall', headNodes($('.block-head', b)), false);
});
$$('section.lb-exercise').forEach(function (b) {
  if (b.parentNode.classList.contains('fold')) return;
  foldWrap(b, 'exercise', headNodes($('.lb-head', b)), true);
});
$$('section.lb-quiz').forEach(function (b) {
  if (b.parentNode.classList.contains('fold')) return;
  var n = $$('.q', b).length, lab = $('.lb-label', b);
  var nodes = [lab ? lab.cloneNode(true) : el('span', 'lb-label', t('quiz'))];
  nodes.push(el('span', 'fold-count', t(n === 1 ? 'quiz_count_one' : 'quiz_count_many', { n: n })));
  nodes.push(el('span', 'fold-score'));
  foldWrap(b, 'quiz', nodes, true);
});
$$('.sec-body table').forEach(function (tb) {
  var rows = $$('tbody tr', tb).length || tb.rows.length;
  if (rows <= 8) return;
  var cols = $$('thead th', tb).map(function (c) { return c.textContent.trim(); }).filter(Boolean).join(', ');
  var target = tb.parentNode.classList.contains('table-wrap') ? tb.parentNode : tb;
  foldWrap(target, 'table', [document.createTextNode(t('table_summary', { columns: cols, n: rows }))], false);
});

/* ---------- compact layout: collapsible ## subsections ---------- */
$$('article.section .sec-body').forEach(function (body) {
  var kids = Array.prototype.slice.call(body.children), cur = null;
  kids.forEach(function (k) {
    if (k.tagName === 'H2') {
      var sec = el('div', 'sub-section'), head = el('div', 'sub-head');
      var tg = btn('sub-toggle', '', t('collapse'));
      tg.setAttribute('aria-expanded', 'true');
      body.insertBefore(sec, k);
      head.appendChild(k); head.appendChild(tg); sec.appendChild(head);
      cur = el('div', 'sub-body'); sec.appendChild(cur);
      tg.addEventListener('click', function () {
        var c = sec.classList.toggle('is-collapsed');
        tg.setAttribute('aria-expanded', c ? 'false' : 'true');
        tg.setAttribute('aria-label', t(c ? 'expand' : 'collapse'));
      });
    } else if (cur) cur.appendChild(k);
  });
});
function foldAll(open) {
  var art = $('.view.is-current');
  if (!art) return;
  $$('.sub-section', art).forEach(function (s) {
    s.classList.toggle('is-collapsed', !open);
    var tg = $('.sub-toggle', s);
    tg.setAttribute('aria-expanded', open ? 'true' : 'false');
    tg.setAttribute('aria-label', t(open ? 'collapse' : 'expand'));
  });
  $$('details.fold, details.block-deep-dive', art).forEach(function (d) { d.open = open; });
}
$('#expand-all').addEventListener('click', function () { foldAll(true); });
$('#collapse-all').addEventListener('click', function () { foldAll(false); });

/* ---------- reading modes ---------- */
/* The one place that decides what is core and what is extra. Each collapsible kind has
   a state per reading mode: open, closed (a one-line header the reader can open) or
   hidden (left out of that mode). Kinds not listed (objectives, summary, diagram,
   stepper, correction, tables of up to 8 rows) are core: never wrapped, never
   collapsed. Corrections are never hidden or collapsed. `table` is a table longer
   than 8 rows. */
var POLICY = {
  quiz:        { short: 'closed', normal: 'closed', deep: 'open' },
  exercise:    { short: 'hidden', normal: 'closed', deep: 'open' },
  supplement:  { short: 'hidden', normal: 'closed', deep: 'open' },
  'deep-dive': { short: 'hidden', normal: 'closed', deep: 'open' },
  pitfall:     { short: 'closed', normal: 'closed', deep: 'open' },
  table:       { short: 'closed', normal: 'closed', deep: 'open' }
};
function applyPolicy(m) {
  $$('details.fold, details.block-deep-dive').forEach(function (d) {
    var p = POLICY[d.dataset.fold || 'deep-dive'];
    if (!p) return;
    d.open = p[m] === 'open';
    d.hidden = p[m] === 'hidden';
  });
}
function setMode(m) {
  root.setAttribute('data-mode', m);
  store('v2b:mode', m);
  $$('.mode-btn').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.mode === m ? 'true' : 'false'); });
  applyPolicy(m);
}
$$('.mode-btn').forEach(function (b) { b.addEventListener('click', function () { setMode(b.dataset.mode); }); });
setMode(root.getAttribute('data-mode'));

/* ---------- related code: adjacent titled snippets become tabs ---------- */
var tabSeq = 0;
$$('pre.code[data-title]').forEach(function (pre) {
  if (pre.closest('.code-tabs')) return;
  var group = [pre], nx = pre.nextElementSibling;
  while (nx && nx.matches('pre.code[data-title]')) { group.push(nx); nx = nx.nextElementSibling; }
  if (group.length < 2) return;
  var box = el('div', 'code-tabs'), bar = el('div', 'code-tabs-bar'), gid = 'ct' + (++tabSeq);
  bar.setAttribute('role', 'tablist');
  bar.setAttribute('aria-label', t('code_tabs'));
  pre.parentNode.insertBefore(box, pre);
  box.appendChild(bar);
  var tabs = group.map(function (p, i) {
    var b = btn('code-tab', p.dataset.title), panel = el('div', 'code-panel');
    b.setAttribute('role', 'tab'); b.id = gid + '-t' + i;
    panel.setAttribute('role', 'tabpanel'); panel.id = gid + '-p' + i;
    panel.setAttribute('aria-labelledby', b.id); b.setAttribute('aria-controls', panel.id);
    panel.appendChild(p); box.appendChild(panel); bar.appendChild(b);
    return [b, panel];
  });
  function pick(k, focus) {
    tabs.forEach(function (tp, i) {
      tp[0].setAttribute('aria-selected', i === k ? 'true' : 'false');
      tp[0].tabIndex = i === k ? 0 : -1;
      tp[1].hidden = i !== k;
    });
    if (focus) tabs[k][0].focus();
  }
  tabs.forEach(function (tp, i) {
    tp[0].addEventListener('click', function () { pick(i); });
    tp[0].addEventListener('keydown', function (e) {
      var d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (root.dir === 'rtl') d = -d;
      if (d) { e.preventDefault(); e.stopPropagation(); pick((i + d + tabs.length) % tabs.length, true); }
    });
  });
  pick(0);
});

/* ---------- code: copy, long blocks, full screen ---------- */
function copyText(text, button) {
  var label = button.textContent;
  function done() { button.textContent = t('copied'); setTimeout(function () { button.textContent = label; }, 1500); }
  function fallback() {
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) { /* ignore */ }
    ta.remove();
  }
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fallback);
  else fallback();
}
var codeview = $('#codeview');
function closeCodeview() { if (!codeview.hidden) { codeview.hidden = true; $('#codeview-body').replaceChildren(); } }
$('#codeview-close').addEventListener('click', closeCodeview);
$$('pre.code').forEach(function (pre) {
  var code = $('code', pre) || pre;
  var lines = code.textContent.replace(/\n$/, '').split('\n').length;
  var tools = el('div', 'code-tools');
  var copy = btn('', t('copy'));
  copy.addEventListener('click', function () { copyText(code.textContent, copy); });
  tools.appendChild(copy);
  if (lines > 15) {
    var full = btn('', '⤢', t('code_fullscreen'));
    full.title = t('code_fullscreen');
    full.addEventListener('click', function () {
      var c = pre.cloneNode(true);
      var tl = $('.code-tools', c); if (tl) tl.remove();
      c.classList.remove('is-clipped');
      $('#codeview-body').replaceChildren(c);
      codeview.hidden = false;
      $('#codeview-close').focus();
    });
    tools.appendChild(full);
    pre.classList.add('is-clipped');
    var more = btn('code-more', t('code_expand', { n: lines }));
    more.setAttribute('aria-expanded', 'false');
    more.addEventListener('click', function () {
      var clipped = pre.classList.toggle('is-clipped');
      more.textContent = clipped ? t('code_expand', { n: lines }) : t('code_collapse');
      more.setAttribute('aria-expanded', clipped ? 'false' : 'true');
    });
    pre.parentNode.insertBefore(more, pre.nextSibling);
  }
  pre.appendChild(tools);
});

/* ---------- quizzes ---------- */
function recordResult(li, ok) {
  if (ok) quiz[li.id] = 1; else if (quiz[li.id] !== 1) quiz[li.id] = 0;
  store(QUIZ_KEY, JSON.stringify(quiz));
  updateScore(li.closest('.lb-quiz'));
  refreshBadges();
}
function updateScore(block) {
  if (!block) return;
  var qs = $$('.q', block), n = 0, any = false;
  qs.forEach(function (q) { if (quiz[q.id] === 1) n++; if (q.id in quiz) any = true; });
  var fs = block.parentNode.classList.contains('fold') ? $('.fold-score', block.parentNode) : null;
  if (fs) fs.textContent = any ? n + '/' + qs.length : '';
  var s = $('.quiz-score', block);
  if (!any) { if (s) s.remove(); return; }
  if (!s) { s = el('span', 'quiz-score'); $('.lb-head', block).appendChild(s); }
  s.textContent = t('quiz_score', { n: n, total: qs.length });
}
function norms(list) { return list.map(function (x) { return norm(String(x).trim()); }); }

/* open questions: optional notes first, then the reader grades themselves after the reveal */
function initOpen(li, details, st, save) {
  var id = li.id + '-note', write = el('div', 'q-write q-actions');
  var lab = el('label', 'q-write-label', t('open_write'));
  var ta = el('textarea');
  ta.id = id; ta.rows = 3; ta.spellcheck = false;
  ta.value = typeof st.x === 'string' ? st.x : '';
  ta.addEventListener('input', function () { st.x = ta.value; save(); });
  lab.htmlFor = id;
  write.appendChild(lab); write.appendChild(ta);
  li.insertBefore(write, details || null);
  if (!details) return;
  var assess = el('div', 'q-assess q-actions'), ask = el('span', 'q-assess-ask', t('open_assess'));
  var knew = btn('btn q-knew', t('open_knew')), not = btn('btn q-notyet', t('open_not_yet'));
  [ask, knew, not].forEach(function (n) { assess.appendChild(n); });
  assess.hidden = !details.open;
  function mark() {
    knew.setAttribute('aria-pressed', quiz[li.id] === 1 ? 'true' : 'false');
    not.setAttribute('aria-pressed', quiz[li.id] === 0 ? 'true' : 'false');
  }
  knew.addEventListener('click', function () { recordResult(li, true); mark(); });
  not.addEventListener('click', function () { delete quiz[li.id]; recordResult(li, false); mark(); });
  details.addEventListener('toggle', function () { assess.hidden = !details.open; });
  details.parentNode.insertBefore(assess, details.nextSibling);
  mark();
}

function initQuestion(li) {
  var type = li.dataset.type, details = $('details.q-answer', li);
  var fb = el('p', 'q-feedback'), actions = el('div', 'q-actions'), check = null, done = false;
  /* what the reader has done so far survives a reload */
  var st = qstate[li.id] && typeof qstate[li.id] === 'object' ? qstate[li.id] : {};
  function save() { qstate[li.id] = st; store(QSTATE_KEY, JSON.stringify(qstate)); }
  function ints(a) { return Array.isArray(a) ? a.filter(function (x) { return typeof x === 'number'; }) : []; }
  fb.setAttribute('role', 'status');
  fb.setAttribute('aria-live', 'polite');
  function say(text, ok) { fb.textContent = text; fb.className = 'q-feedback' + (ok === true ? ' ok' : ok === false ? ' no' : ''); }
  function finish(ok, text) { done = true; say(text, ok); recordResult(li, ok); if (check) check.disabled = true; if (ok) { st.d = 1; save(); } }
  function needsCheck(fn) {
    check = btn('btn', t('quiz_check'));
    check.addEventListener('click', function () { if (!done) fn(); });
    actions.appendChild(check);
  }
  var giveUp = function () {};

  if (type === 'mcq' || type === 'code') {
    var ul = $('.q-options', li), multi = ul.dataset.multi === 'true', opts = $$('.q-option', ul);
    var lock = function () {
      done = true;
      opts.forEach(function (o) {
        o.classList.add('is-locked', 'show-why');
        o.classList.remove('is-selected');
        if (o.dataset.correct === 'true') o.classList.add('is-right');
        o.tabIndex = -1;
      });
      if (check) check.disabled = true;
    };
    opts.forEach(function (o) {
      o.tabIndex = 0;
      o.setAttribute('role', multi ? 'checkbox' : 'button');
      if (multi) o.setAttribute('aria-checked', 'false');
      var act = function () {
        if (done) return;
        if (multi) {
          var on = o.classList.toggle('is-selected');
          o.setAttribute('aria-checked', on ? 'true' : 'false');
          say('');
          st.s = opts.map(function (x, i) { return x.classList.contains('is-selected') ? i : -1; }).filter(function (i) { return i >= 0; });
          save();
          return;
        }
        if (o.classList.contains('is-wrong')) return;
        if (o.dataset.correct === 'true') { lock(); finish(true, t('quiz_correct')); }
        else {
          o.classList.add('is-wrong', 'show-why'); say(t('quiz_wrong'), false); recordResult(li, false);
          st.w = ints(st.w).concat([opts.indexOf(o)]); save();
        }
      };
      o.addEventListener('click', act);
      o.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); act(); }
      });
    });
    ints(st.w).forEach(function (i) { if (opts[i] && !multi) opts[i].classList.add('is-wrong', 'show-why'); });
    if (multi) ints(st.s).forEach(function (i) { if (opts[i]) { opts[i].classList.add('is-selected'); opts[i].setAttribute('aria-checked', 'true'); } });
    if (multi) needsCheck(function () {
      var ok = opts.every(function (o) { return o.classList.contains('is-selected') === (o.dataset.correct === 'true'); });
      if (ok) { lock(); finish(true, t('quiz_correct')); } else { say(t('quiz_wrong_multi'), false); recordResult(li, false); }
    });
    giveUp = lock;
  } else if (type === 'ordering') {
    var ol = $('.q-items', li), items = $$('.q-item', ol);
    var refresh = function () {
      var cur = $$('.q-item', ol);
      cur.forEach(function (it, i) { $('.q-up', it).disabled = i === 0; $('.q-down', it).disabled = i === cur.length - 1; });
      cur.forEach(function (it) { it.classList.remove('is-right', 'is-wrong'); });
    };
    var saveOrder = function () { st.o = $$('.q-item', ol).map(function (it) { return Number(it.dataset.position); }); save(); };
    var order = ints(st.o);
    if (order.length === items.length) {
      order.forEach(function (pos) {
        var it = items.filter(function (x) { return Number(x.dataset.position) === pos; })[0];
        if (it) ol.appendChild(it);
      });
    }
    items.forEach(function (it) {
      var text = el('span', 'q-item-text');
      while (it.firstChild) text.appendChild(it.firstChild);
      /* the grip drags with mouse or touch; the buttons do the same from the keyboard */
      var grip = el('span', 'q-grip', '⠿');
      grip.setAttribute('aria-hidden', 'true');
      grip.title = t('drag_reorder');
      var up = btn('q-move q-up', '▲', t('move_up')), down = btn('q-move q-down', '▼', t('move_down'));
      it.appendChild(grip); it.appendChild(text); it.appendChild(up); it.appendChild(down);
      up.addEventListener('click', function () {
        if (done || !it.previousElementSibling) return;
        ol.insertBefore(it, it.previousElementSibling); refresh(); say(''); saveOrder();
        (up.disabled ? down : up).focus();
      });
      down.addEventListener('click', function () {
        if (done || !it.nextElementSibling) return;
        ol.insertBefore(it.nextElementSibling, it); refresh(); say(''); saveOrder();
        (down.disabled ? up : down).focus();
      });
      grip.addEventListener('pointerdown', function (e) {
        if (done || e.button) return;
        e.preventDefault();
        try { grip.setPointerCapture(e.pointerId); } catch (err) { /* old browsers */ }
        it.classList.add('is-dragging');
        function move(ev) {
          var prev = it.previousElementSibling, next = it.nextElementSibling;
          if (prev && ev.clientY < prev.getBoundingClientRect().top + prev.offsetHeight / 2) ol.insertBefore(it, prev);
          else if (next && ev.clientY > next.getBoundingClientRect().top + next.offsetHeight / 2) ol.insertBefore(next, it);
        }
        function end() {
          grip.removeEventListener('pointermove', move);
          grip.removeEventListener('pointerup', end);
          grip.removeEventListener('pointercancel', end);
          it.classList.remove('is-dragging');
          refresh(); say(''); saveOrder();
        }
        grip.addEventListener('pointermove', move);
        grip.addEventListener('pointerup', end);
        grip.addEventListener('pointercancel', end);
      });
    });
    refresh();
    var lockOrder = function () { done = true; $$('.q-move', ol).forEach(function (b) { b.disabled = true; }); };
    needsCheck(function () {
      var cur = $$('.q-item', ol), good = 0;
      cur.forEach(function (it, i) {
        var ok = Number(it.dataset.position) === i;
        it.classList.toggle('is-right', ok); it.classList.toggle('is-wrong', !ok);
        if (ok) good++;
      });
      if (good === cur.length) { lockOrder(); finish(true, t('quiz_correct')); }
      else { say(t('quiz_partial', { n: good, total: cur.length }), false); recordResult(li, false); }
    });
    giveUp = function () {
      $$('.q-item', ol).sort(function (a, b) { return a.dataset.position - b.dataset.position; })
        .forEach(function (it) { ol.appendChild(it); it.classList.add('is-right'); });
      lockOrder(); done = true; if (check) check.disabled = true;
    };
  } else if (type === 'matching') {
    var left = $$('.q-left > li', li), right = $$('.q-right > li', li), selects = [];
    left.forEach(function (it) {
      var text = el('span', 'q-left-text');
      while (it.firstChild) text.appendChild(it.firstChild);
      var sel = el('select');
      sel.setAttribute('aria-label', text.textContent.trim());
      var ph = el('option', '', t('match_choose')); ph.value = ''; sel.appendChild(ph);
      right.forEach(function (r) { var o = el('option', '', r.textContent.trim()); o.value = r.dataset.key; sel.appendChild(o); });
      sel.addEventListener('change', function () {
        it.classList.remove('is-right', 'is-wrong'); say('');
        st.m = selects.map(function (p) { return p[1].value; }); save();
      });
      it.appendChild(text); it.appendChild(sel); selects.push([it, sel]);
    });
    if (Array.isArray(st.m)) selects.forEach(function (p, i) {
      var v = st.m[i];
      if (typeof v === 'string' && $$('option', p[1]).some(function (o) { return o.value === v; })) p[1].value = v;
    });
    needsCheck(function () {
      var good = 0;
      selects.forEach(function (p) {
        var ok = p[1].value === p[0].dataset.key;
        p[0].classList.toggle('is-right', ok); p[0].classList.toggle('is-wrong', !ok);
        if (ok) good++;
      });
      if (good === selects.length) { selects.forEach(function (p) { p[1].disabled = true; }); finish(true, t('quiz_correct')); }
      else { say(t('quiz_partial', { n: good, total: selects.length }), false); recordResult(li, false); }
    });
    giveUp = function () {
      selects.forEach(function (p) { p[1].value = p[0].dataset.key; p[1].disabled = true; p[0].classList.remove('is-wrong'); p[0].classList.add('is-right'); });
      done = true; if (check) check.disabled = true;
    };
  } else if (type === 'cloze') {
    var inputs = [];
    $$('.q-gap', li).forEach(function (g) {
      var inp = el('input'), answers = [];
      try { answers = JSON.parse(g.dataset.answers || '[]'); } catch (e) { answers = []; }
      inp.type = 'text';
      inp.size = Math.max(4, Number(g.dataset.size) || 4);
      inp.autocomplete = 'off'; inp.spellcheck = false;
      inp.setAttribute('autocapitalize', 'off');
      inp.setAttribute('aria-label', g.getAttribute('aria-label') || '');
      inp.addEventListener('input', function () {
        inp.classList.remove('is-right', 'is-wrong'); say('');
        st.v = inputs.map(function (p) { return p[0].value; }); save();
      });
      if (Array.isArray(st.v) && typeof st.v[inputs.length] === 'string') inp.value = st.v[inputs.length];
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter' && check) check.click(); });
      g.parentNode.replaceChild(inp, g);
      inputs.push([inp, answers]);
    });
    needsCheck(function () {
      var good = 0;
      inputs.forEach(function (p) {
        var ok = norms(p[1]).indexOf(norm(p[0].value.trim())) >= 0 && p[0].value.trim() !== '';
        p[0].classList.toggle('is-right', ok); p[0].classList.toggle('is-wrong', !ok);
        if (ok) good++;
      });
      if (good === inputs.length) { inputs.forEach(function (p) { p[0].readOnly = true; }); finish(true, t('quiz_correct')); }
      else { say(t('quiz_partial', { n: good, total: inputs.length }), false); recordResult(li, false); }
    });
    giveUp = function () {
      inputs.forEach(function (p) { p[0].value = p[1][0] || ''; p[0].readOnly = true; p[0].classList.remove('is-wrong'); p[0].classList.add('is-right'); });
      done = true; if (check) check.disabled = true;
    };
  }
  if (type === 'open') { initOpen(li, details, st, save); return; }
  actions.appendChild(fb);
  li.insertBefore(actions, details || null);
  /* the reader opening the answer is giving up: show everything, count it as missed */
  var summary = details && $('summary', details);
  if (summary) summary.addEventListener('click', function () {
    if (!details.open && !done) {
      giveUp(); done = true; st.g = 1; save();
      if (!(li.id in quiz)) recordResult(li, false);
    }
  });
  if (st.d) { giveUp(); done = true; say(t('quiz_correct'), true); }
  else if (st.g) { giveUp(); done = true; }
}
/* review cards are copied from the questions before the script changes them */
function cleanClone(n) {
  var c = n.cloneNode(true);
  if (c.removeAttribute) c.removeAttribute('id');
  if (c.querySelectorAll) $$('[id]', c).forEach(function (x) { x.removeAttribute('id'); });
  return c;
}
var RV = [];
$$('article.section .lb-quiz .q').forEach(function (li) {
  var art = li.closest('article.section'), copy = cleanClone(li), front = el('div', 'rv-front q');
  var ans = $('details.q-answer', li), back = el('div', 'rv-back-body');
  $$('details.q-answer, .q-why', copy).forEach(function (x) { x.remove(); });
  $$('.q-gap', copy).forEach(function (g) { g.replaceWith(document.createTextNode(' _____ ')); });
  while (copy.firstChild) front.appendChild(copy.firstChild);
  if (ans) Array.prototype.slice.call(ans.childNodes).forEach(function (n) { if (n.tagName !== 'SUMMARY') back.appendChild(cleanClone(n)); });
  RV.push({ id: 'q:' + li.id, kind: 'question', sec: art.dataset.id, qid: li.id, front: front, back: back });
});
/* a term without a recorded section belongs to the first section that uses it */
function firstMention(g) {
  var names = [g.rendering, g.term].map(function (x) { return norm(String(x || '').trim()); }).filter(Boolean);
  for (var i = 0; i < S.length; i++) {
    var text = norm(TEXT[i]);
    if (names.some(function (n) { return text.indexOf(n) >= 0; })) return S[i].id;
  }
  return '';
}
DATA.glossary.forEach(function (g) {
  var front = el('div', 'rv-front'), back = el('div', 'rv-back-body');
  front.appendChild(el('p', 'rv-term', g.rendering + (norm(g.term) !== norm(g.rendering) ? ' (' + g.term + ')' : '')));
  back.appendChild(el('p', '', g.definition));
  RV.push({ id: 't:' + g.term, kind: 'term', sec: g.section || firstMention(g), front: front, back: back });
});
$$('.lb-quiz .q').forEach(initQuestion);
$$('.lb-quiz').forEach(updateScore);

/* ---------- step-through ---------- */
$$('div.lb-stepper').forEach(function (box) {
  var steps = $$('.lb-step', box), fig = $('figure.lb-diagram', box), cur = 0, all = false;
  if (steps.length < 2) return;
  var bar = el('div', 'step-bar');
  var prev = btn('btn', '←', t('step_prev')), next = btn('btn', '→', t('step_next'));
  var count = el('span', 'step-count'), toggle = btn('btn', '');
  if (root.dir === 'rtl') { prev.textContent = '→'; next.textContent = '←'; }
  count.setAttribute('aria-live', 'polite');
  [prev, count, next, toggle].forEach(function (n) { bar.appendChild(n); });
  box.insertBefore(bar, $('.lb-steps', box));
  function render() {
    steps.forEach(function (s, i) { s.hidden = !all && i !== cur; });
    var ids = all ? [] : (steps[cur].dataset.focus || '').split(/\s+/).filter(Boolean);
    if (fig) {
      $$('[data-node]', fig).forEach(function (n) { n.classList.toggle('is-focus', ids.indexOf(n.getAttribute('data-node')) >= 0); });
      fig.classList.toggle('has-focus', ids.length > 0);
    }
    count.textContent = t('step_of', { n: cur + 1, total: steps.length });
    count.hidden = all;
    prev.disabled = all || cur === 0; next.disabled = all || cur === steps.length - 1;
    prev.hidden = next.hidden = all;
    toggle.textContent = all ? t('steps_show_one') : t('steps_show_all');
  }
  prev.addEventListener('click', function () { if (cur > 0) { cur--; render(); } });
  next.addEventListener('click', function () { if (cur < steps.length - 1) { cur++; render(); } });
  toggle.addEventListener('click', function () { all = !all; render(); });
  render();
});

/* ---------- mind maps ---------- */
var MAPS = [], printing = false;
var SVGNS = 'http://www.w3.org/2000/svg', LH = 19, NARROW = 560;
var measureCtx = null;
function textWidth(s, n) {
  var font = n.d === 0 ? '700 17px ' : (n.t ? 'italic ' : '') + (n.d === 1 ? '600 ' : '') + '15.5px ';
  try {
    if (!measureCtx) measureCtx = document.createElement('canvas').getContext('2d');
    measureCtx.font = font + 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
    return Math.ceil(measureCtx.measureText(s).width) + 2;
  } catch (e) { return s.length * (n.d === 0 ? 9.4 : 8.4); }
}
function wrapLabel(label, max, maxLines) {
  var words = label.split(/\s+/).filter(Boolean), lines = [], cur = '';
  words.forEach(function (w) {
    if (w.length > max + 8) w = w.slice(0, max + 7) + '…';
    if (cur && (cur + ' ' + w).length > max) { lines.push(cur); cur = w; } else cur = cur ? cur + ' ' + w : w;
  });
  if (cur) lines.push(cur);
  if (lines.length > maxLines) {
    var last = lines.slice(maxLines - 1).join(' ');
    lines = lines.slice(0, maxLines - 1);
    lines.push(last.length > max ? last.slice(0, max - 1) + '…' : last);
  }
  return lines.length ? lines : [label];
}
function svg(tag, attrs, parent) {
  var n = document.createElementNS(SVGNS, tag);
  Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
  if (parent) parent.appendChild(n);
  return n;
}
function leafCount(n) {
  if (n.off || !n.c.length) return 1;
  return n.c.reduce(function (a, k) { return a + leafCount(k); }, 0);
}
function visibleKids(n) { return n.off ? [] : n.c; }

function initMindMap(sec) {
  var root0;
  try { root0 = JSON.parse(sec.dataset.tree); } catch (e) { return; }
  var list = $('.mm-tree', sec), box = el('div', 'mm-canvas'), svgEl = null;
  var wrap = el('div', 'mm-wrap'), pop = null, popKey = null;
  var uid = 0, mode = '', decided = false;
  (function prep(n, d, branch) {
    n.k = uid++; n.d = d; n.branch = branch; n.off = false;
    n.c.forEach(function (k, i) { prep(k, d + 1, d === 0 ? i : branch); });
  })(root0, 0, 0);
  list.hidden = true;
  list.parentNode.insertBefore(wrap, list.nextSibling);
  wrap.appendChild(box);

  function each(n, fn) { fn(n); visibleKids(n).forEach(function (k) { each(k, fn); }); }
  function allNodes(n, fn) { fn(n); n.c.forEach(function (k) { allNodes(k, fn); }); }

  function layout(narrow) {
    var wrapAt = narrow ? 18 : 24;
    allNodes(root0, function (n) {
      n.lines = wrapLabel(n.l, n.d === 0 ? (narrow ? 16 : 22) : wrapAt, n.d === 0 ? 3 : 2);
      n.w = Math.max.apply(null, n.lines.map(function (s) { return textWidth(s, n); })) + (n.t ? 12 : 0);
      n.hh = n.lines.length * LH + 12;
    });
    var rw = root0.w + (narrow ? 24 : 36), rh = root0.lines.length * LH + 22;
    var kids = visibleKids(root0), right = kids, left = [];
    if (!narrow && kids.length > 1) {
      var total = kids.reduce(function (a, k) { return a + leafCount(k); }, 0), acc = 0, cut = 0;
      kids.forEach(function (k, i) { if (acc < total / 2) { acc += leafCount(k); cut = i + 1; } });
      right = kids.slice(0, cut); left = kids.slice(cut);
    }
    var items = [], minX = -rw / 2, maxX = rw / 2, minY = -rh / 2, maxY = rh / 2;
    [[right, 1], [left, -1]].forEach(function (side) {
      var nodes = side[0], dir = side[1];
      if (!nodes.length) return;
      var colW = {}, cursor = 0, ys = [];
      nodes.forEach(function (top) { each(top, function (n) { colW[n.d] = Math.max(colW[n.d] || 0, n.w); }); });
      var near = {}, d, depthMax = 0;
      Object.keys(colW).forEach(function (k) { depthMax = Math.max(depthMax, Number(k)); });
      near[1] = rw / 2 + (narrow ? 34 : 54);
      for (d = 2; d <= depthMax; d++) near[d] = near[d - 1] + colW[d - 1] + 18 + 34;
      function assign(n) {
        var ks = visibleKids(n);
        if (!ks.length) { n.y = cursor + n.lines.length * LH + 6; cursor += n.hh; } else {
          var start = cursor;
          ks.forEach(assign);
          var pad = (n.hh - (cursor - start)) / 2;
          if (pad > 0) { ks.forEach(function (k) { each(k, function (m) { m.y += pad; }); }); cursor = start + n.hh; }
          n.y = (ks[0].y + ks[ks.length - 1].y) / 2;
        }
      }
      nodes.forEach(assign);
      var lo = Infinity, hi = -Infinity;
      nodes.forEach(function (top) {
        each(top, function (n) { lo = Math.min(lo, n.y - n.lines.length * LH - 4); hi = Math.max(hi, n.y + 10); });
      });
      var shift = -(lo + hi) / 2;
      nodes.forEach(function (top) {
        each(top, function (n) {
          n.y += shift; n.dir = dir; n.nx = dir * near[n.d]; n.fx = dir * (near[n.d] + n.w);
          minX = Math.min(minX, n.nx, n.fx - (n.c.length ? 30 : 0) * (dir < 0 ? 1 : 0));
          maxX = Math.max(maxX, n.nx, n.fx + (n.c.length ? 30 : 0) * (dir > 0 ? 1 : 0));
          minY = Math.min(minY, n.y - n.lines.length * LH - 4); maxY = Math.max(maxY, n.y + 10);
          items.push(n);
        });
      });
    });
    return { items: items, rw: rw, rh: rh, box: [minX - 10, minY - 10, maxX - minX + 20, maxY - minY + 20] };
  }

  function count(n) { return n.c.reduce(function (a, k) { return a + 1 + count(k); }, 0); }
  function plural(n, one, many) { return t(n === 1 ? one : many, { n: n }); }

  function closePop(refocus) {
    if (!pop) return;
    var key = popKey;
    pop.parentNode.removeChild(pop); pop = null; popKey = null;
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', popKeys, true);
    if (refocus) { var a = $('.mm-link[data-k="' + key + '"]', svgEl); if (a) a.focus(); }
  }
  function outside(e) { if (pop && !pop.contains(e.target)) closePop(false); }
  function popKeys(e) {
    if (!pop) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePop(true); return; }
    if (e.key === 'Tab') {
      var f = $$('a, button', pop), first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  }
  function openPop(n, anchor) {
    var wasSame = popKey === n.k;
    closePop(false);
    if (wasSame) return;
    var terms = n.c.filter(function (k) { return k.t; }).length, subs = n.c.length - terms;
    var art = sec.closest('article'), id = 'mm-pop-' + (art ? art.dataset.id : '') + '-' + n.k;
    pop = el('div', 'mm-pop');
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-labelledby', id);
    pop.tabIndex = -1;
    var x = btn('mm-pop-x', '×', t('close'));
    x.addEventListener('click', function () { closePop(true); });
    var h = el('h3', 'mm-pop-title', n.l); h.id = id;
    pop.appendChild(x); pop.appendChild(h);
    if (n.n) pop.appendChild(el('p', 'mm-pop-note', n.n));
    var parts = [];
    if (subs) parts.push(plural(subs, 'mm_sub_one', 'mm_sub_many'));
    if (terms) parts.push(plural(terms, 'mm_term_one', 'mm_term_many'));
    if (parts.length) pop.appendChild(el('p', 'mm-pop-count', parts.join(' · ')));
    var go = el('a', 'btn mm-go', t('mm_go'));
    go.href = n.h;
    go.addEventListener('click', function () { closePop(false); });
    pop.appendChild(go);
    wrap.appendChild(pop);
    popKey = n.k;
    /* place it next to the node, flipping above when there is no room below */
    var wr = wrap.getBoundingClientRect(), ar = anchor.getBoundingClientRect();
    var pw = Math.min(300, wr.width - 16);
    pop.style.width = pw + 'px';
    var ph = pop.offsetHeight;
    var left = Math.max(8, Math.min(ar.left - wr.left + ar.width / 2 - pw / 2, wr.width - pw - 8));
    var below = ar.bottom - wr.top + 8, above = ar.top - wr.top - 8 - ph;
    var top = below + ph > wr.height - 4 && above >= 4 ? above : below;
    pop.style.left = left + 'px'; pop.style.top = top + 'px';
    var pr = pop.getBoundingClientRect();
    if (pr.bottom > window.innerHeight || pr.top < 0) pop.scrollIntoView({ block: 'nearest' });
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('keydown', popKeys, true);
    go.focus({ preventScroll: true });
  }
  function bindOpen(a, n) {
    a.addEventListener('click', function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      e.preventDefault(); e.stopPropagation();
      openPop(n, $('rect', a));
    });
    a.addEventListener('keydown', function (e) {
      if (e.key === ' ') { e.preventDefault(); e.stopPropagation(); openPop(n, $('rect', a)); }
    });
  }
  box.addEventListener('scroll', function () { closePop(false); });

  function render(focusKey) {
    closePop(false);
    var w = box.clientWidth;
    if (!w && !printing) return;
    var narrow = !printing && w < NARROW, lay = layout(narrow);
    if (!decided && !printing) {
      decided = true;
      if (lay.box[3] > 420) {
        allNodes(root0, function (n) { if (n.d === 2 && n.c.length) n.off = true; });
        lay = layout(narrow);
      }
    }
    mode = narrow ? 'n' : 'w';
    var vb = lay.box, g, n;
    if (svgEl) svgEl.remove();
    svgEl = svg('svg', { viewBox: vb.join(' '), role: 'group', 'aria-label': t('mind_map') + ': ' + root0.l, 'class': 'mm-svg' });
    if (narrow) { svgEl.style.width = vb[2] + 'px'; box.classList.add('is-scroll'); }
    else { svgEl.style.width = '100%'; svgEl.style.maxWidth = vb[2] + 'px'; box.classList.remove('is-scroll'); }
    var edges = svg('g', { 'class': 'mm-edges' }, svgEl);
    var parentOf = {};
    allNodes(root0, function (p) { p.c.forEach(function (k) { parentOf[k.k] = p; }); });
    lay.items.forEach(function (it) {
      var p = parentOf[it.k], sx, sy, mx;
      if (p === root0) { sx = it.dir * lay.rw / 2; sy = 0; } else { sx = p.fx + it.dir * 16; sy = p.y; }
      mx = (sx + it.nx) / 2;
      svg('path', {
        d: 'M' + sx + ' ' + sy + 'C' + mx + ' ' + sy + ' ' + mx + ' ' + it.y + ' ' + it.nx + ' ' + it.y + 'H' + it.fx,
        'class': 'mm-edge mm-b' + (it.branch % 6) + ' mm-d' + Math.min(it.d, 3), fill: 'none'
      }, edges);
    });
    var nodesG = svg('g', { 'class': 'mm-nodes' }, svgEl);
    lay.items.forEach(function (it) {
      var cls = 'mm-n mm-b' + (it.branch % 6) + ' mm-d' + Math.min(it.d, 3) + (it.t ? ' mm-t' : '');
      g = svg('g', { 'class': cls }, nodesG);
      var a = svg('a', { href: it.h, 'class': 'mm-link', 'data-k': it.k, 'aria-haspopup': 'dialog' }, g);
      bindOpen(a, it);
      var nl = it.lines.length, x0 = Math.min(it.nx, it.fx), top = it.y - 6 - (nl - 1) * LH - 14;
      svg('rect', { x: x0 - (it.t ? 0 : 2), y: top, width: it.w + (it.t ? 0 : 4), height: nl * LH + 18, rx: it.t ? 9 : 4, 'class': it.t ? 'mm-pill' : 'mm-hit' }, a);
      it.lines.forEach(function (line, i) {
        var tx = svg('text', { x: x0 + (it.t ? 6 : 0), y: it.y - 6 - (nl - 1 - i) * LH, 'class': 'mm-text' }, a);
        tx.textContent = line;
      });
      svg('title', {}, a).textContent = it.l;
      if (it.c.length) {
        var cx = it.fx + it.dir * 10, tg = svg('g', {
          'class': 'mm-toggle', role: 'button', tabindex: '0', 'data-k': it.k,
          'aria-expanded': it.off ? 'false' : 'true',
          'aria-label': t(it.off ? 'expand' : 'collapse') + ': ' + it.l
        }, g);
        svg('circle', { cx: cx, cy: it.y, r: 12, 'class': 'mm-tg-hit' }, tg);
        svg('circle', { cx: cx, cy: it.y, r: 7, 'class': 'mm-tg-dot' }, tg);
        svg('path', { d: 'M' + (cx - 3.5) + ' ' + it.y + 'h7' + (it.off ? 'M' + cx + ' ' + (it.y - 3.5) + 'v7' : ''), 'class': 'mm-tg-sign' }, tg);
        if (it.off) {
          var bx = cx + it.dir * 9, by = it.y - 11, hid = count(it);
          var bg = svg('g', { 'class': 'mm-badge', 'aria-hidden': 'true' }, tg);
          svg('circle', { cx: bx, cy: by, r: hid > 9 ? 9 : 8 }, bg);
          svg('text', { x: bx, y: by + 3.5, 'text-anchor': 'middle' }, bg).textContent = hid;
          tg.setAttribute('aria-label', t('expand') + ': ' + it.l + ' (' + t('mm_hidden', { n: hid }) + ')');
        }
        var flip = function () { it.off = !it.off; render(it.k); };
        tg.addEventListener('click', flip);
        tg.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); flip(); } });
      }
    });
    /* the central node */
    g = svg('g', { 'class': 'mm-n mm-root' }, svgEl);
    var ra = svg('a', { href: root0.h, 'class': 'mm-link', 'data-k': root0.k, 'aria-haspopup': 'dialog' }, g);
    bindOpen(ra, root0);
    svg('rect', { x: -lay.rw / 2, y: -lay.rh / 2, width: lay.rw, height: lay.rh, rx: 18, 'class': 'mm-root-box' }, ra);
    root0.lines.forEach(function (line, i) {
      var tx = svg('text', { x: 0, y: (i - (root0.lines.length - 1) / 2) * LH + 5, 'text-anchor': 'middle', 'class': 'mm-root-text' }, ra);
      tx.textContent = line;
    });
    svg('title', {}, ra).textContent = root0.l;
    box.appendChild(svgEl);
    if (focusKey != null) { var f = $('.mm-toggle[data-k="' + focusKey + '"]', svgEl); if (f) f.focus(); }
  }

  var api = {
    render: render,
    setAll: function (open) {
      var saved = [];
      allNodes(root0, function (n) { saved.push([n, n.off]); if (open) n.off = false; });
      return saved;
    },
    restore: function (saved) { saved.forEach(function (p) { p[0].off = p[1]; }); }
  };
  MAPS.push(api);
  function check() {
    var w = box.clientWidth;
    if (w && (!svgEl || (w < NARROW ? 'n' : 'w') !== mode)) render();
  }
  if (window.ResizeObserver) new ResizeObserver(check).observe(box);
  else window.addEventListener('resize', check);
}
$$('section.mm[data-tree]').forEach(initMindMap);

/* ---------- pages by heading, "on this page", reading time ---------- */
/* Page k of a section is its k-th ## subsection; text before the first one joins
   page 0 and the mind map sits on the last page. Without "pages" in the display
   settings the attributes are inert and the section reads as one page. */
var WPM = 200;
function subsOf(art) { return $$(':scope > .sub-section', $('.sec-body', art)); }
S.forEach(function (s, i) {
  var art = ART[s.id];
  if (!art) return;
  var head = $('.sec-head', art), body = $('.sec-body', art), subs = subsOf(art);
  var mins = Math.max(1, Math.round((TEXT[i].match(/\S+/g) || []).length / WPM));
  head.insertBefore(el('p', 'sec-meta', t('reading_time', { n: mins })), $('.read', head));
  art.dataset.pages = String(Math.max(subs.length, 1));
  art.dataset.page = '0';
  Array.prototype.slice.call(body.children).forEach(function (k) {
    k.dataset.page = String(Math.max(subs.indexOf(k), 0));
  });
  var mm = $(':scope > .mm', art);
  if (mm) mm.dataset.page = String(Math.max(subs.length - 1, 0));
  if (subs.length < 2) return;
  var nav = el('details', 'on-page'), list = el('ol');
  nav.appendChild(el('summary', '', t('on_this_page')));
  subs.forEach(function (sub, k) {
    var h = $('h2', sub), a = el('a', '', h.textContent.trim());
    a.href = '#/' + encodeURIComponent(s.id) + '/' + encodeURIComponent(h.id);
    a.dataset.to = String(k); a.dataset.h = h.id;
    var li = el('li'); li.appendChild(a); list.appendChild(li);
  });
  nav.appendChild(list);
  head.parentNode.insertBefore(nav, head.nextSibling);
  nav.open = window.innerWidth > 860;
});
function setPage(art, k) {
  var total = Number(art.dataset.pages || 1);
  k = Math.max(0, Math.min(k || 0, total - 1));
  art.dataset.page = String(k);
  $$('[data-page]', art).forEach(function (n) { if (n !== art) n.classList.toggle('is-off', Number(n.dataset.page) !== k); });
  $$('.on-page a', art).forEach(function (a) { a.classList.toggle('is-page', paged() && Number(a.dataset.to) === k); });
  updatePageCount();
}
function pageOf(node) {
  var holder = node && node.closest && node.closest('article.section [data-page]');
  return holder ? Number(holder.dataset.page) : null;
}
function updatePageCount() {
  if (current === null) return;
  var art = ART[current], k = Number(art.dataset.page || 0), total = Number(art.dataset.pages || 1);
  var i = IDX[current], p = paged() && total > 1;
  $('#page-count').textContent = p ? t('page_of', { n: k + 1, total: total }) : '';
  $('#prev').style.visibility = i > 0 || (p && k > 0) ? 'visible' : 'hidden';
  $('#next').style.visibility = i < S.length - 1 || (p && k < total - 1) ? 'visible' : 'hidden';
}
function goPage(art, k) {
  var sub = subsOf(art)[k], h = sub && $('h2', sub);
  var hash = '#/' + encodeURIComponent(art.dataset.id) + (k > 0 && h ? '/' + encodeURIComponent(h.id) : '');
  if (dec(hash) === dec(location.hash)) route(); else location.hash = hash;
}
var pendingLast = false;
function step(d) {
  if (current === null) return;
  var art = ART[current], k = Number(art.dataset.page || 0), total = Number(art.dataset.pages || 1);
  if (paged() && k + d >= 0 && k + d < total) { goPage(art, k + d); return; }
  var i = IDX[current] + d;
  if (i < 0 || i >= S.length) return;
  pendingLast = d < 0 && paged();
  go(S[i].id);
}

/* ---------- progress ---------- */
function refreshProgress() {
  var n = S.filter(function (s) { return read[s.id]; }).length, pct = S.length ? Math.round(100 * n / S.length) : 0;
  $('#bar').style.width = pct + '%';
  $('#home-bar').style.width = pct + '%';
  var txt = t('progress_text', { n: n, total: S.length, pct: pct });
  $('#bar-label').textContent = txt;
  $('#home-label').textContent = txt;
  $('#bar').parentNode.setAttribute('aria-valuenow', pct);
  $$('#toc > li').forEach(function (li) { $('.toc-link', li).classList.toggle('done', !!read[li.dataset.id]); });
  $$('.card').forEach(function (c) { c.classList.toggle('done', !!read[c.dataset.id]); });
  $$('.read-box').forEach(function (b) { b.checked = !!read[b.dataset.id]; });
}
$$('.read-box').forEach(function (b) {
  b.addEventListener('change', function () {
    if (b.checked) read[b.dataset.id] = 1; else delete read[b.dataset.id];
    store(READ_KEY, JSON.stringify(read));
    refreshProgress();
    refreshBadges();
  });
});

/* ---------- routing ---------- */
var current = null, hl = '';
function parseHash() {
  var parts = location.hash.replace(/^#\/?/, '').split('/');
  return { route: dec(parts[0] || ''), anchor: dec(parts.slice(1).join('/')) };
}
function hideAll() {
  $$('.view').forEach(function (v) { v.classList.remove('is-current'); });
  searchView.hidden = true;
  $('#foot').hidden = true;
  $('#toolbar').hidden = true;
}
function clearMarks() {
  $$('mark.hit-mark').forEach(function (m) { var p = m.parentNode; p.replaceChild(document.createTextNode(m.textContent), m); p.normalize(); });
}
function setActive(route) {
  $$('.toc-link').forEach(function (a) {
    a.classList.toggle('active', a.dataset.route === route);
    if (a.dataset.route === route) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  $$('#toc > li').forEach(function (li) { li.classList.toggle('is-open', li.dataset.id === route); });
}
function closeMenu() { document.body.classList.remove('menu-open'); $('#menu-btn').setAttribute('aria-expanded', 'false'); }
function brand() { return $('.brand').textContent; }
var firstShow = true;
function show(route, anchor) {
  clearMarks(); hideAll(); hidePop(); current = null;
  var view = home, title = brand(), active = '';
  if (route.charAt(0) === '~' && PAGES[route]) {
    view = PAGES[route]; active = route; title = $('h1', view).textContent + ' - ' + brand();
  } else if (route in IDX) {
    view = ART[route]; current = route; active = route; title = S[IDX[route]].title + ' - ' + brand();
  } else if (route) {
    var target = document.getElementById(route);
    var host = target && target.closest('.view');
    if (host) { view = host; anchor = route; if (host.dataset.id) { current = host.dataset.id; active = current; } }
  }
  view.classList.add('is-current');
  document.title = title;
  if (current !== null) {
    var sa = ART[current];
    restoreHighlights(current);
    setPage(sa, pendingLast ? Number(sa.dataset.pages) - 1 : 0);
    $('#foot').hidden = false;
    $('#toolbar').hidden = false;
  }
  pendingLast = false;
  if (view.dataset.route === '~review') renderReview();
  else if (view.dataset.route === '~notes') renderNotes();
  else if (view === home) renderHome();
  setActive(active); refreshProgress(); closeMenu();
  var node = anchor ? document.getElementById(anchor) : null;
  if (node && view.contains(node)) { reveal(node); node.scrollIntoView(); }
  else { node = null; window.scrollTo(0, 0); }
  if (hl && current !== null) highlight(view, hl);
  hl = '';
  /* move focus to the new content for keyboard and screen reader users */
  var target = node || $('h1', view);
  if (!firstShow && target) {
    if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
    target.focus({ preventScroll: true });
  }
  firstShow = false;
  onScrolled();
}
function route() { var h = parseHash(); show(h.route, h.anchor); }
window.addEventListener('hashchange', route);
function go(id) { location.hash = '#/' + encodeURIComponent(id); }
$('#prev').addEventListener('click', function () { step(-1); });
$('#next').addEventListener('click', function () { step(1); });
/* a link to the page we are on does not fire hashchange; handle it ourselves */
document.addEventListener('click', function (e) {
  var a = e.target.closest && e.target.closest('a[href^="#/"]');
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (dec(a.getAttribute('href')) === dec(location.hash)) { e.preventDefault(); route(); }
});
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') {
    if ($('#dlg').open) return;
    if (!$('#hl-pop').hidden) { hidePop(); return; }
    if (!$('#view-pop').hidden) { closeViewPop(true); return; }
    closeModal(); closeCodeview(); return;
  }
  var tg = e.target, tag = tg && tg.tagName;
  if ((tag === 'INPUT' && tg.type !== 'checkbox') || tag === 'TEXTAREA' || tag === 'SELECT' || (tg && tg.isContentEditable)) return;
  if (e.altKey || e.ctrlKey || e.metaKey || $('#dlg').open || !codeview.hidden) return;
  if (!$('#modal').hidden && !$('#modal').classList.contains('is-docked')) return;
  if (e.key === '?') { e.preventDefault(); showKeys(); return; }
  if (e.shiftKey) return;
  if (tg && tg.closest && tg.closest('[role=tablist], .mm-wrap')) return;
  var rtl = root.dir === 'rtl';
  if (e.key === 'ArrowLeft') $(rtl ? '#next' : '#prev').click();
  else if (e.key === 'ArrowRight') $(rtl ? '#prev' : '#next').click();
  else if (e.key === '/') {
    e.preventDefault();
    if (window.innerWidth <= 860 && !document.body.classList.contains('menu-open')) $('#menu-btn').click();
    searchBox.focus();
  } else if (e.key === 'b' && current !== null) bookmarkHere();
});

/* ---------- menu (mobile) ---------- */
$('#menu-btn').addEventListener('click', function () {
  var o = document.body.classList.toggle('menu-open');
  this.setAttribute('aria-expanded', o ? 'true' : 'false');
});
$('#sidebar').addEventListener('click', function (e) { if (e.target.closest('a')) closeMenu(); });

/* ---------- search ---------- */
function snippetNodes(text, q) {
  var lt = norm(text), pos = lt.indexOf(q), box = el('span', 'snip');
  if (pos < 0 || lt.length !== text.length) { box.textContent = text.slice(0, 140); return box; }
  var a = Math.max(0, pos - 50), b = Math.min(text.length, pos + q.length + 80);
  box.appendChild(document.createTextNode((a > 0 ? '…' : '') + text.slice(a, pos)));
  box.appendChild(el('mark', '', text.slice(pos, pos + q.length)));
  box.appendChild(document.createTextNode(text.slice(pos + q.length, b) + (b < text.length ? '…' : '')));
  return box;
}
function hitLink(href, title, count, raw) {
  var a = el('a', 'hit');
  a.href = href; a.dataset.q = raw;
  var b = el('b', '', title);
  if (count) { b.appendChild(document.createTextNode(' ')); b.appendChild(el('small', '', '(' + t('search_matches', { n: count }) + ')')); }
  a.appendChild(b);
  return a;
}
var searchBox = $('#search'), timer = null;
function doSearch() {
  var raw = searchBox.value.trim(), q = norm(raw);
  if (q.length < 2) { if (!searchView.hidden) route(); return; }
  clearMarks(); hideAll(); current = null;
  searchView.hidden = false; searchView.classList.add('is-current');
  setActive(''); window.scrollTo(0, 0);
  var out = [];
  S.forEach(function (s, i) {
    var text = TEXT[i], lt = norm(text), title = norm(s.title).indexOf(q) >= 0, n = 0, p = -1, snips = [];
    while ((p = lt.indexOf(q, p + 1)) >= 0) {
      n++;
      if (snips.length < 3) snips.push(snippetNodes(text.slice(Math.max(0, p - 60), p + q.length + 90), q));
      p += q.length - 1;
    }
    if (n || title) out.push({ s: s, n: n, snips: snips });
  });
  out.sort(function (a, b) { return b.n - a.n; });
  var terms = DATA.glossary.filter(function (g) {
    return norm(g.rendering + ' ' + g.term + ' ' + g.definition).indexOf(q) >= 0;
  });
  var nodes = [el('p', 'kicker', t('search')), el('h1', '', '“' + raw + '”')];
  nodes.push(el('p', 'progress-label', t('search_found', { n: out.length })));
  out.forEach(function (r) {
    var a = hitLink('#/' + encodeURIComponent(r.s.id), r.s.title, r.n, raw);
    r.snips.forEach(function (x) { a.appendChild(x); });
    nodes.push(a);
  });
  if (terms.length && PAGES['~glossary']) {
    nodes.push(el('h2', '', t('glossary')));
    terms.slice(0, 20).forEach(function (g) {
      var a = hitLink('#/~glossary/' + encodeURIComponent(g.id), g.rendering, 0, raw);
      a.appendChild(snippetNodes(g.definition, q));
      nodes.push(a);
    });
  }
  if (!out.length && !terms.length) nodes.push(el('p', '', t('search_none')));
  searchView.replaceChildren.apply(searchView, nodes);
}
searchBox.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(doSearch, 150); });
searchBox.addEventListener('keydown', function (e) { if (e.key === 'Escape') { searchBox.value = ''; doSearch(); searchBox.blur(); } });
searchView.addEventListener('click', function (e) {
  var a = e.target.closest('a.hit');
  if (a) { hl = a.dataset.q; closeMenu(); }
});
function highlight(view, q) {
  var nq = norm(q);
  if (nq.length < 2) return;
  var w = document.createTreeWalker($('.sec-body', view) || view, NodeFilter.SHOW_TEXT, {
    acceptNode: function (n) {
      return n.parentNode.closest('script,style,button,select,input,textarea') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    }
  });
  var nodes = [], n, first = null;
  while ((n = w.nextNode())) nodes.push(n);
  nodes.forEach(function (tn) {
    var text = tn.nodeValue, lt = norm(text);
    if (lt.length !== text.length || lt.indexOf(nq) < 0) return;
    var frag = document.createDocumentFragment(), p = 0, i;
    while ((i = lt.indexOf(nq, p)) >= 0) {
      frag.appendChild(document.createTextNode(text.slice(p, i)));
      var m = el('mark', 'hit-mark', text.slice(i, i + nq.length));
      frag.appendChild(m);
      if (!first) first = m;
      p = i + nq.length;
    }
    frag.appendChild(document.createTextNode(text.slice(p)));
    tn.parentNode.replaceChild(frag, tn);
  });
  if (first) { reveal(first); first.scrollIntoView({ block: 'center' }); }
}

/* ---------- video player ---------- */
var modal = $('#modal'), lastFocus = null, SUBS_KEY = 'v2b:subs';
function sameLang(a, b) { return !!a && !!b && a.split('-')[0].toLowerCase() === b.split('-')[0].toLowerCase(); }
function langName(code) {
  try { return new Intl.DisplayNames([DATA.lang], { type: 'language' }).of(code) || code; } catch (e) { return code; }
}
/* Subtitles of a served local video: the files next to it, looked up when it opens.
   The browser parses them (track elements, mode 'hidden'); the page draws the active
   cues itself, so size, height and line wrapping behave the same in every browser.
   The reader's last language wins, then the book's, then the spoken one; size, height
   and language are remembered. The frame, not the video, goes full screen, so the
   subtitles stay visible there. */
var SUBS_SIZE_KEY = 'v2b:subs-size', SUBS_LIFT_KEY = 'v2b:subs-lift';
var SUBS_SIZES = [0.8, 1, 1.25, 1.5, 1.75, 2], SUBS_LIFT_STEP = 10, SUBS_LIFT_MAX = 70;
var subs = null; /* { video, tracks: {language: TextTrack}, active, layer } of the open player */
function subsSize() { var n = parseFloat(load(SUBS_SIZE_KEY)); return SUBS_SIZES.indexOf(n) < 0 ? 1 : n; }
function subsLift() {
  var n = parseInt(load(SUBS_LIFT_KEY), 10);
  return n >= 0 && n <= SUBS_LIFT_MAX ? n - n % SUBS_LIFT_STEP : 0;
}
function drawCues() {
  if (!subs) return;
  var cues = subs.active ? subs.active.activeCues : null;
  var lines = [];
  Array.prototype.forEach.call(cues || [], function (cue) {
    var line = el('span', 'cue');
    /* getCueAsHTML yields only WebVTT nodes (text, i, b, u, ruby…), never markup from the file */
    line.appendChild(cue.getCueAsHTML ? cue.getCueAsHTML() : document.createTextNode(cue.text));
    lines.push(line);
  });
  subs.layer.replaceChildren.apply(subs.layer, lines);
}
function styleCues() {
  var size = subsSize(), lift = subsLift(), i = SUBS_SIZES.indexOf(size);
  var frame = $('#frame');
  frame.style.setProperty('--cue-size', size);
  frame.style.setProperty('--cue-lift', lift + '%');
  $('#subs-smaller').disabled = i <= 0;
  $('#subs-larger').disabled = i >= SUBS_SIZES.length - 1;
  $('#subs-down').disabled = lift <= 0;
  $('#subs-up').disabled = lift >= SUBS_LIFT_MAX;
}
function chooseSubs(language) {
  if (!subs) return;
  subs.active = subs.tracks[language] || null;
  Object.keys(subs.tracks).forEach(function (k) {
    subs.tracks[k].mode = subs.tracks[k] === subs.active ? 'hidden' : 'disabled';
  });
  $('#subs-lang').value = subs.active ? language : 'off';
  drawCues();
}
function addSubtitles(video, base) {
  fetch(base + '/subtitles').then(function (r) { return r.ok ? r.json() : []; }).then(function (list) {
    if (!list.length || !video.isConnected) return;
    var pref = load(SUBS_KEY), pick = null;
    if (pref !== 'off') {
      [pref, DATA.lang].some(function (want) {
        pick = list.filter(function (s) { return sameLang(s.language, want); })[0] || null;
        return pick;
      });
      pick = pick || list.filter(function (s) { return s.original; })[0] || list[0];
    }
    var layer = el('div', 'cues');
    layer.setAttribute('aria-hidden', 'true');
    subs = { video: video, tracks: {}, active: null, layer: layer };
    var select = $('#subs-lang');
    select.replaceChildren(new Option(t('subs_off'), 'off'));
    list.forEach(function (s) {
      var tr = document.createElement('track');
      tr.kind = 'subtitles';
      tr.srclang = s.language;
      tr.label = langName(s.language);
      tr.src = base + '/subtitles/' + encodeURIComponent(s.language) + '.vtt';
      video.appendChild(tr);
      subs.tracks[s.language] = tr.track;
      tr.track.addEventListener('cuechange', function () { if (subs && tr.track === subs.active) drawCues(); });
      select.appendChild(new Option(langName(s.language), s.language));
    });
    video.parentNode.appendChild(layer);
    /* a choice made in the browser's own captions menu is taken over, not drawn twice */
    video.textTracks.addEventListener('change', function () {
      if (!subs || subs.video !== video) return;
      Object.keys(subs.tracks).forEach(function (k) {
        if (subs.tracks[k].mode === 'showing') { store(SUBS_KEY, k); chooseSubs(k); }
      });
    });
    if (video.controlsList && video.controlsList.supports && video.controlsList.supports('nofullscreen')) {
      video.controlsList.add('nofullscreen');
      $('#subs-full').hidden = false;
    }
    video.addEventListener('dblclick', toggleFullscreen);
    chooseSubs(pick ? pick.language : 'off');
    styleCues();
    $('#subs-ctl').hidden = false;
  }).catch(function () { /* no subtitles: the video plays without them */ });
}
function toggleFullscreen() {
  var frame = $('#frame');
  if (document.fullscreenElement) document.exitFullscreen();
  else if (frame.requestFullscreen) frame.requestFullscreen().catch(function () { /* refused */ });
}
function adjustSubs(key, value) { store(key, String(value)); styleCues(); }
$('#subs-lang').addEventListener('change', function () {
  store(SUBS_KEY, this.value);
  chooseSubs(this.value);
});
$('#subs-smaller').addEventListener('click', function () {
  adjustSubs(SUBS_SIZE_KEY, SUBS_SIZES[Math.max(SUBS_SIZES.indexOf(subsSize()) - 1, 0)]);
});
$('#subs-larger').addEventListener('click', function () {
  adjustSubs(SUBS_SIZE_KEY, SUBS_SIZES[Math.min(SUBS_SIZES.indexOf(subsSize()) + 1, SUBS_SIZES.length - 1)]);
});
$('#subs-up').addEventListener('click', function () {
  adjustSubs(SUBS_LIFT_KEY, Math.min(subsLift() + SUBS_LIFT_STEP, SUBS_LIFT_MAX));
});
$('#subs-down').addEventListener('click', function () {
  adjustSubs(SUBS_LIFT_KEY, Math.max(subsLift() - SUBS_LIFT_STEP, 0));
});
$('#subs-full').addEventListener('click', toggleFullscreen);
/* YouTube shows its own captions; ask for them in the reader's language. */
function withCaptions(url) {
  var pref = load(SUBS_KEY);
  if (pref === 'off' || !/^https:\/\/www\.youtube(-nocookie)?\.com\/embed\//.test(url)) return url;
  return url + (url.indexOf('?') < 0 ? '?' : '&') + 'cc_load_policy=1&cc_lang_pref=' +
    encodeURIComponent((pref || DATA.lang).split('-')[0]);
}
/* The local video did not play. Served over http, ask the server whether the file is
   still there: a deleted or moved file gets its own note naming it, and the link to the
   source (which would fail too) is hidden. Opened as a file, the cause cannot be told. */
function videoFailed(key, url) {
  function note(text) { $('#frame').replaceChildren(el('p', 'frame-note', text)); }
  if (!isWeb(location.href)) { note(t('local_video_blocked')); return; }
  var file = DATA.player[key] || '';
  file = file.slice(file.lastIndexOf('/') + 1).split('#')[0];
  try { file = decodeURIComponent(file); } catch (e) { /* keep it encoded */ }
  fetch(url.split('#')[0], { method: 'HEAD', cache: 'no-store' }).then(function (r) {
    if (r.status === 404) {
      note(t('local_video_missing', { file: file }));
      $('#player-link').hidden = true;
    } else note(t('local_video_unplayable', { file: file }));
  }).catch(function () { note(t('local_video_unplayable', { file: file })); });
}
function openModal(key, href) {
  var url = DATA.player[key];
  if (!url || !(isWeb(url) || isFile(url))) return false;
  lastFocus = document.activeElement;
  $('#subs-ctl').hidden = true;
  $('#subs-full').hidden = true;
  subs = null;
  var f;
  if (isFile(url)) {
    /* a local file plays in a video element; #t= seeks to the moment. Served over
       http (vid2book serve), the file comes from the server instead. */
    if (isWeb(location.href)) url = mediaUrl(key, url);
    f = document.createElement('video');
    f.controls = true;
    f.autoplay = true;
    f.addEventListener('error', function () { videoFailed(key, url); });
    if (isWeb(location.href)) addSubtitles(f, mediaBase(key));
  } else {
    url = withCaptions(url);
    f = document.createElement('iframe');
    f.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
    f.allowFullscreen = true;
  }
  f.src = url;
  f.title = $('#modal').getAttribute('aria-label') || '';
  $('#frame').replaceChildren(f);
  var pl = $('#player-link');
  if (isFile(href) && isWeb(location.href)) href = mediaUrl(key, href);
  if (isWeb(href) || isFile(href) || href.indexOf(MEDIA) === 0) { pl.href = href; pl.hidden = false; } else pl.hidden = true;
  /* on a wide screen the player docks beside the text, so reading goes on */
  var dock = (VIEW.video || 'dock') === 'dock' && window.innerWidth >= 1200;
  modal.classList.toggle('is-docked', dock);
  document.body.classList.toggle('dock-open', dock);
  modal.setAttribute('aria-modal', dock ? 'false' : 'true');
  modal.hidden = false;
  if (!dock) $('#modal-close').focus();
  return true;
}
function closeModal() {
  if (modal.hidden) return;
  var docked = modal.classList.contains('is-docked');
  modal.hidden = true;
  modal.classList.remove('is-docked');
  document.body.classList.remove('dock-open');
  if (document.fullscreenElement) document.exitFullscreen();
  subs = null;
  $('#frame').replaceChildren();
  if (!docked && lastFocus && lastFocus.focus) lastFocus.focus();
}
$('#modal-close').addEventListener('click', closeModal);
modal.addEventListener('click', function (e) { if (e.target === modal) closeModal(); });
document.addEventListener('click', function (e) {
  var a = e.target.closest && e.target.closest('a.ts');
  if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && openModal((a.dataset.video || '') + '@' + (a.dataset.t || ''), a.href)) e.preventDefault();
});

/* ---------- dialogs ---------- */
var dlg = $('#dlg'), dlgSeq = 0;
function openDialog(title, build) {
  dlg.replaceChildren();
  var h = el('h2', 'dlg-title', title);
  h.id = 'dlg-title-' + (++dlgSeq);
  dlg.setAttribute('aria-labelledby', h.id);
  dlg.appendChild(h);
  build(dlg);
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
  var f = $('textarea, input, button', dlg);
  if (f) f.focus();
}
function closeDialog() { if (dlg.open) { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); } }
function field(box, label, value, rows) {
  var id = 'dlg-f-' + (++dlgSeq), lab = el('label', 'dlg-label', label), ta = el('textarea');
  lab.htmlFor = id; ta.id = id; ta.rows = rows || 3; ta.value = value || '';
  box.appendChild(lab); box.appendChild(ta);
  return ta;
}
function dialogButtons(box, onSave) {
  var bar = el('div', 'dlg-bar'), ok = btn('btn btn-main', t('save')), no = btn('btn', t('cancel'));
  ok.addEventListener('click', function () { if (onSave() !== false) closeDialog(); });
  no.addEventListener('click', closeDialog);
  bar.appendChild(ok); bar.appendChild(no); box.appendChild(bar);
}
function showKeys() {
  openDialog(t('shortcuts'), function (box) {
    var dl = el('dl', 'keys');
    [['/', 'key_search'], ['← →', 'key_prevnext'], ['b', 'key_bookmark'], ['?', 'key_help'], ['Esc', 'key_close']].forEach(function (k) {
      var dt = el('dt'); dt.appendChild(el('kbd', '', k[0]));
      dl.appendChild(dt); dl.appendChild(el('dd', '', t(k[1])));
    });
    box.appendChild(dl);
    var bar = el('div', 'dlg-bar'), x = btn('btn', t('close'));
    x.addEventListener('click', closeDialog);
    bar.appendChild(x); box.appendChild(bar);
  });
}
$$('.keys-btn').forEach(function (b) { b.addEventListener('click', showKeys); });

/* ---------- reader notes: highlights, strike-through, notes ---------- */
/* A highlight is stored as its text with a little context on both sides, so it is
   found again even if the page around it changes. Text the script adds or changes
   (buttons, scores, step counters) is left out of the index. */
var SKIP = 'script,style,button,select,input,textarea,svg,.code-tools,.code-more,.code-tabs-bar,.step-bar,' +
  '.q-actions,.q-assess,.q-write,.quiz-score,.fold-score,.fold-count,.q-feedback,.on-page';
var COLORS = ['yellow', 'green', 'blue', 'pink'], CTX = 32, restored = {};
function textIndex(body) {
  var w = document.createTreeWalker(body, NodeFilter.SHOW_TEXT, {
    acceptNode: function (n) { return n.parentNode.closest(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT; }
  });
  var ix = { nodes: [], starts: [], text: '' }, n;
  while ((n = w.nextNode())) { ix.nodes.push(n); ix.starts.push(ix.text.length); ix.text += n.nodeValue; }
  return ix;
}
function hlMarks(id) { return $$('mark.hl[data-hl="' + id + '"]'); }
function paint(h) {
  var ms = hlMarks(h.id);
  ms.forEach(function (m, i) {
    m.className = 'hl' + (h.color ? ' hl-' + h.color : '') + (h.strike ? ' hl-strike' : '') +
      (h.note && i === ms.length - 1 ? ' has-note' : '');
    m.title = h.note || '';
  });
}
function wrapHl(ix, s, e, h) {
  var first = true;
  ix.nodes.forEach(function (node, i) {
    var a = ix.starts[i], b = a + node.nodeValue.length;
    if (b <= s || a >= e) return;
    var from = Math.max(s, a) - a, to = Math.min(e, b) - a;
    if (!node.nodeValue.slice(from, to).trim()) return;
    var mid = from > 0 ? node.splitText(from) : node;
    if (to - from < mid.nodeValue.length) mid.splitText(to - from);
    var m = el('mark', 'hl');
    m.dataset.hl = h.id;
    if (first) { m.id = 'hl-' + h.id; first = false; }
    mid.parentNode.replaceChild(m, mid);
    m.appendChild(mid);
  });
  paint(h);
}
function unwrapHl(id) {
  hlMarks(id).forEach(function (m) {
    var p = m.parentNode;
    while (m.firstChild) p.insertBefore(m.firstChild, m);
    p.removeChild(m);
    p.normalize();
  });
}
function locate(ix, h) {
  var best = -1, score = -Infinity, p = -1;
  if (!h.text) return -1;
  while ((p = ix.text.indexOf(h.text, p + 1)) >= 0) {
    var sc = (ix.text.slice(Math.max(0, p - h.pre.length), p) === h.pre ? 2 : 0) +
      (ix.text.slice(p + h.text.length, p + h.text.length + h.suf.length) === h.suf ? 2 : 0) -
      Math.abs(p - (h.pos || 0)) / 1e7;
    if (sc > score) { score = sc; best = p; }
  }
  return best;
}
function placeHl(h) {
  var art = ART[h.sec];
  if (!art) return;
  var ix = textIndex($('.sec-body', art)), p = locate(ix, h);
  if (p >= 0) wrapHl(ix, p, p + h.text.length, h);
}
function restoreHighlights(sec) {
  if (restored[sec]) return;
  restored[sec] = true;
  notes.highlights.forEach(function (h) { if (h.sec === sec) placeHl(h); });
}

var pop = $('#hl-pop'), pending = null, editing = null, popDown = 0;
pop.setAttribute('aria-label', t('highlights'));
/* a tap on the toolbar can clear the selection before the click lands */
pop.addEventListener('pointerdown', function () { popDown = Date.now(); });
function selectionInfo() {
  var sel = window.getSelection ? window.getSelection() : null;
  if (!sel || sel.isCollapsed || !sel.rangeCount || current === null) return null;
  var r = sel.getRangeAt(0), body = $('.sec-body', ART[current]);
  if (!body.contains(r.commonAncestorContainer)) return null;
  var ix = textIndex(body), s = -1, e = -1;
  ix.nodes.forEach(function (n, i) {
    if (!r.intersectsNode(n)) return;
    var a = ix.starts[i];
    var ns = n === r.startContainer ? a + r.startOffset : a;
    var ne = n === r.endContainer ? a + r.endOffset : a + n.nodeValue.length;
    if (s < 0) s = ns;
    e = ne;
  });
  while (s >= 0 && s < e && /\s/.test(ix.text.charAt(s))) s++;
  while (e > s && /\s/.test(ix.text.charAt(e - 1))) e--;
  if (s < 0 || e <= s) return null;
  return { sec: current, s: s, e: e, ix: ix };
}
function hidePop() { pop.hidden = true; pending = null; editing = null; }
function placePop(rect) {
  pop.hidden = false;
  var w = pop.offsetWidth, h = pop.offsetHeight, vw = document.documentElement.clientWidth;
  var left = Math.max(8, Math.min(rect.left + rect.width / 2 - w / 2, vw - w - 8));
  var top = rect.bottom + 10;
  if (top + h > window.innerHeight - 8) top = Math.max(8, rect.top - h - 10);
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
}
function popButton(cls, text, label, pressed, fn) {
  var b = btn(cls, text, label);
  b.title = label;
  if (pressed != null) b.setAttribute('aria-pressed', pressed ? 'true' : 'false');
  b.addEventListener('mousedown', function (e) { e.preventDefault(); });
  b.addEventListener('click', fn);
  pop.appendChild(b);
  return b;
}
function fillPop(h) {
  pop.replaceChildren();
  COLORS.forEach(function (c) {
    popButton('hl-sw hl-' + c, '', t('hl_' + c), h ? h.color === c : null, function () {
      applyHl({ color: h && h.color === c && h.strike ? '' : c });
    });
  });
  popButton('hl-act hl-act-strike', 'S', t('hl_strike'), h ? !!h.strike : null, function () {
    applyHl({ strike: !(h && h.strike) });
  });
  popButton('hl-act', '✎', t('hl_note'), null, function () { noteDialog(); });
  popButton('hl-act', '⧉', t('hl_card'), null, function () {
    var text = editing ? editing.text : pending.ix.text.slice(pending.s, pending.e), sec = editing ? editing.sec : pending.sec;
    hidePop();
    cardDialog({ sec: sec, front: '', back: text });
  });
  if (h) popButton('hl-act', '✕', t('hl_remove'), null, function () { removeHl(h); hidePop(); });
}
function newHl(changes) {
  var p = pending, text = p.ix.text;
  var h = {
    id: uid(), sec: p.sec, text: text.slice(p.s, p.e), pre: text.slice(Math.max(0, p.s - CTX), p.s),
    suf: text.slice(p.e, p.e + CTX), pos: p.s, color: 'yellow', strike: false, note: '', at: Date.now()
  };
  if ('strike' in changes && !('color' in changes)) h.color = '';
  Object.keys(changes).forEach(function (k) { h[k] = changes[k]; });
  wrapHl(p.ix, p.s, p.e, h);
  notes.highlights.push(h);
  try { window.getSelection().removeAllRanges(); } catch (e) { /* ignore */ }
  return h;
}
function applyHl(changes) {
  var h = editing;
  if (h) { Object.keys(changes).forEach(function (k) { h[k] = changes[k]; }); paint(h); }
  else if (pending) h = newHl(changes);
  if (!h) return;
  saveNotes();
  hidePop();
}
function removeHl(h) {
  unwrapHl(h.id);
  notes.highlights = notes.highlights.filter(function (x) { return x !== h; });
  saveNotes();
}
function noteDialog(h) {
  var target = h || editing, p = pending;
  hidePop();
  openDialog(t('hl_note'), function (box) {
    var quote = el('blockquote', 'dlg-quote', target ? target.text : p.ix.text.slice(p.s, p.e));
    box.appendChild(quote);
    var ta = field(box, t('note_label'), target ? target.note : '', 4);
    dialogButtons(box, function () {
      var v = ta.value.trim();
      if (target) { target.note = v; paint(target); saveNotes(); }
      else if (p) { pending = p; newHl({ note: v }); saveNotes(); pending = null; }
      if (view() === '~notes') renderNotes();
    });
  });
}
function cardDialog(card) {
  openDialog(card.id ? t('cards') : t('card_new'), function (box) {
    var front = field(box, t('card_front'), card.front, 3), back = field(box, t('card_back'), card.back, 4);
    dialogButtons(box, function () {
      var f = front.value.trim(), b = back.value.trim();
      if (!f || !b) { (f ? back : front).focus(); return false; }
      if (card.id) { card.front = f; card.back = b; }
      else notes.cards.push({ id: uid(), sec: card.sec || '', front: f, back: b, at: Date.now() });
      saveNotes();
      if (view() === '~notes') renderNotes();
    });
  });
}
function view() { var v = $('.view.is-current'); return v ? v.dataset.route || v.dataset.id || '' : ''; }
var selTimer = null;
function checkSelection() {
  clearTimeout(selTimer);
  selTimer = setTimeout(function () {
    if (dlg.open || Date.now() - popDown < 1000) return;
    var info = selectionInfo();
    if (info) {
      editing = null; pending = info; fillPop(null);
      placePop(window.getSelection().getRangeAt(0).getBoundingClientRect());
    } else if (pending && !pop.contains(document.activeElement)) hidePop();
  }, 250);
}
document.addEventListener('selectionchange', checkSelection);
$('#main').addEventListener('click', function (e) {
  var m = e.target.closest && e.target.closest('mark.hl');
  if (!m || e.target.closest('a') || selectionInfo()) return;
  var h = notes.highlights.filter(function (x) { return x.id === m.dataset.hl; })[0];
  if (!h) return;
  pending = null; editing = h; fillPop(h);
  placePop(m.getBoundingClientRect());
  var f = $('button', pop);
  if (f) f.focus({ preventScroll: true });
});
document.addEventListener('pointerdown', function (e) {
  if (!pop.hidden && editing && !pop.contains(e.target)) hidePop();
}, true);
window.addEventListener('resize', function () { if (editing) hidePop(); });

/* ---------- bookmarks and "continue where you left off" ---------- */
function visible(n) { return n.getClientRects().length > 0; }
function currentHeading() {
  if (current === null) return null;
  var best = null;
  $$('.sec-body h2, .sec-body h3', ART[current]).forEach(function (h) {
    if (visible(h) && h.getBoundingClientRect().top <= 110) best = h;
  });
  return best;
}
function placeLabel(sec, anchor) {
  var s = S[IDX[sec]], h = anchor ? document.getElementById(anchor) : null;
  return s ? s.title + (h ? ' › ' + h.textContent.trim() : '') : '';
}
function placeHref(sec, anchor) {
  return '#/' + encodeURIComponent(sec) + (anchor ? '/' + encodeURIComponent(anchor) : '');
}
function bookmarkAt(h) {
  var anchor = h ? h.id : '';
  return notes.bookmarks.filter(function (b) { return b.sec === current && b.anchor === anchor; })[0];
}
function bookmarkHere() {
  if (current === null) return;
  var h = currentHeading(), found = bookmarkAt(h);
  if (found) notes.bookmarks = notes.bookmarks.filter(function (b) { return b !== found; });
  else notes.bookmarks.push({ id: uid(), sec: current, anchor: h ? h.id : '', label: placeLabel(current, h ? h.id : ''), at: Date.now() });
  saveNotes();
  updateBookmarkButton(h);
}
function updateBookmarkButton(h) {
  var on = current !== null && !!bookmarkAt(h), b = $('#bm-btn'), label = t(on ? 'bookmark_remove' : 'bookmark_add');
  b.setAttribute('aria-pressed', on ? 'true' : 'false');
  b.setAttribute('aria-label', label);
  b.title = label;
}
$('#bm-btn').addEventListener('click', bookmarkHere);
function onScrolled() {
  if (current === null) return;
  var h = currentHeading(), sub = h && h.closest('.sub-section'), h2 = sub && $('h2', sub);
  store(POS_KEY, JSON.stringify({ sec: current, anchor: h ? h.id : '', at: Date.now() }));
  updateBookmarkButton(h);
  $$('.on-page a', ART[current]).forEach(function (a) {
    if (h2 && a.dataset.h === h2.id) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current');
  });
  if (pending && !pop.hidden) {
    try { placePop(window.getSelection().getRangeAt(0).getBoundingClientRect()); } catch (e) { hidePop(); }
  } else if (editing) hidePop();
}
var scrollTimer = null;
window.addEventListener('scroll', function () {
  if (scrollTimer) return;
  scrollTimer = setTimeout(function () { scrollTimer = null; onScrolled(); }, 300);
}, { passive: true });
function renderHome() {
  var box = $('#home-extra'), nodes = [], pos = loadJson(POS_KEY), due = dueItems().due.length;
  if (isSec(pos.sec)) {
    var a = el('a', 'btn btn-main resume', t('resume') + ': ' + placeLabel(pos.sec, pos.anchor));
    a.href = placeHref(pos.sec, pos.anchor);
    nodes.push(a);
  }
  if (due) {
    var r = el('a', 'btn', t('review_due', { n: due }));
    r.href = '#/~review';
    nodes.push(r);
  }
  box.replaceChildren.apply(box, nodes);
}

/* ---------- display settings ---------- */
var VIEW_OPTS = [
  { key: 'fs', attr: 'data-fs', label: 'font_size', def: '1', values: ['0', '1', '2', '3'] },
  { key: 'w', attr: 'data-width', label: 'line_width', def: 'normal', values: ['narrow', 'normal', 'wide'] },
  { key: 'layout', attr: 'data-layout', label: 'layout_label', def: 'scroll', values: ['scroll', 'paged'] },
  { key: 'video', attr: '', label: 'video_label', def: 'dock', values: ['dock', 'window'] }
];
var viewPop = $('#view-pop'), viewBtn = $('#view-btn');
function optLabel(o, v) {
  if (o.key === 'fs') return 'A';
  return t({ w: 'width_', layout: 'layout_', video: 'video_' }[o.key] + v);
}
function setView(o, v) {
  var h = currentHeading();
  VIEW[o.key] = v;
  store('v2b:view', JSON.stringify(VIEW));
  if (o.attr) root.setAttribute(o.attr, v);
  $$('[data-opt="' + o.key + '"]', viewPop).forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.val === v ? 'true' : 'false'); });
  if (o.key === 'layout' && current !== null) {
    setPage(ART[current], h ? pageOf(h) : 0);
    if (h) h.scrollIntoView(); else window.scrollTo(0, 0);
  }
  MAPS.forEach(function (m) { m.render(); });
}
VIEW_OPTS.forEach(function (o) {
  var g = el('div', 'vgroup'), lab = el('span', 'vlabel', t(o.label)), row = el('div', 'vrow');
  lab.id = 'vlabel-' + o.key;
  g.setAttribute('role', 'group');
  g.setAttribute('aria-labelledby', lab.id);
  var cur = o.values.indexOf(String(VIEW[o.key])) >= 0 ? String(VIEW[o.key]) : o.def;
  o.values.forEach(function (v, i) {
    var b = btn('btn vopt' + (o.key === 'fs' ? ' vs-' + v : ''), optLabel(o, v), o.key === 'fs' ? t('font_size') + ' ' + (i + 1) : null);
    b.dataset.opt = o.key; b.dataset.val = v;
    b.setAttribute('aria-pressed', v === cur ? 'true' : 'false');
    b.addEventListener('click', function () { setView(o, v); });
    row.appendChild(b);
  });
  g.appendChild(lab); g.appendChild(row); viewPop.appendChild(g);
});
function closeViewPop(refocus) {
  if (viewPop.hidden) return;
  viewPop.hidden = true;
  viewBtn.setAttribute('aria-expanded', 'false');
  if (refocus) viewBtn.focus();
}
viewBtn.addEventListener('click', function () {
  if (!viewPop.hidden) { closeViewPop(false); return; }
  viewPop.hidden = false;
  viewBtn.setAttribute('aria-expanded', 'true');
  var f = $('[aria-pressed=true]', viewPop);
  if (f) f.focus();
});
document.addEventListener('pointerdown', function (e) {
  if (!viewPop.hidden && !viewPop.contains(e.target) && e.target !== viewBtn && !viewBtn.contains(e.target)) closeViewPop(false);
}, true);

/* ---------- review queue (spaced repetition) ---------- */
/* Leitner boxes: a known card moves up a box and waits longer; a missed one starts
   over. Questions and terms join once their section is marked as read; a question
   answered wrong joins at once; the reader's own cards always take part. */
var INTERVALS = [0, 1, 3, 7, 16, 35], session = null;
function allItems() {
  var items = RV.filter(function (it) {
    return !!read[it.sec] || (it.kind === 'question' && quiz[it.qid] === 0);
  });
  notes.cards.forEach(function (c) {
    var front = el('div', 'rv-front'), back = el('div', 'rv-back-body');
    front.appendChild(el('p', 'rv-card', c.front));
    back.appendChild(el('p', 'rv-card', c.back));
    items.push({ id: 'c:' + c.id, kind: 'card', sec: c.sec, front: front, back: back });
  });
  return items;
}
function dueItems() {
  var td = today(), items = allItems();
  var due = items.filter(function (it) { var st = review[it.id]; return !st || !(st.due > td); });
  return { due: due, later: items.length - due.length };
}
function refreshBadges() {
  if (!RV) return;
  var n = dueItems().due.length, m = notes.highlights.length + notes.cards.length + notes.bookmarks.length;
  var b1 = $('#badge-review'), b2 = $('#badge-notes');
  if (b1) b1.textContent = n ? String(n) : '';
  if (b2) b2.textContent = m ? String(m) : '';
}
function grade(item, good) {
  var st = review[item.id] || { box: 0 };
  st.box = good ? Math.min((st.box || 0) + 1, INTERVALS.length - 1) : 0;
  st.due = today() + (good ? INTERVALS[st.box] : 0);
  review[item.id] = st;
  store(REVIEW_KEY, JSON.stringify(review));
  session.queue.shift();
  if (!good) session.queue.push(item);
  session.seen++;
  refreshBadges();
  renderReview();
}
function renderReview() {
  var body = $('#review-body');
  if (!session || !session.queue.length) {
    var d = dueItems();
    if (!session || d.due.length) session = { queue: d.due, seen: session ? session.seen : 0 };
  }
  var nodes = [], q = session.queue;
  if (!q.length) {
    nodes.push(el('p', 'rv-empty', t(session.seen ? 'review_done' : 'review_empty')));
    var later = dueItems().later;
    if (later) nodes.push(el('p', 'note', t('review_later', { n: later })));
    body.replaceChildren.apply(body, nodes);
    return;
  }
  var item = q[0], card = el('section', 'rv');
  nodes.push(el('p', 'progress-label', t('review_due', { n: q.length })));
  var meta = el('p', 'rv-meta');
  meta.appendChild(el('span', 'rv-kind', t({ question: 'review_question', term: 'review_term', card: 'review_card' }[item.kind])));
  if (isSec(item.sec)) {
    var go = el('a', '', S[IDX[item.sec]].title);
    go.href = item.kind === 'question' ? placeHref(item.sec, item.qid) : placeHref(item.sec, '');
    meta.appendChild(document.createTextNode(' · '));
    meta.appendChild(go);
  }
  card.appendChild(meta);
  card.appendChild(cleanClone(item.front));
  var back = el('div', 'rv-back');
  back.hidden = true;
  back.appendChild(cleanClone(item.back));
  card.appendChild(back);
  var bar = el('div', 'q-actions rv-bar'), showBtn = btn('btn btn-main', t('review_show'));
  var again = btn('btn', t('review_again')), good = btn('btn btn-main', t('review_good'));
  again.hidden = good.hidden = true;
  showBtn.addEventListener('click', function () {
    back.hidden = false; showBtn.hidden = true; again.hidden = good.hidden = false; good.focus();
  });
  again.addEventListener('click', function () { grade(item, false); focusReview(); });
  good.addEventListener('click', function () { grade(item, true); focusReview(); });
  [showBtn, again, good].forEach(function (b) { bar.appendChild(b); });
  card.appendChild(bar);
  nodes.push(card);
  body.replaceChildren.apply(body, nodes);
}
function focusReview() { var b = $('#review-body .rv-bar .btn:not([hidden])'); if (b) b.focus(); }

/* ---------- my notes page, export and import ---------- */
function download(name, type, text) {
  var url = URL.createObjectURL(new Blob([text], { type: type })), a = el('a');
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
}
function exportJson() {
  var out = { format: 'vid2book-notes', version: 1, book: DATA.bookKey, title: brand(), exported: new Date().toISOString(),
    highlights: notes.highlights, cards: notes.cards, bookmarks: notes.bookmarks };
  download('notes-' + DATA.bookKey + '.json', 'application/json', JSON.stringify(out, null, 2));
}
function quoteMd(text) { return text.split(/\n/).map(function (l) { return '> ' + l; }).join('\n'); }
function exportMd() {
  var out = ['# ' + brand(), ''];
  if (notes.bookmarks.length) {
    out.push('## ' + t('bookmarks'), '');
    notes.bookmarks.forEach(function (b) { out.push('- ' + b.label); });
    out.push('');
  }
  S.forEach(function (s) {
    var hs = notes.highlights.filter(function (h) { return h.sec === s.id; });
    var cs = notes.cards.filter(function (c) { return c.sec === s.id; });
    if (!hs.length && !cs.length) return;
    out.push('## ' + s.title, '');
    hs.forEach(function (h) {
      out.push(quoteMd(h.strike ? '~~' + h.text + '~~' : h.text), '');
      if (h.note) out.push(h.note, '');
    });
    cs.forEach(function (c) { out.push('**' + t('card_front') + ':** ' + c.front, '', '**' + t('card_back') + ':** ' + c.back, ''); });
  });
  var loose = notes.cards.filter(function (c) { return !isSec(c.sec); });
  if (loose.length) {
    out.push('## ' + t('cards'), '');
    loose.forEach(function (c) { out.push('**' + t('card_front') + ':** ' + c.front, '', '**' + t('card_back') + ':** ' + c.back, ''); });
  }
  download('notes-' + DATA.bookKey + '.md', 'text/markdown', out.join('\n'));
}
var ID_OK = /^[a-z0-9]{4,24}$/;
function str(v, max) { return typeof v === 'string' ? v.slice(0, max) : ''; }
function importNotes(text, status) {
  var data = null, n = 0;
  try { data = JSON.parse(text); } catch (e) { data = null; }
  if (!data || data.format !== 'vid2book-notes' || typeof data !== 'object') { status.textContent = t('import_bad'); return; }
  var have = {};
  ['highlights', 'cards', 'bookmarks'].forEach(function (k) { notes[k].forEach(function (x) { have[x.id] = 1; }); });
  function id(v) { return typeof v === 'string' && ID_OK.test(v) && !have[v] ? v : uid(); }
  function keep(x, k) { return x && typeof x === 'object' && !(typeof x.id === 'string' && have[x.id]) && (k === 'cards' || isSec(x.sec)); }
  (Array.isArray(data.highlights) ? data.highlights : []).forEach(function (x) {
    if (!keep(x, 'highlights') || !str(x.text, 5000)) return;
    var h = { id: id(x.id), sec: str(x.sec, 200), text: str(x.text, 5000), pre: str(x.pre, CTX), suf: str(x.suf, CTX),
      pos: typeof x.pos === 'number' ? x.pos : 0, color: COLORS.indexOf(x.color) >= 0 ? x.color : '',
      strike: x.strike === true, note: str(x.note, 5000), at: typeof x.at === 'number' ? x.at : Date.now() };
    if (!h.color && !h.strike) h.color = 'yellow';
    notes.highlights.push(h); n++;
    if (restored[h.sec]) placeHl(h);
  });
  (Array.isArray(data.cards) ? data.cards : []).forEach(function (x) {
    if (!keep(x, 'cards') || !str(x.front, 5000) || !str(x.back, 5000)) return;
    notes.cards.push({ id: id(x.id), sec: str(x.sec, 200), front: str(x.front, 5000), back: str(x.back, 5000), at: typeof x.at === 'number' ? x.at : Date.now() });
    n++;
  });
  (Array.isArray(data.bookmarks) ? data.bookmarks : []).forEach(function (x) {
    if (!keep(x, 'bookmarks')) return;
    var sec = str(x.sec, 200), anchor = str(x.anchor, 300);
    notes.bookmarks.push({ id: id(x.id), sec: sec, anchor: anchor, label: str(x.label, 500) || placeLabel(sec, anchor), at: typeof x.at === 'number' ? x.at : Date.now() });
    n++;
  });
  saveNotes();
  renderNotes();
  $('#notes-status').textContent = t('import_done', { n: n });
}
function itemActions(nodes) { var bar = el('div', 'note-actions'); nodes.forEach(function (n) { bar.appendChild(n); }); return bar; }
function renderNotes() {
  var body = $('#notes-body'), nodes = [];
  var tools = el('div', 'q-actions note-tools'), status = el('p', 'note', '');
  status.id = 'notes-status'; status.setAttribute('role', 'status');
  var ej = btn('btn', t('export_json')), em = btn('btn', t('export_md')), im = btn('btn', t('import_json')), nc = btn('btn', t('card_new'));
  var file = el('input');
  file.type = 'file'; file.accept = 'application/json,.json'; file.hidden = true;
  ej.addEventListener('click', exportJson);
  em.addEventListener('click', exportMd);
  im.addEventListener('click', function () { file.click(); });
  nc.addEventListener('click', function () { cardDialog({ sec: '', front: '', back: '' }); });
  file.addEventListener('change', function () {
    var f = file.files && file.files[0];
    if (!f) return;
    var r = new FileReader();
    r.onload = function () { importNotes(String(r.result), status); };
    r.readAsText(f);
  });
  [nc, ej, em, im, file].forEach(function (n) { tools.appendChild(n); });
  nodes.push(tools, status);
  if (!notes.highlights.length && !notes.cards.length && !notes.bookmarks.length) nodes.push(el('p', '', t('notes_empty')));
  if (notes.bookmarks.length) {
    nodes.push(el('h2', '', t('bookmarks')));
    var ul = el('ul', 'note-list');
    notes.bookmarks.forEach(function (b) {
      var li = el('li', 'note-item'), a = el('a', '', b.label), del = btn('btn', t('delete'));
      a.href = placeHref(b.sec, b.anchor);
      del.addEventListener('click', function () {
        notes.bookmarks = notes.bookmarks.filter(function (x) { return x !== b; }); saveNotes(); renderNotes();
      });
      li.appendChild(a); li.appendChild(itemActions([del])); ul.appendChild(li);
    });
    nodes.push(ul);
  }
  if (notes.highlights.length) {
    nodes.push(el('h2', '', t('highlights')));
    S.forEach(function (s) {
      var hs = notes.highlights.filter(function (h) { return h.sec === s.id; });
      if (!hs.length) return;
      var h3 = el('h3'), link = el('a', '', s.title);
      link.href = placeHref(s.id, '');
      h3.appendChild(link); nodes.push(h3);
      hs.forEach(function (h) {
        var item = el('div', 'note-item'), q = el('blockquote', 'note-quote' + (h.color ? ' hl-' + h.color : '') + (h.strike ? ' hl-strike' : ''), h.text);
        item.appendChild(q);
        if (h.note) item.appendChild(el('p', 'note-text', h.note));
        var go = el('a', 'btn', t('go_to_section'));
        go.href = placeHref(h.sec, 'hl-' + h.id);
        var edit = btn('btn', '✎ ' + t('hl_note')), del = btn('btn', t('delete'));
        edit.addEventListener('click', function () { noteDialog(h); });
        del.addEventListener('click', function () { removeHl(h); renderNotes(); });
        item.appendChild(itemActions([go, edit, del]));
        nodes.push(item);
      });
    });
  }
  if (notes.cards.length) {
    nodes.push(el('h2', '', t('cards')));
    notes.cards.forEach(function (c) {
      var item = el('div', 'note-item note-card');
      item.appendChild(el('p', 'note-front', c.front));
      item.appendChild(el('p', 'note-back', c.back));
      var edit = btn('btn', '✎'), del = btn('btn', t('delete'));
      edit.setAttribute('aria-label', t('cards') + ': ' + c.front);
      edit.addEventListener('click', function () { cardDialog(c); });
      del.addEventListener('click', function () {
        notes.cards = notes.cards.filter(function (x) { return x !== c; });
        delete review['c:' + c.id];
        store(REVIEW_KEY, JSON.stringify(review));
        saveNotes(); renderNotes();
      });
      item.appendChild(itemActions([edit, del]));
      nodes.push(item);
    });
  }
  body.replaceChildren.apply(body, nodes);
}
refreshBadges();

/* ---------- print: everything expanded ---------- */
var reopened = [];
var mapState = [];
window.addEventListener('beforeprint', function () {
  reopened = $$('details').filter(function (d) { return !d.open; });
  reopened.forEach(function (d) { d.open = true; });
  printing = true;
  mapState = MAPS.map(function (m) { var saved = m.setAll(true); m.render(); return saved; });
});
window.addEventListener('afterprint', function () {
  reopened.forEach(function (d) { d.open = false; }); reopened = [];
  printing = false;
  MAPS.forEach(function (m, i) { m.restore(mapState[i]); m.render(); });
  mapState = [];
});

route();
})();
