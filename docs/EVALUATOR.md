# Independent evaluator

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

**Phase 3 · 16 December 2026 · Accepted as an offline implementation with the limits below**

> This page describes the design and the Phase 3 results. The current version is `evaluator-3`. What the pilot with four models showed and changed is in [PILOT_REVIEW.md](PILOT_REVIEW.md).

The evaluator starts from the client's request and the raw records. It works out what was asked and what the evidence allows, and only then opens the agent's answer. The agent's trace is something to check and never counts as evidence.

**In short**

- No defect we planted ends in a PASS, and no clean row gets a deterministic FAIL.
- Code alone proves much less than that suggests. On wrong sentences in new words it caught 2 of 14 and left 12 open.
- Without a model, every real case stays UNKNOWN and cannot be released as verified.
- How well a real model reads or judges is **not measured**.

## 1. Why a new evaluator

Twelve kinds of defects were planted in the released rows, one at a time. The historical evaluator noticed none of them. It checks that free text exists, but never compares its meaning with the booking. It also takes the requirements from the agent's trace, so a rule the agent missed is missing on both sides.

## 2. How a case is evaluated

```text
request, notes, raw records
      |
 1. a second reader lists the requirements, with quotations      it sees no answer, rules or trace
 2. code checks the reading and solves it
      |
 3. the answer is opened
 4. code checks contract, money, citations, metrics, audits, named statements, tests
 5. the production reading is compared with ours                 the only use of the trace
 6. a judge reads every sentence, and code checks each judgment
      |
 findings -> case verdict -> publication decision
```

| Module in `rebuilt/evaluator/` | Content |
|---|---|
| `schema.py` | Requirement types, readings, findings, verdicts |
| `records.py` | Evidence from the raw tables: cutoff, governing reports, audits |
| `reading.py` | Task for the second reader, and the checks on its reply |
| `formulate.py`, `compare.py` | From a reading to an optimization problem, and two readings side by side |
| `claims.py`, `checks.py`, `requirements.py` | Deterministic checks and findings about the reading |
| `semantic.py`, `judge.py` | Judgments, their checks, and the model interface |
| `evaluate.py`, `publish.py`, `__main__.py` | One case from start to end, publication policy, command line |

```python
evaluate(request, row, store, reader=..., judge=..., trace=None, observations=())
```

The package imports only the Phase 2 model, solver and verifier, and the historical contract parser. A test checks that nothing from `agent/` is loaded.

## 3. Requirements

Each requirement has a type, fields, exact quotations, a kind and, if the words are open, the other readings.

| Kind | Meaning |
|---|---|
| `hard_constraint` | Must hold |
| `preference` | Wished for, not required |
| `objective` | What to optimize |
| `sizing` | How much to buy, or which places to fill |
| `evidence` | A check the client wants done |
| `question` | Something the client wants to know |
| `context` | No demand |

**A reading must account for every sentence.** It is refused if a sentence is skipped, a quotation does not exist, or a number, ad or market is not in the request. A refused reading settles nothing.

**Instructions without a type are kept.** The type `other` holds the quotation and leaves the case UNKNOWN. It is never forced into another type.

### Where a defect arose

| Stage | Meaning | Example among the fixtures |
|---|---|---|
| `requirement_extraction` | The reader could have recorded it and did not, or recorded it wrongly | A $50 cap read as $80 |
| `requirement_representation` | The production vocabulary has no type for it | "Use whatever room East and West still have." |
| `formulation` | Read correctly, then not enforced | The cap is in the rules, and the plan breaks it |
| `optimization` | Legal, but a better plan exists for the same reading | $50 on one ad although two ads fill both markets |
| `explanation` | The plan is right, and the text or the published row says something else | The text funds the other ad |

A representation gap is reported even when both readers noticed the sentence, and even when the booking happens to follow it.

### Comparison of the two readings

Both readings are solved. The comparison lists differences in eligibility, hard constraints, feasibility, objective, sizing, allocations, projected outcomes and safety.

| Result | Finding |
|---|---|
| Same requirements | PASS, described as agreement and not as proof |
| Different words, same plan | PARTIAL, minor |
| Different plans | FAIL if production left the requirement out and the booking does not follow it |
| Only production has the requirement | UNKNOWN, because one reading is wrong and code cannot say which |
| Ambiguous, or not solvable | UNKNOWN, for a person |

The same optimizer solves both, so this is not an independent check of the optimizer. That comes from the separate verifier, and from tests that enumerate every plan of 60 small cases.

## 4. Findings and adjudication

A finding has an ID, category, severity, verdict, basis, claim with location, evidence for and against, explanation, correction, stage and method.

| Verdict | Meaning |
|---|---|
| PASS | Evidence was found and supports the claim |
| FAIL | Evidence contradicts it, or a required answer is missing |
| PARTIAL | One part holds and another goes too far |
| UNKNOWN | Not decidable: no evidence, two readings, or nobody judged |

**Case verdict:** a critical or major FAIL makes the case FAIL. Otherwise any critical or major UNKNOWN makes it UNKNOWN. Then PARTIAL, then PASS. There is no score.

### What was verified, and how

