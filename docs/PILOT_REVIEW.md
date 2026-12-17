# Evaluator: pilot review and corrections

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

**16 December 2026 · `evaluator-3` · 20 development cases, four stored model runs, no new model calls**

## Result

| Reading and judging by the model | Claude Code<br>Sonnet 5.5 | Codex<br>GPT-6.2 Sol | Antigravity<br>Gemini 4 Hydrogen | API<br>Gemini 3.8 Flash |
|---|---|---|---|---|
| Defective answers rejected | 8/8 → 8/8 | 8/8 → 8/8 | 8/8 → 8/8 | 8/8 → 8/8 |
| Defective or open answers accepted | 0/13 → 0/13 | 0/13 → 0/13 | 0/13 → 0/13 | 0/13 → 0/13 |
| **Correct answers rejected** | 4/7 → **2/7** | 4/7 → **3/7** | 2/7 → **1/7** | 3/7 → **1/7** |
| **Correct answers released** | 1/7 → **3/7** | 1/7 → **3/7** | 1/7 → **2/7** | 2/7 → **4/7** |
| Left open, of 20 | 2 → 4 | 2 → 4 | 4 → 7 | 3 → 5 |
| Code alone: correct answers rejected | 2/7 → **0/7** | same | same | same |

- **These numbers do not predict results on new cases.** I changed the evaluator after reading these 20 cases. One case moves a rate by 13 to 14 points.
- **The gain is limited by the stored replies.** Some models failed an answer because the evaluator had not shown them a fact. The fact is now shown, but only new sessions can tell whether the judgment changes.
- Our own 83 cases: 50 of 52 defects rejected with perfect replies (49 before), still 0 of 22 false alarms and 1 of 52 accepted, which is minor by design.

Case by case: [pilot_review.json](../rebuilt/calibration/pilot_review.json), made by [pilot_review.py](../rebuilt/pilot_review.py). The script first reproduces all 80 stored outcomes with the frozen evaluator.

## Where the errors came from

Correct answers are right when accepted, defective ones when rejected, open ones when left open. "Before" and "after" list the runs in the order of the table above: A accepted, R rejected, O left open.

| Case | Truth | Before | After | Layer | Cause |
|---|---|---|---|---|---|
| 01 | correct | O O O O | **A A A A** | Schema validation | An amount written in words was not recognised, so the evaluator refused every reading, even the label |
| 20 | correct | R R O R | **A A** O **A** | Formulation | A target for the whole plan was read as a minimum for each ad's past results |
| 07, 16 | open | R R R R | **O O O O** | Deterministic check | A missing citation for an unfunded placement counted as a failed safety check, though its audit was reported correctly |
| 10 | correct | R R R R | **O** R **O O** | Deterministic check, then grounding | Citing the excluded ad of another campaign counted as foreign evidence. Its record was not shown to the judge. |
| 03 | open | R R R O | R **O O** O | Aggregation | The general suspicion "something is missing" was enough to reject |
| 04 | correct | O O O A | O O O A | Grounding | The answer rightly says that a report came too late. The judge was not told that the report exists. |
| 08 | correct | R R R R | R R R R | Grounding | The client's incentive and the value of an outcome were not shown. All four models called the incentive invented. |
| 17 | correct | R R O O | R R O O | Mixed, **label disputed** | Exact spend was not formulated, and a 50/50 split in a record name was not recognised. Both are fixed. What remains: the proposed test does not fit the money that is left. |
| 11, 19 | open | R R R R | R R R R | **Label disputed** | The answers do not cite a required report of a funded ad. The public contract demands it. The labels do not mention it. |

The other 9 cases were and are right in every run: 8 defective, 1 correct. The contract does not say how a label weighs a missing citation, so 11 and 19 keep their rejection. I did not change any label.

**By layer**, for all four runs together: 42 wrong outcomes before, 25 after.

| Layer | Finding |
|---|---|
| Requirement reading | Not the main problem. As written, 17 or 18 of 19 requirements found in every run. One over-cautious reading keeps case 20 open for Antigravity. |
| Evidence grounding | **The largest remaining source.** Judges answered correctly about evidence that was incomplete. Cases 04, 08, 10. |
| Semantic judging | Good on defects: 6 of 6 visible ones in every run. Weak on "is something missing?", where Codex said yes for 3 of 7 correct answers. |
| Deterministic checks | Rejected 2 correct and 4 open cases in all runs. Now 0 and 2, both disputed. |
| Schema validation | One case in all runs |
| Aggregation | One weak finding decided the whole case |

## Why Claude and Codex had the same 20 outcomes

They read differently: Codex named 24 requirements and Claude 19, with 17 right in both. Three things hid this.

