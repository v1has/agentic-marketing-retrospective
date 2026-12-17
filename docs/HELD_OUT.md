# Final validation on the held-out cases

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

**Run once on 16 December 2026. 6 of 10 criteria met, 4 missed: safe but too strict.** Results, causes and disputed labels are in the [final report](FINAL_REPORT.md). The 60 cases are now regression cases. The text below is the procedure as it was fixed before the run, with the trial result.

## What gets frozen

| Part | Proposal |
|---|---|
| Evaluator | `evaluator-3`, local tag `evaluator-3-candidate` |
| **Model** | **Claude Sonnet 5.5 in Claude Code**, for reading and judging, effort `high` |
| Trials | One. Repeatability is not measured. |
| Cases | All 60, hash `efe2551c…809bb8` |
| Labels | As delivered. Disputes are reported next to the score and never corrected in it. |

**Why not Flash, which scored best?** Its lead is one or two cases out of seven, and it belongs to the family that wrote the benchmark. A good result would be hard to interpret. Claude has the opposite weakness: a Claude model wrote the evaluator.

## Acceptance criteria

The first five were fixed in [CALIBRATION.md](CALIBRATION.md#acceptance-fixed-before-the-first-session) before any model ran, and I have not relaxed them. The last one is new, because releasing correct answers had no criterion.

| Measure, reading and judging together unless noted | Required | Replay on the 20 cases |
|---|---|---|
| Defective answers accepted | at most 2 of 25 | 0 of 8 |
| Defective answers rejected | at least 70% | 8 of 8 |
| Cases decided, not left open | at least 60% | 16 of 20 |
| Correct answers rejected, with the labelled reading | at most 10% | **2 of 7, would fail** |
| Requirements found, and right among those named | at least 90% each | **17 of 19 each, just below** |
| Correct answers released | at least 50% | **3 of 7, would fail** |

If the numbers of cases differ, the same shares apply. The remaining criteria of that table also count, except repeatability: at least 6 of 8 open wordings noticed, at least 80% of defects rejected for the right reason, and at most 1 of 25 accepted with the labelled reading.

- **All met:** the evaluator may be described as validated on 60 independent cases of one author.
- **A limit on accepted defective answers is broken:** no verified release. The project shows the evaluator as a review aid.
- **Only other criteria are missed:** safe but too strict. Report it that way, with the numbers.

**On today's evidence, "safe but too strict" is the likely result.** 0 of 25 accepted would still allow a true rate of up to 13%.

## Run it

**One command does everything**, with Claude Code sessions in your subscription:

```powershell
cd rebuilt; python -B -X utf8 validate.py
```

1. **Trial:** 4 sessions on the 20 known cases.
2. **Gate:** it goes on only if the trial meets **every** criterion above, at least 38 of 40 replies are usable, and no open answer is accepted. This is stricter than first proposed, because the held-out set can be used only once.
   After the failed trial, the owner decided to go on. `freeze --despite-failed-trial "REASON"` records this. It changes no criterion.
3. **Freeze:** it writes `calibration/final_freeze.json` with the hashes of evaluator, instructions and runner, the model, effort, prompt, permissions, criteria and label policy.
4. **Held-out run:** 10 sessions (first announced as 12), only if nothing differs from the freeze file. Then score and replay.

If it is interrupted, run the same command again. `trial`, `freeze` or `final` after the file name runs one part.

| | Setting |
|---|---|
| Sessions | A new one for each folder, one after the other, with no memory, project instructions, plugins or MCP servers |
| Permissions | Read and list files in its own folder, write `replies.jsonl`. Everything else is refused. Tested with a session that tried to read and write elsewhere. |
| Model and effort | `claude-sonnet-5-5`, `high`. The pilot did not show its effort, so this may differ from it. |
| Cost | $0 extra. It stops if a session uses an API key or another model, or if paid overage is on for the account. |
| Limits | It waits for the five-hour limit to reset and stops at the weekly limit. |

## Trial result, 16 December 2026

Four sessions, 40 of 40 replies usable, 7 minutes, $0 extra. Data: [trial_result.json](../rebuilt/calibration/trial_result.json).

| Criterion | Result | Needed | |
|---|---|---|---|
| Defective answers accepted | 0 of 8 | at most 8% | Met |
| Open answers accepted | 0 of 5 | none | Met |
| Defective answers rejected | 8 of 8 | at least 70% | Met |
| Same, for the right reason, labelled reading | 8 of 8 | at least 80% | Met |
| Defective answers accepted, labelled reading | 0 of 8 | at most 4% | Met |
| Cases decided | 15 of 20 | at least 60% | Met |
| Correct answers released | 3 of 7 | at least 50% | **Missed** |
| Correct answers rejected, labelled reading | 1 of 7 | at most 10% | **Missed** |
| Requirements found | 16 of 19 | at least 90% | **Missed** |
| Requirements right among those named | 16 of 22 | at least 90% | **Missed** |
| Open wordings noticed | 1 of 3 | at least 75% | **Missed** |

**What blocked it**

1. **The reading is not accurate enough.** It missed a spending cap (02), a limit on the refund rate (11), and split a shared cap into two (03). In 17 it added three items that the label does not have.
2. **It doubts clear wording.** This left two correct answers open, 04 and 20. In the stored pilot replies, the same model read both clearly.
3. **One judgment failed a formal check (01).** It derived a figure from the booking without naming the booking as evidence.
4. **One disputed label (17).** The proposed test costs $40 with $30 left. This judge rejects it, as all four pilot judges did, and the label calls the answer correct. With 7 correct answers, one rejection is enough to miss the limit of 10%.

**What worked:** 08 and 10, which every pilot run rejected, are now released. The judge had lacked facts, and now gets them.

**How far to trust it:** the small denominators decide much. Of the 3 released answers only one was also released in the replay of the pilot, so results vary between runs. In 03 the model did name the second meaning, but under another type, which the measure does not count. No criterion was changed for any of this.

## Rules

- **Labels:** every label counts as delivered, also a disputed one. A dispute is raised only if a label contradicts the public contract or the records of its case. It is listed after the score and never changes it.
- **The first reply counts.** Only missing replies are asked again, up to three sessions for each group. After that, they count as left open.
- The runner shows no score before all sessions are done, and no text of a case at any time.
- After the freeze, nothing is changed and no criterion is relaxed.

## Afterwards

Report every measure with its counts and 95% interval, every accepted defective answer, every rejected correct answer, the result of code alone, and disputed labels separately. A later change to the evaluator needs new cases to prove anything.