Every judged finding shows six separate results:

| Dimension | Who decides |
|---|---|
| Quotation exists | Code |
| Evidence belongs to the ad in question | Code |
| Figures are in the records, or follow from them by shown arithmetic | Code |
| Evidence dates from before the cutoff | Code |
| Contradiction | Code if it can be computed, otherwise `judged` |
| Interpretation | Always `judged`. The schema refuses `verified`. |

### When a judgment counts

1. Its quotation, evidence, dates and figures pass the code checks. Otherwise it is set aside and the claim is UNKNOWN.
2. A FAIL needs named evidence. If the judge names another sensible reading, the result is UNKNOWN.
3. A PASS is refused for a sentence that code has shown to be wrong. It is also refused if the sentence holds a figure nobody explained.
4. Two judgments that disagree, a missing one or an unreadable reply give UNKNOWN.

**Results that rest on the second reading count as judged.** "This is not the best plan" may be exact arithmetic, but it answers the wrong question if the reading is wrong. Such findings name the reader and are never called deterministic.

## 5. Publication

| Mode | Behaviour |
|---|---|
| Draft | Always saves. The file says DRAFT and lists every open or failed check. |
| Verified | Writes only if every critical and major finding is a PASS and every check ran. Otherwise nothing is written, an earlier file stays as it is, and the command ends with code 2. |

- **Scripted replies never support a real release.** They can give `verified_demonstration`, for invented cases only.
- **A person can settle an open or judged finding** with a name, a reason and sources. The decision is bound to that finding and that exact answer. Results that code decided alone cannot be changed.
- **There is no override switch.**

Without a model the demonstration still works: invented cases with stored replies, which are marked as scripted.

## 6. The 80 changed bookings: corrected attribution

Phase 2 first described all 80 cases as an effect of the sizing policy. **46 of them miss a client instruction.** Only the other 34 can be a difference of policy, and their wording is open.

| What the request says | Cases | Reading | Less spent | Fewer projected outcomes |
|---|---:|---|---:|---:|
| Use all the room in the approved markets | 28 | Clear | $2,006 with the next row | 283.3 with the next row |
| Fund the approved placements up to their caps | 14 | Clear | | |
| Fund both named markets | 4 | Markets clear, amount open | $290 | 47.2 |
| How to split a stated amount | 16 | Open | $1,162 | 171.1 |
| How much money can be spent | 18 | Open | $877 | 143.4 |
| **Total** | **80** | | **$4,335** | **645.0** |

**All 46 are confirmed from the raw records.** In each, the exact plan leaves a named or approved market without money although it could legally take some. The competition submission left no usable room in any of the 80, so it is not affected.

**Cause:** a representation gap. The production reader has no type for these instructions. The solver was right for the problem it got.

### Why 43, 45 and 46 were all reported

| Count | What it was |
|---:|---|
| 43 | The first set of word patterns. It missed three "fund both markets" requests: cases 88, 138 and 426. |
| **46** | The patterns with that wording added. This is the confirmed number. |
| 45 | How many of the 46 the limit-word cue of another probe would flag. Case 88 has no such word. |
| 45 | Unrelated: plans built on a missed rule in the old evaluator's test |

The 46 and the 34 are frozen locally, in separate files, with request, rules, solver input, decisions and evidence. They come from about six wordings, so they are **regression cases and not a benchmark**.

Six requests with other objectives also state a size. Their bookings did not change.

## 7. Results

### Code only, no reader and no judge

| Released rows | Rows | FAIL by code | PASS |
|---|---:|---:|---:|
| As released | 500 | 0 | 0 |
| Text contradicts the booking | 500 | 481 | 0 |
| Each ad gets the other one's results in the text | 405 | 317 | 0 |
| Another booked amount in the text | 416 | 231 | 0 |
| Arms of a test swapped | 57 | 55 | 0 |
| Metrics of two placements swapped | 426 | 410 | 0 |
| Open audit called safe | 12 | 11 | 0 |
| Dashboard export cited as settled | 2 | 2 | 0 |
| Proven cause, proven optimality, guarantee, unrelated test | 1,207 | 0 | 0 |
| Required second audit not cited | 1 | 0 | 0 |

All other rows are UNKNOWN, and a verified release is blocked for every row. In the 19 contradiction rows without a FAIL, the booking funds every placement. "Fund every placement" is not provably false there.

**These rates are optimistic.** One planted sentence is repeated across many rows, and the text rules were adjusted on the released rows until they raised no false alarm.

### New words, written after the evaluator was frozen

| Check, one run | Result |
|---|---:|
| Mechanisms with a scripted reading, as expected | 16 of 16 |
| Correct sentences called wrong by code | 0 of 14 |
| **Wrong sentences shown wrong by code** | **2 of 14** |
| Wrong sentences passed | 0 of 14 |

This is the more honest picture of the text rules: cautious, and blind to most wording. The text rules were not changed after this run. The same author wrote both sides, so it is not an independent benchmark.

One of the 16 is a known miss, and its expected result is a wrong PASS. If both readers overlook the same instruction, nothing notices.

### Scripted replies

These results show that the mechanism works. They say nothing about a model.

