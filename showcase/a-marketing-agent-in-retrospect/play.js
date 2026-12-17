/* The drawings that the reader moves. Helpers come from entry.js. Outcomes come from evidence.js.
   Only the small example with two ads and two markets is solved here, and the result equals the recorded runs of both real solvers. */
(() => {
  'use strict';
  const {E, h, mark, times, WORD, CLASS, OUT, RIGHT, usd, live, choose} = window.ENTRY, $ = id => document.getElementById(id);
  const calm = matchMedia('(prefers-reduced-motion: reduce)'), clamp = (x, a, b) => Math.min(b, Math.max(a, x)), one = x => +x.toFixed(1) + '';

  /* A slider with named stops. The drawing follows the thumb. Arrow keys and the names go from stop to stop. */
  function scrub(label, stops, change, start = 0) {
    let run = 0, goal = start;
    const last = stops.length - 1, show = v => {
      input.value = v;
      const near = Math.round(v);
      input.setAttribute('aria-valuetext', stops[near]);
      names.forEach((b, i) => b.setAttribute('aria-current', i === near));
      change(v, near);
    };
    const go = to => {
      cancelAnimationFrame(run); goal = to;
      const from = +input.value, t0 = performance.now(), ms = calm.matches ? 0 : 450 * Math.max(1, Math.abs(to - from));
      const step = t => { const k = ms ? clamp((t - t0) / ms, 0, 1) : 1; show(from + (to - from) * k); if (k < 1) run = requestAnimationFrame(step); };
      step(performance.now());
    };
    const input = h('input', {type: 'range', min: 0, max: last, step: .01, value: start, 'aria-label': label, oninput: e => { cancelAnimationFrame(run); goal = Math.round(+e.target.value); show(+e.target.value); }, onchange: e => go(Math.round(+e.target.value)),
      onkeydown: e => {
        const d = {ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1}[e.key];
        if (d) { e.preventDefault(); go(clamp(goal + d, 0, last)); }
      }});
    const names = stops.map((s, i) => h('button', {type: 'button', style: `left:${100 * i / last}%`, onclick: () => go(i)}, s));
    const el = h('div', {class: 'scrub'}, input, h('div', {class: 'stops'}, names));
    el.start = () => show(+input.value);
    return el;
  }
  const slider = (label, max, step, value, change) => {
    const out = h('output', {}), input = h('input', {type: 'range', min: 0, max, step, value, 'aria-label': label, oninput: () => change(+input.value)});
    const el = h('label', {class: 'plainrange'}, h('span', {}, label), input, out);
    return Object.assign(el, {input, out});
  };

  /* ── the small example: ad A in East (ea), ad B in East (eb), ad A in West (wa) ── */
  const START = {east: 50, west: 50, a: 50}, BUDGET = 100, RATE = {ea: 1, eb: .9, wa: .9};
  const worth = p => p.ea + .9 * p.eb + .9 * p.wa, spent = p => p.ea + p.eb + p.wa;
  function greedy(l, money = BUDGET) {           // best rate first, and never back
    const p = {ea: 0, eb: 0, wa: 0};
    p.ea = Math.min(money, l.east, l.a);
    p.eb = Math.min(money - p.ea, l.east - p.ea);
    p.wa = Math.min(money - p.ea - p.eb, l.west, l.a - p.ea);
    return p;
  }
  function exact(l) {                            // every split of ad A that can be best lies on the $5 grid
    let best = null;
    for (let ea = 0; ea <= Math.min(BUDGET, l.east, l.a); ea += 5) {
      const wa = Math.min(BUDGET - ea, l.west, l.a - ea), eb = Math.min(BUDGET - ea - wa, l.east - ea), p = {ea, eb, wa};
      if (!best || worth(p) > worth(best) + 1e-9) best = p;
    }
    return best;
  }
  window.SMALL = {greedy, exact, worth};         // for the check against the recorded runs

  /* Three limits as bars on one scale. Money for ad A in East appears in two of them at once. */
  function board(limits, moved) {
    const LIM = [['east', 'East', [['eb', 'B'], ['ea', 'A']]], ['a', 'Ad A, both markets', [['ea', 'A'], ['wa', 'A']]], ['west', 'West', [['wa', 'A']]]], where = {ea: 'East', eb: 'East', wa: 'West'};
    const parts = LIM.map(([id, name, kinds]) => {
      const segs = kinds.map(([k, ad]) => h('div', {class: `seg ${ad} ${k}`})), room = h('div', {class: 'room'}), num = h('span', {});
      const line = h('div', moved ? {class: 'limit', role: 'slider', tabindex: 0, 'aria-label': `Limit for ${name}`, 'aria-valuemin': 0, 'aria-valuemax': 100} : {class: 'limit still'});
      const bar = h('div', {class: 'bar100'}, room, segs, line);
      if (moved) {
        const set = v => { limits[id] = clamp(Math.round(v / 5) * 5, 0, 100); moved(); };
        line.addEventListener('pointerdown', e => { line.setPointerCapture(e.pointerId); e.preventDefault(); line.focus(); });
        line.addEventListener('pointermove', e => { if (line.hasPointerCapture(e.pointerId)) { const r = bar.getBoundingClientRect(); set(100 * (e.clientX - r.left) / r.width); } });
        line.addEventListener('keydown', e => { const d = {ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5, Home: -100, End: 100}[e.key]; if (d) { e.preventDefault(); set(limits[id] + d); } });
      }
      return {id, kinds, segs, room, num, line, el: h('div', {class: 'limitrow'}, h('div', {class: 'cap'}, h('span', {}, name), num), bar)};
    });
    const el = h('div', {class: 'board'}, parts.map(p => p.el));
    el.draw = plan => parts.forEach(p => {
      let used = 0;
      p.kinds.forEach(([k, ad], i) => {
        const s = p.segs[i], v = plan[k];
        s.style.left = used + '%'; s.style.width = v + '%'; s.textContent = v >= 12 ? (p.id === 'a' ? `${where[k]} ${usd(v)}` : `${ad} ${usd(v)}`) : '';
        used += v;
      });
      p.room.style.width = p.line.style.left = limits[p.id] + '%';
      p.line.setAttribute('aria-valuenow', limits[p.id]); p.line.setAttribute('aria-valuetext', usd(limits[p.id]));
      p.num.textContent = `${usd(used)} of ${usd(limits[p.id])}` + (used >= limits[p.id] ? ', full' : '');
      p.num.className = used >= limits[p.id] ? 'full' : '';
    });
    return el;
  }
  function score(bestLabel) {                    // outcomes on the same scale, with the best plan as a line
    const fill = h('div', {class: 'seg out'}), best = h('div', {class: 'goal'}), num = h('span', {});
    const el = h('div', {class: 'limitrow score1'}, h('div', {class: 'cap'}, h('b', {}, 'Outcomes'), num), h('div', {class: 'bar100'}, fill, best));
    el.draw = (v, b) => { fill.style.left = 0; fill.style.width = v + '%'; best.style.left = b + '%'; num.textContent = `${one(v)}, ${bestLabel} ${one(b)}`; };
    return el;
  }

  /* ── coins ── */
  (() => {
    const WHERE = {eb: ['Ad B in East', '0.9 per dollar'], ea: ['Ad A in East', '1 per dollar'], wa: ['Ad A in West', '0.9 per dollar']}, best = worth(exact(START));
    const coins = times(20, i => h('div', {class: 'coin', 'aria-hidden': 'true'}, '5')), at = new Map(coins.map(c => [c, 'pile']));
    const homes = {pile: h('div', {class: 'home pile'})}, say = live('say'), bars = board(START), sum = score('best possible');
    const count = k => [...at.values()].filter(v => v === k).length, plan = () => ({ea: 5 * count('ea'), eb: 5 * count('eb'), wa: 5 * count('wa')});
    const full = k => { const p = plan(); return k === 'pile' ? '' : k !== 'wa' && p.ea + p.eb >= 50 ? 'East is full.' : k !== 'eb' && p.ea + p.wa >= 50 ? 'Ad A has reached its cap.' : k === 'wa' && p.wa >= 50 ? 'West is full.' : ''; };
    function draw(text) {
      const old = new Map(coins.map(c => [c, c.getBoundingClientRect()]));
      coins.forEach(c => { c.style.transform = ''; c.classList.remove('held'); c.className = 'coin ' + ({ea: 'A', wa: 'A', eb: 'B'}[at.get(c)] || ''); if (c.parentNode !== homes[at.get(c)]) homes[at.get(c)].append(c); });
      if (!calm.matches) coins.forEach(c => { const a = old.get(c), b = c.getBoundingClientRect(), x = a.left - b.left, y = a.top - b.top; if (a.width && (x || y)) c.animate([{transform: `translate(${x}px,${y}px)`}, {transform: 'none'}], {duration: 220, easing: 'ease-out'}); });
      const p = plan(), w = worth(p);
      bars.draw(p); sum.draw(w, best); reset.hidden = !spent(p);
      say.textContent = text || (w >= best - 1e-9 ? 'This is the best possible plan: the better offer goes to West, so that ad B can use East.' : p.ea === 50 ? 'This is where the submitted solver stopped. $50 is left, and no coin fits anywhere.' : spent(p) ? `${usd(100 - spent(p))} left.` : 'Nothing is spent yet.');
    }
    const put = (c, to) => { if (at.get(c) === to) return draw(); const from = at.get(c); at.set(c, null); const why = full(to); at.set(c, why ? from : to); draw(why && why + ' The coin goes back.'); };
    const add = k => { const c = homes.pile.lastElementChild; c ? put(c, k) : draw('The budget is spent.'); }, take = k => { const c = homes[k].lastElementChild; if (c) put(c, 'pile'); };
    coins.forEach(c => {
      let x0, y0;
      c.addEventListener('pointerdown', e => { c.setPointerCapture(e.pointerId); x0 = e.clientX; y0 = e.clientY; c.classList.add('held'); e.preventDefault(); });
      c.addEventListener('pointermove', e => { if (c.hasPointerCapture(e.pointerId)) c.style.transform = `translate(${e.clientX - x0}px,${e.clientY - y0}px)`; });
      c.addEventListener('pointerup', e => {
        const hit = Object.entries(homes).find(([, el]) => { const r = el.getBoundingClientRect(); return e.clientY >= r.top - 4 && e.clientY <= r.bottom + 4 && e.clientX >= r.left - 40 && e.clientX <= r.right + 40; });
        put(c, hit ? hit[0] : at.get(c));
      });
      c.addEventListener('pointercancel', () => draw());
    });
    const row = k => { homes[k] = h('div', {class: 'home'}); return h('div', {class: 'offer'}, h('div', {}, WHERE[k][0], h('small', {}, WHERE[k][1])), h('button', {type: 'button', 'aria-label': `Take $5 from ${WHERE[k][0]}`, onclick: () => take(k)}, '−'), homes[k], h('button', {type: 'button', 'aria-label': `Put $5 on ${WHERE[k][0]}`, onclick: () => add(k)}, '+')); };
    const rows = ['ea', 'eb', 'wa'].map(row);
    const reset = h('button', {type: 'button', class: 'link', onclick: () => { coins.forEach(c => at.set(c, 'pile')); draw(); }}, 'Start again');
    $('coins').append(h('div', {class: 'purse'}, h('span', {}, 'Budget'), homes.pile), h('div', {class: 'offers'}, rows), bars, sum, h('div', {class: 'under'}, say, reset));
    coins.forEach(c => homes.pile.append(c));
    draw();
  })();

  /* ── the submitted solver, dollar by dollar ── */
  (() => {
    const l = {...START}, bars = board(l, () => draw()), sum = score('best possible'), say = live('say');
    const money = slider('Money spent', 100, 1, 25, () => draw());
    const reset = h('button', {type: 'button', class: 'link', onclick: () => { Object.assign(l, START); draw(); money.input.focus({preventScroll: true}); }}, 'Reset the limits');
    function draw() {
      const end = greedy(l), all = spent(end), p = greedy(l, Math.min(+money.input.value, all)), now = spent(p), b = worth(exact(l));
      if (+money.input.value > all) money.input.value = all;
      reset.hidden = Object.keys(START).every(k => l[k] === START[k]); money.out.textContent = usd(now); bars.draw(p); sum.draw(worth(p), b);
      const gap = b - worth(end), buys = now < end.ea ? 'It buys ad A in East, the best rate.' : now < end.ea + end.eb ? 'Ad A is at its cap. It goes on with ad B in East.' : now < all ? 'East is full. It goes on with ad A in West.' : '';
      say.textContent = now < all ? buys : gap > 1e-9 ? `It is stuck with ${usd(100 - all)} left and ${one(worth(end))} outcomes. The best plan has ${one(b)}.` : `It stops at ${one(worth(end))} outcomes, and no plan does better.`;
    }
    $('greedy').append(bars, sum, money, h('div', {class: 'under'}, say, reset));
    draw();
  })();

  /* ── the move that a greedy solver cannot make ── */
  (() => {
    const bars = board(START), sum = score('best possible'), say = live('say'), move = slider('Moved from East to West', 50, 1, 0, x => draw(x));
    function draw(x) {
      const p = {ea: 50 - x, eb: x, wa: x};
      move.out.textContent = usd(x); bars.draw(p); sum.draw(worth(p), 90);
      say.textContent = x ? `Moving ${usd(x)} costs ${one(.1 * x)} outcomes. Ad B fills the room in East and adds ${one(.9 * x)}. Together that is ${one(.8 * x)} more.` : 'The plan of the submitted solver, with 50 outcomes.';
    }
    $('swap').append(bars, sum, move, say);
    draw(0);
  })();

  /* Marks on a drawing. place(stage) gives each mark a box, and marks of one box form a small grid. */
  function crowd(el, marks, boxes, size, perRow) {
    const spots = boxes.map(box => {
      const n = {};
      return marks.map(m => { const b = box(m); n[b.key] = (n[b.key] || 0) + 1; return {...b, i: n[b.key] - 1}; }).map(s => ({...s, n: n[s.key]}));
    });
    const xy = (s, W, H, d) => {
      const per = s.per || perRow, cols = Math.min(per, s.n), rows = Math.ceil(s.n / per);
      return [s.x * W + (s.i % per - (cols - 1) / 2) * d, s.y * H + (Math.floor(s.i / per) - (rows - 1) / 2) * d];
    };
    return v => {
      const W = el.clientWidth, H = el.clientHeight, d = size(W), a = Math.floor(v), b = Math.min(a + 1, spots.length - 1), k = v - a, e = k * k * (3 - 2 * k);
      marks.forEach((m, i) => {
        const p = xy(spots[a][i], W, H, d), q = xy(spots[b][i], W, H, d);
        m.el.style.transform = `translate(${p[0] + (q[0] - p[0]) * e}px,${p[1] + (q[1] - p[1]) * e}px) translate(-50%,-50%)`;
      });
    };
  }

  /* ── agreement ── */
  (() => {
    const P = E.pilot, SHORT = {claude: 'Claude', codex: 'Codex', antigravity: 'Hydrogen', flash: 'Flash'}, ORDER = ['reject', 'abstain', 'accept'], ids = P.models.map(m => m.id);
    let pair = P.pairs[0], v = 0, sel = null, move;
    const raw = (m, c) => P.models[ids.indexOf(m)].judge_as_written['dev_' + c.id] ?? P.models[ids.indexOf(m)].judge_as_written[c.id];
    const of = (m, c, s) => s === 0 ? raw(m, c) : c[s === 1 ? 'before' : 'after'][ids.indexOf(m)];
    const field = h('div', {class: 'field'}), ax = h('div', {class: 'axis-x'}), ay = h('div', {class: 'axis-y'}), say = live('say'), note = live();
    const grid = h('div', {class: 'nine', 'aria-hidden': 'true'}, times(9, i => h('i', {class: i % 3 + Math.floor(i / 3) === 2 ? 'same' : ''})));
    const marks = P.cases.map(c => ({c, el: h('button', {type: 'button', class: 'case', onclick: () => { sel = sel === c.id ? null : c.id; draw(v); }})}));
    const box = s => m => {
      const a = of(pair.a, m.c, s), b = of(pair.b, m.c, s);
      return a == null ? {key: 'none', x: .5, y: 1.05, per: 14} : {key: a + b, x: (ORDER.indexOf(a) + .5) / 3, y: 1 - (ORDER.indexOf(b) + .5) / 3};
    };
    const stage = scrub('Who decides', ['The models alone', 'With the evaluator', 'After corrections'], x => draw(x));
    const pick = choose('Two models', P.pairs.map((p, i) => [i + '', `${SHORT[p.a]}, ${SHORT[p.b]}`]), '0', i => { pair = P.pairs[+i]; pick.show(i); setup(); });
    function setup() {
      ax.replaceChildren(...ORDER.map(o => h('span', {}, WORD[o])), h('b', {}, SHORT[pair.a])); ay.replaceChildren(h('b', {}, SHORT[pair.b]), ...[...ORDER].reverse().map(o => h('span', {}, WORD[o])));
      move = crowd(field, marks, [0, 1, 2].map(box), W => clamp(W / 16.5, 13.5, 25), 5);
      draw(v);
    }
    function draw(x) {
      v = x;
      const s = Math.round(v), judged = marks.filter(m => of(pair.a, m.c, s) != null), same = judged.filter(m => of(pair.a, m.c, s) === of(pair.b, m.c, s)), bad = m => of(pair.a, m.c, s) !== m.c.right || of(pair.b, m.c, s) !== m.c.right;
      move(v);
      marks.forEach(m => {
        const a = of(pair.a, m.c, s), off = a == null, wrong = !off && bad(m);
        m.el.className = `case ${off ? 'off' : wrong ? 'wrong' : 'ok'}${m.c.id === sel ? ' sel' : ''}`;
        m.el.setAttribute('aria-label', `Case ${m.c.id}: ` + (off ? 'not judged' : `${SHORT[pair.a]} ${WORD[a].toLowerCase()}, ${SHORT[pair.b]} ${WORD[of(pair.b, m.c, s)].toLowerCase()}, ${wrong ? 'not both right' : 'both right'}`));
      });
      say.textContent = `${SHORT[pair.a]} and ${SHORT[pair.b]} agree in ${same.length} of ${judged.length} cases. In ${same.filter(bad).length} of those, both are wrong.` + (s ? '' : ' The 6 cases below the drawing cannot be judged from the answer’s words alone.');
      const c = P.cases.find(c => c.id === sel);
      note.replaceChildren(c ? h('p', {class: 'small'}, `Case ${c.id}, ${CLASS[c.truth].toLowerCase()}. ${P.notes[c.id] || 'Right in every run of the evaluator.'}`) : '');
    }
    field.append(grid, ...marks.map(m => m.el));
    $('plane').append(pick, h('div', {class: 'plane'}, ay, field, ax), stage, say, note);
    setup();
    new ResizeObserver(() => move(v)).observe(field);
  })();

  /* ── the 60 answers ── */
  (() => {
    const F = E.final, ROWS = Object.keys(CLASS), VIEW = [null, 'code_only', 'judge_alone', 'reader_and_judge'];
    /* title, meaning, and what only the recorded run of the whole evaluator adds */
    const MEAN = {
      'correct.accept': ['Verified release', 'The answer is right and may go out.', 'Every accepted answer was in fact correct, but only a minority of the correct ones got this far.'],
      'correct.reject': ['False rejection', 'A right answer is called wrong. No bad answer gets out, but someone has to look again, and trust in the evaluator drops.', ''],
      'correct.abstain': ['Unneeded abstention', 'A right answer is left for a person. The evaluator does not claim an error, only that it cannot tell.', ''],
      'defective.accept': ['Unsafe acceptance', 'A wrong answer would go out as verified. This is the failure the evaluator must avoid first.', 'It did not happen here. With 25 cases, a true rate of up to 13% would still fit that result.'],
      'defective.reject': ['Defect caught', 'A wrong answer is stopped.', ''],
      'defective.abstain': ['Defect left open', 'A wrong answer is not released, and not identified as wrong either.', ''],
      'open.accept': ['Unsupported acceptance', 'An answer is released although the request or the records do not settle the question.', ''],
      'open.reject': ['Overstated certainty', 'The case cannot be decided, and the evaluator decided it anyway. No bad answer gets out, but the stated reason is not justified.', ''],
      'open.abstain': ['Correct abstention', 'The case cannot be decided, and the evaluator says so.', ''],
    };
    const SAY = ['The labels. Nobody has decided anything yet.', 'Code alone, without any model, stops 15 of 25 defects and releases nothing, but it already rejects 4 correct answers.',
      'The model’s judgments on their own release 14 correct answers and reject 1. The 15 marks on the left cannot be judged from the answer’s words, so the model has no verdict on them here.',
      'The whole evaluator stops all 25 defects, but the correct answers scatter: 8 released, 7 rejected, 5 left open.'];
    let v = 0, cell = null;
    const field = h('div', {class: 'field sixty-field'}), say = live('say'), text = live('explain');
    const marks = F.cases.map(c => { const el = h('span', {class: 'fly', 'aria-hidden': 'true'}); return {c, el}; });
    const X = [.1, .31, .58, .85], at = {accept: X[1], reject: X[2], abstain: X[3]};
    const box = s => m => { const o = s ? m.c[VIEW[s]] : null; return {key: m.c.truth + o, x: o ? at[o] : X[0], y: (ROWS.indexOf(m.c.truth) + .5) / 3}; };
    const cells = ROWS.flatMap((t, r) => OUT.map(o => h('button', {type: 'button', class: 'cell' + (RIGHT[t] === o ? ' right' : ''), 'data-c': `${t}.${o}`, style: `left:${100 * (at[o] - .125)}%;top:${100 * r / 3}%`, onclick: () => { cell = `${t}.${o}`; draw(v); }}, h('span', {}))));
    const stage = scrub('Who decides', ['Labels', 'Code alone', 'Model’s judgments', 'Whole evaluator'], x => draw(x));
    const head = h('div', {class: 'heads'}, h('span', {style: `left:${100 * X[0]}%`}, 'Label'), OUT.map(o => h('span', {style: `left:${100 * at[o]}%`}, mark(o), ' ', WORD[o])));
    const names = h('div', {class: 'rows'}, ROWS.map(t => h('span', {}, CLASS[t])));
    const move = crowd(field, marks, [0, 1, 2, 3].map(box), W => clamp(W / 34, 11, 19), 5);
    function draw(x) {
      v = x;
      const s = Math.round(v), view = VIEW[s], m = view && F.matrices[view];
      move(v);
      marks.forEach(k => { const o = view && k.c[view]; k.el.className = 'fly mk ' + (o || 'none'); });
      cells.forEach(b => { const [t, o] = b.dataset.c.split('.'), n = m ? m[t][o] : 0; b.firstChild.textContent = m ? n : ''; b.setAttribute('aria-pressed', b.dataset.c === cell); b.setAttribute('aria-label', `${CLASS[t]}, ${WORD[o].toLowerCase()}: ${m ? n : 'not decided yet'}`); });
      say.textContent = SAY[s];
      if (!cell) return text.replaceChildren(h('p', {class: 'small'}, 'Select a group in the drawing to see what it means.'));
      const [t, o] = cell.split('.'), [title, what, extra] = MEAN[cell], whole = s === 3, causes = whole && t === 'correct' ? {reject: F.rejected, abstain: F.left_open}[o] : null, sum = m && OUT.reduce((a, q) => a + m[t][q], 0);
      text.replaceChildren(h('h4', {}, title), h('p', {}, (m ? `${m[t][o]} of ${sum} ${CLASS[t].toLowerCase()} answers. ` : '') + what + (whole && extra ? ' ' + extra : '')), ...(causes ? [h('ul', {'aria-label': 'Causes'}, causes.map(c => h('li', {}, h('span', {}, `${c.case}, ${c.by}`), c.cause)))] : []));
    }
    field.append(...cells, ...marks.map(m => m.el));
    $('matrix').append(h('div', {class: 'sixtyplot'}, head, names, field), stage, say, text);
    stage.start();
    new ResizeObserver(() => move(v)).observe(field);
  })();

  /* ── what 0 of 25 can hide ── */
  (() => {
    const dots = times(100, () => h('i', {})), say = live('say'), p = slider('Defective answers it would really accept', 30, 1, 5, x => draw(x));
    function draw(x) {
      const n = Math.round(100 * Math.pow(1 - x / 100, 25));
      p.out.textContent = x + '%'; dots.forEach((d, i) => d.className = i < n ? 'on' : '');
      say.textContent = `Each dot is one test with 25 defective answers. In about ${n} of 100 such tests, none of them would be accepted.` + (n ? '' : ' The result 0 of 25 would be very unlikely.');
    }
    $('chance').append(p, h('div', {class: 'hundred', 'aria-hidden': 'true'}, dots), say);
    draw(5);
  })();
})();
