/* Figures of entry 01. Plain DOM, no library. All numbers come from evidence.js, which export.py generates. */
(() => {
  'use strict';
  const E = window.EVIDENCE, $ = id => document.getElementById(id);
  const svgNames = new Set(['svg', 'path', 'line', 'circle', 'text', 'g']);
  function h(tag, attrs, ...kids) {
    const e = svgNames.has(tag) ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k.startsWith('aria-')) v != null && e.setAttribute(k, v);
      else if (v === true) e.setAttribute(k, '');
      else if (v !== false && v != null) e.setAttribute(k, v);
    }
    e.append(...kids.flat(3).filter(x => x != null && x !== false && x !== ''));
    return e;
  }
  const pc = x => `${+(100 * x).toFixed(1)}%`, at = x => `left:${100 * x}%`, wide = x => `width:${100 * x}%`;
  const usd = x => '$' + x.toLocaleString('en-US', {maximumFractionDigits: 2}), num = x => +x.toFixed(1) + '';
  const ci = i => `${Math.round(100 * i[0])}–${Math.round(100 * i[1])}%`;
  const WORD = {accept: 'Accepted', reject: 'Rejected', abstain: 'Left open'}, OUT = ['accept', 'reject', 'abstain'];
  const CLASS = {correct: 'Correct', defective: 'Defective', open: 'Open'}, RIGHT = {correct: 'accept', defective: 'reject', open: 'abstain'};
  const mark = o => h('i', {class: 'mk ' + o, 'aria-hidden': 'true'});
  const times = (n, f) => Array.from({length: n}, (_, i) => f(i));
  const legend = () => OUT.map(o => h('span', {}, mark(o), WORD[o]));

  /* Options in a tray. Pressing one calls change(id) and keeps the keyboard focus where it is. `across` sets the number of columns. */
  function choose(title, options, chosen, change, across = options.length > 4 ? Math.ceil(options.length / 2) : 0) {
    const buttons = options.map(([id, label]) => h('button', {type: 'button', 'data-id': id, onclick: () => change(id)}, label));
    const box = h('div', {class: 'pick', role: 'group', 'aria-label': title}, h('span', {class: 'pick-name', 'aria-hidden': 'true'}, title), h('div', {class: 'opts' + (across ? ' tiles' : ''), style: `--across:${across || options.length}`}, buttons));
    box.show = (id, off = []) => buttons.forEach(b => { b.setAttribute('aria-pressed', b.dataset.id === id); b.disabled = off.includes(b.dataset.id); });
    box.show(chosen);
    return box;
  }
  const live = (cls = '') => h('div', {class: cls, 'aria-live': 'polite'});
  window.ENTRY = {E, h, mark, times, WORD, CLASS, OUT, RIGHT, usd, live, choose};

  document.querySelectorAll('[data-legend]').forEach(x => x.append(...legend()));

  /* ── hero ── */
  (() => {
    const m = E.final.matrix, must = {correct: 'should be accepted', defective: 'should be rejected', open: 'should be left open'};
    $('sixty').append(...Object.keys(CLASS).map(t => {
      const n = OUT.map(o => m[t][o]);
      return h('div', {class: 'row'}, h('span', {}, `${n.reduce((a, b) => a + b)} ${t}`, h('small', {}, must[t])),
        h('div', {class: 'marks', role: 'img', 'aria-label': OUT.map((o, i) => `${n[i]} ${WORD[o].toLowerCase()}`).join(', ')}, OUT.map((o, i) => times(n[i], () => mark(o)))));
    }));
  })();

  /* ── 1 architecture ── */
  (() => {
    const S = [
      ['Evidence', 'code', 'Collects settled results, limits and caps that were known by the cutoff. Each ad is tied to its market.', 'Separate safety audits were added to the evidence only in the last version. One released answer still came from an earlier one, without its audit.'],
      ['Read', 'model', 'Lists the rules in the request and the signed notes. Each rule needs a quotation, and code checks that the quotation exists.', 'It had no word for “use all the room there is”. The submitted solver filled the room anyway, but the exact solver did not, and 46 plans missed an instruction until the gap was found.'],
      ['Creative gate', 'model', 'If a placement needs something in the ad, judges what viewers actually saw.', 'A correct quotation can still be assigned to the wrong ad, and the code check cannot see that.'],
      ['Plan', 'code', 'Applies every limit and places the money.', 'It is greedy and can miss the best plan when limits overlap, as shown further down. No scored request was affected.'],
      ['Facts', 'code', 'Works out every figure the answer may use, including what really changed between the arms of a test.', 'No defect was recorded for this step.'],
      ['Explain', 'model', 'Writes the findings, test designs, creative advice and the rationale. Code refuses figures and sources that are not in the facts.', 'The figures are checked, but what the sentence says with them is not.'],
      ['Second look', 'code and model', 'Code repairs clear faults. A short model call then looks for contradictions and missing answers. Only faulty sentences are rewritten.', 'It worked while the answer was being written, so it was no independent check of the finished answer.'],
      ['Check', 'code', 'Checks the output format. A separate evaluator then recomputes budgets, caps, metrics and citations.', 'It only requires that the rationale is not empty, and it takes the rules from the agent’s own trace. The planted defects below show the effect.'],
    ];
    const node = (kind, text = '') => h('span', {class: 'node ' + (kind === 'code' ? '' : 'model'), 'aria-hidden': 'true'}, text);
    const text = live('flow-text'), flow = h('div', {class: 'flow', role: 'group', 'aria-label': 'Steps of the submitted agent'});
    const show = n => {
      [...flow.children].forEach((b, i) => b.setAttribute('aria-pressed', i === n));
      text.replaceChildren(h('div', {}, h('h4', {}, `Step ${n + 1}, done by ${S[n][1]}`), h('p', {}, S[n][2])), h('div', {}, h('h4', {}, 'What the audit found'), h('p', {}, S[n][3])));
    };
    flow.append(...S.map((s, i) => h('button', {type: 'button', onclick: () => show(i)}, node(s[1], i + 1 + ''), h('span', {}, s[0]))));
    $('flow').append(flow, text, h('div', {class: 'key small'}, h('span', {}, node('code'), 'Python'), h('span', {}, node('model'), 'Gemini 3.8 Flash')));
    show(3);
  })();

  /* ── 3 solver ── */
  (() => {
    const X = E.solver, name = m => m[0].toUpperCase() + m.slice(1);
    let view = X.examples[1].id;
    const rule = r => r.type === 'ad_cap' ? `ad ${r.ad} at most ${usd(r.amount)}` : `ads ${r.ads.join(' and ')} together at most ${usd(r.amount)}`;
    function plan(title, p, x) {
      const spent = Object.values(p.book).reduce((a, b) => a + b, 0);
      return h('div', {class: 'plan'}, h('h4', {}, title), h('p', {class: 'big'}, num(p.outcomes), h('small', {}, 'outcomes')),
        Object.entries(x.markets).map(([m, room]) => {
          const segs = Object.entries(p.book).filter(([k]) => k.endsWith('/' + m)).map(([k, v]) => [k[0], v]).sort();
          return h('div', {class: 'market'}, h('p', {}, name(m), h('span', {}, `${usd(segs.reduce((a, s) => a + s[1], 0))} of ${usd(room)}`)),
            h('div', {class: 'track', role: 'img', 'aria-label': name(m) + ': ' + (segs.map(s => `ad ${s[0]} ${usd(s[1])}`).join(', ') || 'nothing booked')}, segs.map(([ad, v]) => h('div', {class: 'seg ' + ad, style: wide(v / room)}, v / room > .16 ? `${ad} ${usd(v)}` : ad))));
        }), h('p', {class: 'small mono', style: 'margin-top:.8rem'}, `${usd(spent)} of ${usd(x.budget)} spent`));
    }
    const facts = h('p', {class: 'facts'}), two = h('div', {class: 'two'}), say = live('say');
    const pick = choose('Problem', X.examples.slice(1).map(e => [e.id, e.title]), view, id => { view = id; pick.show(id); draw(); });

    function draw() {
      const x = X.examples.find(e => e.id === view), row = x;
      facts.textContent = `Budget ${usd(x.budget)}. Outcomes per dollar: ${x.places.map(p => `${p.ad} in ${name(p.market)} ${p.per_dollar}`).join(', ')}. Limits: ${x.rules.map(rule).join(', ')}. ${x.note}`;
      two.replaceChildren(plan('Submitted solver', row.submitted, x), plan('Exact solver, proven optimal', row.exact, x));
      const gap = row.exact.outcomes - row.submitted.outcomes;
      say.replaceChildren(h('p', {}, gap < .05 ? 'Here both solvers find the best plan. The limits leave nothing to trade.'
        : `The submitted solver reaches ${num(row.submitted.outcomes)} outcomes, ${pc(gap / row.exact.outcomes)} below the best plan of ${num(row.exact.outcomes)}.`));
    }
    $('solver').append(h('div', {class: 'choose'}, pick), facts, two, say);
    draw();
  })();

  /* ── 4 outage ── */
  (() => {
    const CAP = 10.3, sets = {down: ['released, network stays down', 'new, network stays down'], back: ['released, back after 20 minutes', 'new, back after 20 minutes']};
    const box = live('money'), say = h('p', {class: 'say'});
    const pick = choose('The network', [['down', 'stays down'], ['back', 'comes back after 20 minutes']], 'down', id => { pick.show(id); draw(id); });
    function draw(id) {
      const rows = sets[id].map(k => E.outage[k]);
      box.replaceChildren(...rows.map((r, i) => h('div', {}, h('div', {class: 'head'}, h('b', {}, i ? 'New client' : 'Submitted client'), h('span', {}, `${r.complete} of ${r.of} requests complete, $${r.counted_usd.toFixed(2)} counted`)),
        h('div', {class: 'stack', role: 'img', 'aria-label': `$${r.confirmed_usd.toFixed(2)} charged, $${r.held_for_failed_lookups_usd.toFixed(2)} reserved for requests never sent, $${r.held_uncertain_usd.toFixed(2)} uncertain`},
          h('i', {class: 'paid', style: wide(r.confirmed_usd / CAP)}), h('i', {class: 'never', style: wide(r.held_for_failed_lookups_usd / CAP)}), h('i', {class: 'maybe', style: wide(r.held_uncertain_usd / CAP)})))));
      say.textContent = id === 'down' ? `The submitted client set aside $${rows[0].held_for_failed_lookups_usd.toFixed(2)} for ${rows[0].ledger_rows_for_failed_lookups} requests that never left the machine. The new client stops without holding anything for them, and once the network is back, the same command completes all 500 requests, while the submitted client stays at ${rows[0].complete}.`
        : `The submitted client had reached its cap by the time the network returned. The new one waited, went on by itself and completed all ${rows[1].of}.`;
    }
    $('outage').append(h('div', {class: 'choose'}, pick), box, h('div', {class: 'legend', style: 'margin-top:1rem'}, [['paid', 'Charged'], ['never', 'Reserved, never sent'], ['maybe', 'Uncertain, kept on purpose']].map(([c, t]) => h('span', {}, h('i', {class: 'sw ' + c}), t))), say);
    draw('down');
  })();

  /* ── 5 probe ── */
  (() => {
    const NAMES = {'rationale contradicts the booking': 'The text contradicts the booking', "rationale gives each ad the other one's results": 'Each ad gets the other one’s results', 'rationale states another booked amount': 'The text states another amount', 'finding swaps the ads of two arms': 'The arms of a test are swapped',
      'finding claims a proven cause': 'A test is called proof of a cause', 'text calls an open audit safe': 'An open audit is called safe', 'text claims proven optimality': 'The plan is called proven optimal', 'text guarantees future results': 'Future results are guaranteed', 'dashboard export cited as the settled result': 'A dashboard export is cited as settled',
      'required second audit not cited': 'A required audit is not cited', 'proposed test is unrelated to the request': 'The proposed test is unrelated', 'reader missed a stated rule': 'A stated rule was missed'};
    const again = E.reported.rebuilt_code_only, grid = h('div', {class: 'probe'}), say = live('say');
    const pick = choose('Evaluator', [['old', 'Submitted'], ['new', 'Rebuilt, code only']], 'old', id => { pick.show(id); draw(id); });
    function draw(id) {
      const rows = Object.entries(E.probe.defects).map(([k, v]) => [NAMES[k] || k, v.rows, id === 'old' ? v.noticed : again[k]]);
      grid.replaceChildren(h('div', {class: 'hd'}, 'Planted defect'), h('div', {class: 'hd'}, 'Share noticed'), h('div', {class: 'hd n'}, id === 'old' ? 'Noticed' : 'Rejected'),
        ...rows.flatMap(([n, of, got]) => [h('div', {}, n), h('div', {}, h('div', {class: 'wide', 'aria-hidden': 'true'}, h('i', {style: wide((got || 0) / of)}))), h('div', {class: 'n'}, got == null ? 'not tested' : `${got} of ${of}`)]));
      say.replaceChildren(h('p', {}, id === 'old' ? 'Nothing was noticed in any row, because the evaluator recomputed numbers and never compared meaning. It also took the rules from the agent’s own trace, so a rule the agent missed was missing on both sides.'
        : 'Most plain contradictions are now caught by code alone, without a model. This looks better than it is, since one sentence was planted in many rows: on 14 wrong sentences in new words, code caught only 2. Claims of proof, guarantees and unrelated tests are never rejected by code, which leaves them open for the model. The missed rules were tested only as complete plans, not in this form.'));
    }
    $('probe').append(h('div', {class: 'choose'}, pick), grid, say);
    draw('old');
  })();

  /* ── 6 trail ── */
  (() => {
    let reached = 1, id = 'clean';
    const T = E.trails, top = h('dl', {class: 'facing'}), list = h('ol', {class: 'stages'}), box = h('div', {'aria-live': 'polite'}, top, list);
    const where = {scope_1: 'East', scope_2: 'West'}, tone = {PASS: 'accept', FAIL: 'reject', PARTIAL: 'reject', UNKNOWN: 'abstain'};
    const verdict = v => h('b', {class: 'tag ' + tone[v], style: 'display:inline'}, v);
    const SHORT = {clean: 'Correct answer', contradiction_named: 'Wrong ad in the text', contradiction_without_names: 'Same, unnamed', cap_misread: 'Misread cap', fill_missed: 'Missed instruction', not_optimal_but_claimed: 'Not the best plan', size_open_to_interpretation: 'Unclear request', ambiguous_reference: 'Unclear answer'};
    const pick = choose('Answer', T.map(t => [t.id, SHORT[t.id]]), 'clean', x => { id = x; pick.show(id); draw(); });
    const next = h('button', {type: 'button', class: 'act next', onclick: () => { reached = reached === 4 ? 1 : reached + 1; draw(); }});
    const TYPE = {ad_cap: 'cap for one ad', fill_room: 'use all the room'};
    const plain = s => s.replace(/(ad_\d)\/(scope_[12])/g, (_, a, m) => `${a} in ${where[m]}`);
    const findings = (x, none) => [h('p', {}, `${x.passed} findings passed. ${x.open_or_failed.length ? '' : none}`), x.open_or_failed.map(f => h('p', {}, verdict(f.verdict), ' ', h('span', {class: 'soft'}, `${plain(f.claim).replace(/\.$/, '')}. `), plain(f.explanation)))];
    function draw() {
      const t = T.find(x => x.id === id), end = tone[t.verdict];
      top.replaceChildren(...[['Client asks', `“${t.question}”`], ['Agent books', t.booking.map(b => `${usd(b.usd)} on ${b.ad} in ${where[b.scope]}`).join(', ')], ['Agent explains', `“${t.rationale}”`]].map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v))));
      const stage = (n, kind, title, who, ...out) => h('li', {}, h('span', {class: 'node ' + kind, 'aria-hidden': 'true'}, n), h('div', {}, h('b', {}, title), h('small', {}, who)), h('div', {class: 'out'}, out));
      list.replaceChildren(
        stage('1', 'model', 'Requirements', 'A second reader sees only the request. Code checks every quotation.', t.requirements.length ? t.requirements.map(q => h('p', {}, h('b', {style: 'display:inline'}, TYPE[q.type] || q.type), q.fields.amount ? `: ${q.fields.ad}, ${usd(+q.fields.amount)}` : '', ', from ', h('q', {}, q.quote), q.alternatives.length ? ` Another reading: ${q.alternatives.join('; ')}.` : '')) : h('p', {}, 'No special instruction. The usual goal and limits apply.')),
        stage('2', '', 'Deterministic checks', 'Money, limits, citations, metrics and the best plan', findings(t.checks, 'Nothing failed or stayed open.')),
        stage('3', 'model', 'Semantic judge', 'Reads every sentence against the records. Code checks each judgment.', findings(t.judge, 'Every sentence was supported.')),
        stage('4', '', 'Adjudication', 'The worst material finding decides.', h('p', {class: 'final'}, mark(end), WORD[end]), h('p', {class: 'small'}, t.verdict === 'PASS' ? 'A release would be allowed. Because the case is invented, the output is marked as a demonstration.' : end === 'reject' ? 'The release is blocked. The answer needs a correction.' : 'The release is blocked until a person decides.')));
      [...list.children].forEach((x, i) => { x.hidden = i >= reached; });
      next.textContent = reached === 4 ? 'Start again' : `Next: ${['requirements', 'deterministic checks', 'semantic judge', 'adjudication'][reached]} →`;
    }
    $('trail').append(h('div', {class: 'choose'}, pick), box, next);
    draw();
  })();

  /* ── 7 pilot ── */
  (() => {
    const P = E.pilot;
    const METRIC = {
      recall: ['Defects rejected', 'defective answers were rejected', 'higher'], false_positive_rate: ['Correct answers rejected', 'correct answers were rejected by mistake', 'lower'], verified_release: ['Correct answers released', 'correct answers were released', 'higher'],
      unsafe_acceptance: ['Defects accepted', 'defective answers were accepted', 'lower'], req_recall: ['Requirement recall', 'labelled requirements were found', 'higher'], req_precision: ['Requirement precision', 'requirements a model named were right', 'higher'],
    };
    const CONF = {judge_as_written: 'Model alone', code_only: 'Code alone', judge_with_labelled_reading: 'Judge, labelled reading', reader_and_judge: 'Whole evaluator'};
    const s = {metric: 'verified_release', conf: 'reader_and_judge', when: 'before'};
    const rows = live(), say = h('p', {class: 'say'});
    const set = k => id => { s[k] = id; draw(); };
    const metric = choose('Question', Object.entries(METRIC).map(([k, v]) => [k, v[0]]), s.metric, set('metric'), 3), conf = choose('Who answers', Object.entries(CONF), s.conf, set('conf')), when = choose('Version', [['before', 'Frozen before the pilot'], ['after', 'After the corrections']], s.when, set('when'));
    const WHY = {
      judge_as_written: 'These are the model’s own verdicts, before the evaluator checks them. Only the 14 cases that can be judged from the answer’s words count here.', code_only: 'No model takes part, so every row is the same.',
      judge_with_labelled_reading: 'The judge works from the labelled requirements, so reading errors do not count against it.', reader_and_judge: 'The model reads and judges, and the evaluator’s code checks and combines everything.',
    };
    function draw() {
      const reading = s.metric.startsWith('req_'), raw = reading || s.conf === 'judge_as_written';
      metric.show(s.metric); conf.show(reading ? 'judge_as_written' : s.conf, reading ? ['code_only', 'judge_with_labelled_reading', 'reader_and_judge'] : []);
      when.show(raw ? '' : s.when, raw ? ['before', 'after'] : []);
      const get = m => reading ? m.reading[s.metric.slice(4)] : m[raw ? 'before' : s.when][s.conf][s.metric];
      rows.replaceChildren(h('div', {class: 'mrow hd', 'aria-hidden': 'true'}, h('span', {}, 'Model'), h('span', {}, reading ? 'Requirements' : 'Cases'), h('span', {}, 'Result'), h('span', {}, '95% interval, 0 to 100%')), ...P.models.map(m => {
        const v = get(m);
        return h('div', {class: 'mrow'}, h('div', {}, h('b', {}, m.label), h('small', {}, m.product.replace(/ CLI.*/, ' CLI'))), h('div', {class: 'units', 'aria-hidden': 'true'}, times(v.of, i => h('i', {class: i < v.hits ? 'on' : ''}))),
          h('div', {class: 'frac'}, `${v.hits} of ${v.of}`), h('div', {class: 'ci', role: 'img', 'aria-label': `95% interval ${ci(v.interval)}`}, h('i', {style: at(v.interval[0]) + ';' + wide(v.interval[1] - v.interval[0])}), h('b', {style: at(v.hits / v.of)})));
      }));
      const M = METRIC[s.metric], vs = P.models.map(get), hits = vs.map(v => v.hits), share = vs.map(v => v.hits / v.of), lo = Math.min(...hits), hi = Math.max(...hits);
      const first = s.metric === 'req_precision' ? `Between ${pc(Math.min(...share))} and ${pc(Math.max(...share))} of the ${M[1]}.` : `${lo === hi ? lo : `${lo} to ${hi}`} of ${vs[0].of} ${M[1]}.`;
      say.textContent = `${first} ${M[2] === 'higher' ? 'More' : 'Fewer'} is better. ${reading ? 'Reading is scored as the model wrote it, so the evaluator version does not matter.' : WHY[s.conf]}` + (s.metric === 'verified_release' && s.conf === 'reader_and_judge' && s.when === 'before' ? ' Compare this with “Model alone”: the models themselves released 3 or 4 of 7.' : '');
    }
    $('pilot').append(h('div', {class: 'choose panel'}, metric, conf, when), rows, say, h('p', {class: 'source'}, 'With 7 or 8 cases behind a rate, one case moves it by 13 to 14 points. The intervals overlap almost completely, so this is no ranking of models. Three ran inside agent products and one through an API.'));
    draw();
  })();

  /* ── 8 agreement ── */
  (() => {
    const P = E.pilot, short = {claude: 'Claude', codex: 'Codex', antigravity: 'Hydrogen', flash: 'Flash'}, ids = P.models.map(m => m.id);
    const NOTE = E.pilot.notes;
    let when = 'before', sel = null;
    const scroll = h('div', {class: 'scroll', tabindex: 0, role: 'region', 'aria-label': 'Outcome of every development case'}), detail = live();
    const pick = choose('Evaluator', [['before', 'Frozen before the pilot'], ['after', 'After the corrections']], when, id => { when = id; pick.show(id); draw(); });
    function draw(focus) {
      const left = scroll.scrollLeft;
      scroll.replaceChildren(h('table', {class: 'grid'}, h('caption', {class: 'sr'}, 'Outcome of each case for each model. Wrong outcomes have a tinted background.'),
        h('thead', {}, h('tr', {}, h('th', {scope: 'col'}, 'Case'), P.cases.map(c => h('th', {scope: 'col', class: c.id === sel ? 'sel' : ''}, c.id)))),
        h('tbody', {}, h('tr', {class: 'truth'}, h('th', {scope: 'row'}, 'Should be'), P.cases.map(c => h('td', {class: c.id === sel ? 'sel' : ''}, mark(c.right), h('span', {class: 'sr'}, WORD[c.right])))),
          ids.map((m, r) => h('tr', {}, h('th', {scope: 'row'}, short[m]), P.cases.map(c => h('td', {class: (c[when][r] !== c.right ? 'cell-wrong ' : '') + (c.id === sel ? 'sel' : '')},
            h('button', {type: 'button', 'data-c': c.id + r, 'aria-label': `Case ${c.id}, ${short[m]}: ${WORD[c[when][r]]}, ${c[when][r] === c.right ? 'right' : 'wrong'}`, onclick: () => { sel = c.id; draw(c.id + r); }}, mark(c[when][r])))))))));
      scroll.scrollLeft = left;
      if (focus) scroll.querySelector(`[data-c="${focus}"]`).focus({preventScroll: true});
      const c = P.cases.find(c => c.id === sel);
      detail.replaceChildren(h('p', {class: c ? 'note' : 'small'}, c ? [h('b', {}, `Case ${c.id}, ${CLASS[c.truth].toLowerCase()}. `), NOTE[c.id] || 'Right in every run, before and after the corrections.'] : 'Tinted cells are wrong outcomes.'));
    }
    $('agree').append(h('div', {class: 'choose'}, pick), scroll, h('div', {class: 'legend'}, legend()), detail);
    draw();
  })();

  /* ── 10 criteria ── */
  (() => {
    const label = {'defective answers accepted': ['Defective answers accepted'], 'defective answers rejected': ['Defective answers rejected'], 'cases decided': ['Cases decided'], 'correct answers released': ['Correct answers released'], 'correct answers rejected, labelled reading': ['Correct answers rejected', 'labelled reading'],
      'defects rejected for the right reason, labelled reading': ['Defects rejected for the right reason', 'labelled reading'], 'defective answers accepted, labelled reading': ['Defective answers accepted', 'labelled reading'], 'requirements found': ['Requirements found'], 'requirements right among those named': ['Requirements right', 'among those named'], 'open wordings noticed': ['Open wordings noticed']};
    $('criteria').append(h('div', {class: 'crit hd', 'aria-hidden': 'true'}, h('span', {}, 'Criterion'), h('span', {}, '0 to 100%'), h('span', {class: 'res'}, 'Result'), h('span', {})), ...E.final.criteria.map(c => {
      const t = parseFloat(c.needed.match(/[\d.]+/)[0]) / 100, least = c.needed.startsWith('at least'), [a, b] = label[c.name];
      return h('div', {class: 'crit'}, h('div', {}, a, h('small', {}, (b ? b + ', ' : '') + c.needed)),
        h('div', {class: 'band', role: 'img', 'aria-label': `${c.hits} of ${c.of}, ${pc(c.hits / c.of)}, interval ${ci(c.interval)}, needed ${c.needed}`}, h('i', {class: 'ok', style: least ? `left:${100 * t}%;right:0` : `left:0;${wide(t)}`}), h('i', {class: 'iv', style: at(c.interval[0]) + ';' + wide(c.interval[1] - c.interval[0])}), h('i', {class: 'th', style: at(t)}), h('i', {class: 'dot', style: at(c.hits / c.of)})),
        h('div', {class: 'mono res'}, `${c.hits} of ${c.of}`, h('small', {}, ci(c.interval))), h('div', {class: 'tag ' + (c.met ? 'accept' : 'reject miss')}, c.met ? '✓ met' : '✕ missed'));
    }));
  })();

})();