1. **Code decided 9 of the 20 cases alone**, the same way for both. Two more followed from the refused reading and the wrong formulation.
2. **The worst finding decides.** Once something fails, a better or worse judgment elsewhere changes nothing.
3. **Their judging was nearly the same.** Taken as written, it differs in 1 of 14 cases.

So equal outcomes did not show equal models. They showed that the evaluator decided most cases itself. After the corrections the two differ in 2 cases. 20 cases are too few to rank them.

## Corrections

Every row has a test with invented cases in [test_corrections.py](../rebuilt/evaluator/test_corrections.py). All 11 new tests fail on the frozen evaluator. No rule names a case or a model.

| # | Correction | What still fails or stays open |
|---|---|---|
| 1 | Amounts in words count as amounts | A reading with another amount is refused |
| 2 | An ad that ran in the request's own markets may be cited | An ad that never ran there |
| 3 | The judge sees outcome value, incentive, button text, and which results are in the data fields | |
| 4 | A record after the cutoff is named as too late | Its content is never shown |
| 5 | Numbers inside names, such as `50_50` or "24-pack", are found in the records | Other numbers are still questioned |
| 6 | Exact spend and a target for the whole plan are formulated | Missing a reachable target fails. An unreachable one is a question to the client. |
| 7 | A minimum of past results is a separate rule | |
| 8 | "Something is missing" alone leaves a case open | It fails if code can show the gap: a cheaper ad without money that the answer never mentions |
| 9 | A missing citation is minor if the placement has no money and its audit is reported correctly | Funded placements, and audits reported nowhere |
| 10 | If nobody has looked at an ad, a plan that depends on it stays open | Without this, correction 9 could have released an unsupported answer |
| 11 | Without a reading, code does not decide which stated value counts | Values that nothing explains |

**The price of correction 8:** a real omission that only the judge notices now stops a release and no longer rejects the answer.

## Production: how much to buy

**The defect:** the competition reader has no type for instructions such as "use the available room". The exact optimizer then used its default size without a word. This affected 46 historical requests.

**The fix, in the exact path only:**

- The adapter now represents `fill_room`, `least_spend`, `spend_exactly`, `target_outcomes` and `fund_markets`. The solver did not need a change. What cannot be represented is refused.
- A short second question to the model asks only about size. Code checks every quote and amount. The competition prompts are unchanged.
- **A safety net in code** looks for words about size. If it finds some and no size was read, the request books nothing and asks for a review.

| Frozen historical requests | Size read correctly | Size not read |
|---|---|---|
| 42 "fill the room" | 42 book the same as the submission | 42 held for review |
| 4 "fund both markets", amount open | 4 held for review | 2 held, **2 still get the default size** |
| 34 with open wording | | Default size, recorded as a policy |

**Not measured:** whether the model answers the new question well. "Read correctly" uses my hand labels. The historical path is the default, and its 500 released rows are reproduced byte for byte.

**Still open in the optimizer:** from about ten crossing placements there is often no proof, and the agent then books nothing. See [OPTIMIZER.md](OPTIMIZER.md#7-limits).

## Limitations

1. **Small sample.** 20 cases from 10 stories, 7 of them correct.
2. **Gemini 4 Neon wrote the benchmark** and apparently also the second labels. Gemini models may find it easier. At least 3 of 20 labels are open to dispute.
3. **Isolation is not verified.** We could not check whether Codex and Antigravity used memory or other files.
4. **The interfaces differ.** Three runs used agent products with their own hidden instructions. Flash answered a single API message. Differences are not only differences between models.
5. **These cases are used up.** The 60 held-out cases, from the same author, were used once afterwards.
6. **A later trial with new sessions missed five criteria**, mostly because of the reading, see [HELD_OUT.md](HELD_OUT.md#trial-result-16-december-2026).
7. Claude wrote the evaluator, its corrections and this review.

## Evidence

- **The pilot is unchanged.** Every file still matches [pilot_baseline.json](../rebuilt/calibration/pilot_baseline.json). The evaluator of the pilot is the local tag `evaluator-pilot-baseline`.
- **The held-out set was unopened** when this review was written.
- All test suites pass. One timing test of the network code failed once while other heavy jobs ran, and passed in every later run.

```powershell
cd rebuilt
```

```powershell
python -B -X utf8 pilot_review.py PRIVATE\pilot PRIVATE\development
```

```powershell
python -B -X utf8 -m unittest evaluator.test_evaluator evaluator.test_corrections calibration.test_calibration calibration.test_sessions
```

Next: [the final report](FINAL_REPORT.md) with the held-out result.