| Check | Result |
|---|---|
| Released plans, with a reading that includes the size instruction | No objective FAIL. 460 PASS, 40 UNKNOWN (34 open wordings, 4 with an open amount, 2 quoted packages). |
| **Released plans, with a reading that misses it** | **80 correct plans fail.** A wrong second reading causes false alarms. |
| Plans built on a missed rule | 44 of 45 FAIL, 1 UNKNOWN (case 442, a quoted package) |
| The 46 exact plans | 46 FAIL, as a representation gap |
| The 46 submitted bookings | 0 FAIL |
| The 34 open cases, both bookings | All UNKNOWN |
| Required second audit not cited | FAIL |
| Proven optimality, guarantee, proven cause | Every planted row FAIL when the judge says so |

The second readings here are the production readings plus hand labels. They are not independent.

**One released row fails:** case 429 asks for two safety checks and the answer does not cite the second. The first audit had already found this. Nothing is funded in that case.

### Tests

- 54 tests on 57 invented cases. 15 of these are correct answers that must get no complaint. Each verdict is checked with scripted replies and offline.
- All 18 proposed acceptance fixtures are included.
- 23 rules of the evaluator were weakened one at a time, and the tests noticed each. Two were missed at first, so tests were added.
- Stored replies, record order, hash seeds and fresh processes do not change the result.

## 8. Proposed schema extensions

**Update:** `fill_room`, `least_spend`, `spend_exactly` and a target for the whole plan are now formulated, here and in the exact path of the agent. The competition reader is unchanged. The table shows the proposal as it was.

| Proposed type | For | Solver |
|---|---|---|
| `fill_room`, with optional markets | "Use the available room" | Ready: most outcomes under the same limits |
| `fund_markets` | "Fund both markets" | Needs a minimum per market, and a rule for the amount |
| `spend_exactly` | "The whole $120 has to go out" | Needs an equality on spend |
| `least_spend` | "With as little money as possible" | Ready: existing policy |
| `objective` | A goal in words that differs from the field | Ready |
| `test_deadline`, `answer` | Test timing, direct questions | Not needed |
| `other` | Everything else | None. Must stop a verified plan. |

Recommended first step: `fill_room` and `other`. The first covers 42 of the 46 cases. The second makes the remaining gaps visible instead of silent.

## 9. Known limits

Phase 4 found further gaps and closed seven of them, see [CALIBRATION.md](CALIBRATION.md#7-evaluator-changes). The results in section 7 are those of the baseline, tag `evaluator-phase3-baseline`. The historical comparison gives the same results with the corrected version.

1. **No model has been tested.** Reading and judging quality are unknown.
2. **Offline, every real case is UNKNOWN.**
3. **A shared blind spot passes.** Another model family reduces this and cannot rule it out.
4. **A wrong second reading causes false alarms**, as the 80 cases show.
5. **Code proves little about free text.** It needs a named ad and a plain statement.
6. **Quoted packages are not formulated.** Cases 293 and 442 stay UNKNOWN.
7. **Creative observations are taken as given.** Whether an image meets a condition needs a person or a separate check.
8. **Verifier and solver are shared with production.** A fault in both would be missed outside the small enumerated cases.
9. **The same author wrote the checks and the cases.**

## 10. Decisions

| # | Decision | Status |
|---|---|---|
| 1 | Second reader from another model family | Approved. Interface ready, no live adapter. |
| 2 | Judged findings may fail a case | Approved with conditions, see section 4 |
| 3 | UNKNOWN blocks a verified release | Approved, see section 5 |
| 4 | Evaluator first, production reader later | Approved. The reader is unchanged. |
| 5 | New package, historical evaluator frozen | Done. It changes nothing else. |
| 6 | Should the agent also output typed claims? | **Decided:** later, next to the text and never instead of it. Not in production yet. See below. |

### Future: text and typed claims

Decided by the user on 16 December 2026. The earlier recommendation was to leave typed claims out.

1. The production architecture will have two forms of each answer: natural language and structured assertions.
2. **The evaluator always inspects the text on its own**, whether or not claims exist.
3. **Claims are untrusted assertions** of the party under review. They never count as evidence.
4. Both forms are verified separately. The evaluator then reports contradictions and omissions between them.
5. The production agent does not write claims yet. First experiments are in [CALIBRATION.md](CALIBRATION.md#4-typed-claims).

### Model tests

The paid test is cancelled. Models are evaluated in sessions that the user starts by hand, with files for items and replies. See SESSIONS.md.

## 11. Reproduce

From `rebuilt/`. Nothing here uses a network or a key.

```powershell
python -B -X utf8 -m unittest evaluator.test_evaluator
```
```powershell
python -B -X utf8 -m evaluator demo
```
```powershell
python -B -X utf8 -m evaluator.unseen
```

These need the private release files:

```powershell
$env:OPENROUTER_API_KEY = 'unused'; python -B -X utf8 -m experiment.freeze_instructions
```
```powershell
python -B -X utf8 -m experiment.evaluator_new
```
```powershell
python -B -X utf8 -m experiment.evaluator_baseline
```

To check one case of your own, see `python -m evaluator check --help`.
