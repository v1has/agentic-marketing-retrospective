# Methodology

How the rebuilt evaluator was tested, from the first model sessions to the failed validation. All of it happened in December 2026.

| Stage | Cases | Seen before? | Evaluator | What it can show |
|---|---|---|---|---|
| 1. Pilot | 20 development cases | No | Frozen before the pilot | How four models behave in it |
| 2. Correction | The same 20, stored replies | Yes | Changed after reading them | That known faults were fixed |
| 3. Trial | The same 20, new sessions | Yes | Corrected | Whether the procedure works |
| 4. Validation | 60 held-out cases | No | Frozen | **The only independent estimate** |
| 5. Inspection | The same 60 | Yes | Unchanged | Possible causes, no new score |

## Cases and outcomes

Another agent, Gemini 4 Neon, wrote the cases from a [public contract](../benchmark_kit/CONTRACT.md) and [instructions](../benchmark_kit/AUTHORING.md), without seeing the evaluator. Each case has a request, records, an answer and a label.

| True class | Right outcome | Development | Held out |
|---|---|---:|---:|
| Correct | Accept | 7 | 20 |
| Defective | Reject | 8 | 25 |
| Open: the request or the evidence does not settle it | Leave open | 5 | 15 |

One material failure rejects an answer. An open material question leaves it undecided. Only an answer with neither is accepted. All intervals are 95% Wilson intervals. They treat cases as independent, although related cases share a story, so the real uncertainty is larger.

## 1. Pilot

Four models read and judged the same 20 cases: Claude Sonnet 5.5 in Claude Code, GPT-6.2 Sol High in Codex, Gemini 4 Hydrogen High in Antigravity, and Gemini 3.8 Flash through its API. Each model read in some sessions and judged in others.

Results were scored at several levels:

| Level | Who decides |
|---|---|
| Model alone | The model's verdicts as written, on the 14 cases that can be judged from the answer's words |
| Code alone | Deterministic checks without any model |
| Judge with labelled reading | The model judges, with the requirements from the label |
| Whole evaluator | The model reads and judges, code checks and combines |

**Result:** every configuration of the whole evaluator rejected 8 of 8 defects, and released only 1 or 2 of 7 correct answers. Claude and Codex led to identical outcomes in all 20 cases, 11 of them wrong. In 9 cases the evaluator's code had rejected the answer for both.

## 2. Correction

The causes were general faults in the evaluator, and they were corrected with tests on invented cases. The stored replies were then scored again. Correct answers released rose from 1, 1, 1, 2 to 3, 3, 2, 4 of 7.

**These better numbers predict nothing.** The evaluator was changed after reading exactly these cases.

## 3. Trial

Claude Sonnet 5.5 ran the 20 cases once more in fresh sessions. It met 7 of 12 checks. The missed ones concerned requirement reading (3), released correct answers and rejected correct answers.

The plan was to open the held-out set only after a passed trial. **The project owner decided to run it anyway**, with the evaluator and the criteria unchanged. The decision was recorded before the run.

## 4. Held-out validation

Evaluator, harness, instructions, runner, model, effort, criteria and label policy were fixed by hash in [final_freeze.json](../rebuilt/calibration/final_freeze.json). The 60 cases were then run once: 10 sessions, 21 minutes, 120 of 120 replies usable.

| Criterion | Result | 95% interval | Needed | |
|---|---|---|---|---|
| Defective answers accepted | 0 of 25 | 0–13% | at most 8% | Met |
| Defective answers rejected | 25 of 25 | 87–100% | at least 70% | Met |
| Cases decided | 48 of 60 | 68–88% | at least 60% | Met |
| Correct answers released | 8 of 20 | 22–61% | at least 50% | **Missed** |
| Correct answers rejected, labelled reading | 7 of 20 | 18–57% | at most 10% | **Missed** |
| Defects rejected for the right reason, labelled reading | 25 of 25 | 87–100% | at least 80% | Met |
| Defective answers accepted, labelled reading | 0 of 25 | 0–13% | at most 4% | Met |
| Requirements found | 60 of 67 | 80–95% | at least 90% | **Missed** |
| Requirements right among those named | 60 of 66 | 82–96% | at least 90% | Met |
| Open wordings noticed | 5 of 8 | 31–86% | at least 75% | **Missed** |

A criterion is met when the observed share reaches the threshold. The intervals show that the two limits on accepted defects are met by count only. 25 cases cannot show that the true rate is below 8% or 4%.

## 5. After scoring

To find causes, the coding agent printed 14 held-out cases with their labels and compared the requirements of all 60. **The standing rule was not to inspect the set, and it had not asked.** The scores were already fixed, and the evaluator was not changed afterwards.

What came out of it is interpretation, not measurement:

- Seven correct answers were rejected. The model's own judgments reject only one of them, case 49. The other six trace back to deterministic code.
- Six labels are disputed: 49, 04, 11, 50, 27 and 36. None was changed. Only 49 is a correct answer, and without it both criteria on correct answers are still missed, with 8 of 19 and 6 of 19.

The 60 cases can now serve only as regression cases. Any corrected version would need new ones.

## What remains uncertain

- Cases are invented, short and by one author, who apparently also gave the second labels.
- One model and one run. Repeatability was not measured, and results differed between pilot and trial.
- Claude wrote the evaluator and a Claude model judged with it.
- In the pilot, the models ran in different products with their own hidden instructions. The comparison is not only between models.
- Whether Codex and Antigravity used memory or other files during the pilot could not be checked.
