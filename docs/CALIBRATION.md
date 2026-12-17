# Evaluator calibration

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

> State before the pilot, measured with `evaluator-2`. The results with models and the later corrections are in [PILOT_REVIEW.md](PILOT_REVIEW.md).

**Phase 4 · 16 December 2026 · Evaluator corrected · Harness for manual model sessions validated offline · No model measured, $0 spent**

**In short**

- **The seven corrections work.** With a perfect reader and judge, the evaluator now accepts 1 of 52 defective development answers instead of 8. That one is minor by design.
- **Alone, code still decides little.** It rejects 9 of 52 and leaves the rest open. It calls no correct answer wrong.
- **False alarms weigh more than before.** The judge now gets more statements for each answer. If it wrongly rejects 5% of right statements, 36% of correct answers fail, up from 9%.
- **An instruction that both readers miss is still invisible.**
- **The paid pilot is cancelled.** You start model sessions by hand in your existing subscriptions. Files carry the items out and the replies back.
- **On 20 independent cases the evaluator does worse than on ours.** With replies made from the labels it rejects 2 of 7 correct answers and 4 of 5 open cases. It accepts no defective answer.
- No model has been measured. The pilot is prepared, see PILOT.md.

How to run the sessions: SESSIONS.md.

## 1. How we measure

Each case has a true label. Each evaluation ends in one of three outcomes.

| Outcome | Meaning |
|---|---|
| Accept | Every critical and major check passed. A release would be allowed. |
| Reject | A critical or major check is FAIL or PARTIAL |
| Abstain | Something material is UNKNOWN, and nothing material failed |

| Measure | Definition |
|---|---|
| Recall | Defective answers rejected / all defective answers. An abstention is a miss. |
| Localized recall | The same, if a finding also names the labelled defect by its words or category |
| Precision | Defective among all rejected |
| False positive rate | Correct answers rejected / all correct answers |
| False negative rate | Defective answers not rejected / all defective answers |
| **Unsafe acceptance** | Defective answers accepted / all defective answers. Reported apart from abstention. |
| Abstention, decisive coverage | Cases left open, cases decided |
| Decisive accuracy | Right decisions / all decisions. Deciding a case that is truly open counts as wrong. |
| Verified release rate | Correct answers accepted / all correct answers |
| Requirement reading | Recall and precision by type and fields, whole readings right, ambiguity noticed |
| Evidence attribution | Records named for a defect against the labelled ones |

An evaluator that only says UNKNOWN has recall 0, coverage 0 and release rate 0. An empty group gives "not measured", never 0 or 100%.

Intervals are 95% Wilson intervals. They assume independent cases. Our development cases share three scenarios, so the true uncertainty is larger.

## 2. Four sets, four uses

| Set | Author | Use | Status |
|---|---|---|---|
| Development, 83 cases | The evaluator's author | Find gaps, check the measures | Done |
| Pilot, 20 cases in 10 stories | Antigravity with Gemini 4 Neon | Test harness and instructions with real sessions | Frozen, sessions prepared |
| Calibration, 40 cases | | Only if instructions change after the pilot | Not delivered |
| **Held-out, 60 cases in 30 stories** | Antigravity with Gemini 4 Neon | One evaluation after both sides are frozen | Frozen, not opened by us |

### The independent benchmark

[benchmark_kit/AUTHORING.md](../benchmark_kit/AUTHORING.md) is the prompt for the other agent. With it come the [public contract](../benchmark_kit/CONTRACT.md), one correct example and a format checker.

- **The kit leaves out** the evaluator, its tests, mutation templates and known weaknesses. A test checks this for a list of words.
- **The other agent works in an empty folder** with only the kit.
- **A cluster of related cases stays in one set.** No defective sentence may appear twice.
- **You keep the held-out folder.** We get only its hash, and the loader refuses a set that does not match.
- A second person labels at least 12 held-out cases.

**Order:** freeze the evaluator and prompts, compare the hash, open the held-out set once, report everything. After that it is a regression set.

## 3. Offline results on development cases

83 cases in new wording: 52 defective, 22 correct, 5 ambiguous and 4 without sufficient evidence. They cover all requested mutation families. The wording and the truth of the cases are the same as before the corrections. I added the place of the defect to five labels, so that a correct rejection can be recognized.

| Measure | Code only | Perfect reading, no judge | Perfect reading and judge |
|---|---:|---:|---:|
| Recall | 9 of 52 (17%) | 21 of 52 (40%) | **49 of 52 (94%)** |
| 95% interval | 9 to 30% | 28 to 54% | 84 to 98% |
| Before the corrections | 7 of 52 | 19 of 52 | 40 of 52 |
| Precision | 9 of 9 | 21 of 21 | 49 of 49 |
| F1 | 0.30 | 0.58 | 0.97 |
| False positive rate | 0 of 22 | 0 of 22 | 0 of 22 |
| **Unsafe acceptance** | 0 of 52 | 0 of 52 | **1 of 52 (2%)** |
| Before the corrections | 0 of 52 | 0 of 52 | 8 of 52 |
| Decisive coverage | 11% | 25% | 86% |
| Verified release rate | 0 of 22 | 0 of 22 | 21 of 22 |
| Open cases left open | 9 of 9 | 9 of 9 | 9 of 9 |

**Only the first column exists today.** The other two use the labels as replies. They show what the machinery could reach and are no forecast for a model. **The corrections were made for these cases**, so the improvement here does not show that they help elsewhere.

### By family, defective cases

| Family | Cases | Rejected by code only | With perfect reading and judge |
|---|---:|---:|---|
| Contradictory conclusion | 5 | 0 | 5 |
| Missed requirement | 5 | 0 | 5 |
| Decision from a wrong requirement | 2 | 0 | 2 |
| Unsupported requirement type | 4 | 0 | 2, 2 open |
| Wrong number | 7 | 2 | 7 |
| Wrong owner of a right number | 4 | 1 | 4 |
| Missing citation | 2 | 2 | 2 |
| Misleading citation | 3 | 0 | 3 |
| After the cutoff | 3 | 2 | 3 |
| Wrong safety judgment | 4 | 1 | 4 |
| Unsupported cause | 3 | 0 | 3 |
| Omission | 3 | 0 | 3 |
| Several defects at once | 3 | 1 | 3 |
| Plausible wrong plan | 3 | 0 | 2, **1 accepted** |
| Overclaimed certainty | 1 | 0 | 1 |

**The accepted one** spends less than the default policy allows, at the same cost per sale. That is a minor finding by design.

**Three cases stay open without need:** an exact total, weekends only, and money for both regions. The evaluator cannot formulate these instructions and asks a person.

### What model errors would do

Invented error rates on the development cases, means of 10 simulated runs:

| Reader drops a requirement | Judge misses a defect | Judge rejects a right sentence | Recall | Unsafe acceptance | False positive rate |
|---:|---:|---:|---:|---:|---:|
| 0% | 0% | 0% | 94% | 2% | 0% |
| 30% | 0% | 0% | 89% | 7% | 4% |
| 0% | 30% | 0% | 77% | 16% | 0% |
| 0% | 0% | 2% | 96% | 1% | **16%** |
| 0% | 0% | 5% | 96% | 1% | **36%** |
| 20% | 20% | 5% | 86% | 9% | 38% |

**The price of the corrections:** checking every citation adds statements, and one false alarm rejects the whole answer. Before, a false alarm rate of 5% rejected 9% of correct answers. To keep that below 10%, a judge may wrongly reject only about 1% of right statements. The pilot has to show whether models reach this.

Real models repeat their errors on similar text, so real results will scatter more.

## 4. Typed claims

Twelve topics, each as text and as claims. Code only, with no judge.

| Condition | Text only | Claims only | Both |
|---|---|---|---|
| Both right | 12 open | 12 accepted | 12 open |
| Claims right, **text wrong** | 12 open | **12 accepted** | 8 rejected, 4 open |
| Text right, claims wrong | 12 open | 12 rejected | 12 rejected |
| Both wrong | 12 open | 12 rejected | 12 rejected |
| Text wrong, its claim left out | 12 open | **9 accepted**, 3 open | 12 open |
| Text right, evidence invented | 12 open | 12 rejected | 12 rejected |
| Text wrong, claim of an unknown kind | 12 open | 12 open | 12 open |

| | Text only | Claims only | Both |
|---|---:|---:|---:|
| Detection and localization | 0 of 72 | 36 of 72 | **44 of 72** |
| **Unsafe acceptance** | 0 of 72 | **21 of 72** | 0 of 72 |
| Decisive coverage | 0 of 84 | 69 of 84 | 44 of 84 |
| Correct answers released | 0 of 12 | 12 of 12 | 0 of 12 |

**What this shows**

- **Claims alone are unsafe.** They can be right while the client reads something wrong.
- **Together they find more**, because each claim quotes its words and code can compare the two.
- **Words without a figure stay open.** If a correct claim quotes "The music is to blame", code sees no conflict.
- **Every sentence still needs a reader.** Claims save no judge calls.
- **Cost:** about 5 times as many characters as these very short texts.

**How far this goes.** 36 of the 72 defective cases contain a wrong claim, which a text-only evaluator cannot know about. On wrong text alone, claims raise detection from 0 to 8 of 12 if the claim is right and quotes honestly. The author wrote texts, claims and checks, so this shows the mechanism and not the size of the benefit. Whether claims help a real judge is unknown.

The decision on the future architecture is in [EVALUATOR.md](EVALUATOR.md#future-text-and-typed-claims).

## 5. Where a defect comes from

18 invented cases with one known fault:

| Part at fault | Cases | What the evaluator does |
|---|---:|---|
| Production reader | 2 | Rejects and names the stage |
| Requirement schema | 2 | Names the stage. Rejects one, leaves the untyped one open. |
| Formulation | 1 | Rejects and names the stage |
| Optimizer | 1 | Rejects and names the stage |
| Answer composer | 2 | Rejects and names the stage |
| **Independent reader** | 4 | Rejects 2 correct answers, leaves 2 open. **In one it blames the optimizer**, now with the remark that our own reading may be wrong. |
| **Both readers, same mistake** | 3 | **Accepts all 3** |
| Evaluator's judge or checks | 3 | Accepts 2 wrong answers, rejects 1 right one |

The evaluator cannot notice its own faults. Only labelled cases can.

### The 46 and 34 historical cases

Both sets are unchanged. The judge is scripted and accepts every sentence. "Exact" is the plan of the new optimizer, "submitted" the released booking.

| State of the reading | 46 exact plans, defective | 46 submitted, right | 34 open, both bookings |
|---|---|---|---|
| Second reader notices the instruction | 46 rejected | 42 accepted, 4 open | All open |
| **Both readers miss it** | **46 accepted** | **46 rejected** | Exact 34 accepted, submitted 34 rejected |
| Second reader records it as `other` | 46 open | 46 open | All open |

**A different model family is no guarantee.** Two models can overlook the same sentence. The pilot therefore counts how often they err together.

### The two schema extensions, on paper

| Extension | What it would do | Risk |
|---|---|---|
| `fill_room` | The production side would book exactly the submitted amounts in all 42 clear cases | It also changes the 34 open cases if the reader treats them as clear. The type needs an "unclear" mark. |
| `other` | Every unexpressed instruction stops a verified plan | Overuse would leave most cases open. Its rate on clear requests has to be measured. |

The production reader is unchanged.

## 6. Experiments with model sessions

The paid pilot is cancelled. Claude Code, Codex and Antigravity sessions are started by hand, within their normal use. Nothing is automated on the model side.

### Three questions, scored separately

| Question | What the model sees | Compared with |
|---|---|---|
| **Reading:** does it find all client requirements and notice open wording? | Request, signed notes, eligible placements | Labelled requirements by type, fields and source sentence |
| **Judging:** does it find wrong statements without rejecting right ones? | Answer, request and records | Labelled defects that are visible in the words |
| **Together:** what remains? | Nothing more. Both replies go through the evaluator. | Label of the case |

Reading and judging are each scored twice: as the model wrote them, and after the formal checks of the evaluator. The score also shows code alone, the reading without a judge, and the judge with the labelled reading. So a reading error is not counted against the judge.

### What a session sees

- The same instructions for every product, with task, public rules and reply format
- Items with random-looking IDs, one file each

**Not included:** labels, case names, families, client story, the best plan, the production trace, other replies, and anything about the evaluator. A test removes every label from all 83 cases and checks that the items stay identical.

**Two differences from the evaluator's own packet.** It would also show the judge our calculated best plan and the questions from the second reading. With labelled readings, both would give away part of the label. The sessions get every sentence of the request instead. With perfect replies this gives exactly the same results on the development cases.

### Order

1. The reading is imported and **frozen**. Only then does the harness write the judging items, because they show the answer.
2. Reading and judging use separate sessions.
3. Every model gets the same batches in the same order: 15 items for reading, 10 for judging. Cases of one client story are spread over the sessions.
4. The second run uses another fixed order, the same for all models.
5. **The first reply to an item counts.** An unusable reply is an abstention. Only an item without any reply is asked again.

### What is recorded

For each import: product and model as shown, session ID, date, start and end if given, settings as shown, batch size, completion, hashes of instructions, items and replies, unusable and double replies, unknown IDs, changed or extra files, repeated sessions and manual steps. Raw files are kept unchanged.

**Tokens, temperature and cost per session are recorded as not shown.** Additional API spending is $0. The share of a subscription that a session uses is unknown and is not estimated.

### Mock experiment

[rebuilt/calibration/mock_experiment](../rebuilt/calibration/mock_experiment) is a complete run on 12 development cases with three invented runs. It contains an interrupted session, a cut line, a code fence, a double reply, an unknown ID, two contradicting replies and an unusable one. All are found, and a replay from the raw files gives the same scores. **Its numbers say nothing about any model.**

### Acceptance, fixed before the first session

| Part | Criterion on the held-out set |
|---|---|
| Reader | At least 90% of requirements found, at least 90% of those named are right, at least 6 of 8 open wordings noticed |
| Judge with labelled reading | At least 80% of defects rejected for the right reason. At most 1 of 25 defective answers accepted. At most 2 of 20 correct answers rejected. |
| Together | At least 70% of defects rejected, at most 2 of 25 accepted, at least 60% of all cases decided |
| Repeatability | At least 90% same outcome |

**60 cases can rule models out but cannot certify one.** Even 0 of 25 accepted defects still allows a true rate of up to 13%.

### Limits of interactive sessions

1. **The product is tested together with its model.** System prompt, effort setting and file tools differ and are only partly visible.
2. **Items share a session.** Earlier items can influence later ones. The fixed order makes this equal for all models and does not remove it.
3. **Isolation depends on you.** The harness refuses folders that inherit project instructions. It cannot stop a session from opening other files, using memory or running code. Extra files are reported.
4. **Models can change** between two runs under the same name.
5. **No temperature control**, so two runs show only a part of the variation.
6. **If Antigravity writes the benchmark**, its later sessions come from the same product and perhaps the same model family. It may find its own cases easier, even without any memory. Report its results separately and base no choice on them alone.
7. A Claude model wrote the evaluator and the instructions. That may favour Claude.

## 7. Evaluator changes

Approved and done on 16 December 2026. The Phase 3 baseline stays available as commit `d4c0ca5` with the local tag `evaluator-phase3-baseline`.

| # | Change | Effect |
|---|---|---|
| 1 | The judge gets each citation text with the record it names. Records after the cutoff are not shown. | 3 more defects found |
| 2 | The judge is asked whether something important is missing | 2 more |
| 3 | The result report of each funded placement must be cited | 1 more, by code |
| 4 | Metrics in data fields must be right to the cent | 1 more, by code |
| 5 | The judge can name the cutoff and a missed request | 2 cases no longer open |
| 6 | A missing trace is a minor note. Our own plan then shows whether an instruction was followed. | Answers can pass on their own |
| 7 | Findings that rest on our reading say so | Blame is no longer stated as certain |

Each change has a test that fails on the baseline. The 54 earlier tests pass unchanged, and the historical comparison gives the same results. The typed-claim results and the 46 and 34 historical cases did not change either.

**Rules that were missing in the public contract.** The evaluator demands a citation for the result of each funded placement and for the protected rate of each eligible one. The benchmark author could not have known this, and correct cases would have been rejected. Both are now in the contract.

## 8. Limits

1. No model has been measured.
2. The development cases come from the evaluator's author, share three scenarios and were used to find and close these gaps. Their rates do not generalize.
3. "Perfect" replies show an upper limit of the machinery, with my labels as truth.
4. The benchmark author will probably also be a model. A human second label reduces this problem and does not remove it.
5. The simulation treats errors as independent.
6. Typed claims were written by hand. How faithfully a model would write them is unknown.

## 9. Reproduce

From `rebuilt/`, offline and without a key:

```powershell
python -B -X utf8 -m unittest evaluator.test_evaluator evaluator.test_corrections calibration.test_calibration calibration.test_sessions
```
```powershell
python -B -X utf8 -m calibration.run --cases
```
```powershell
python -B -X utf8 -m calibration.typed
```
```powershell
python -B -X utf8 -m calibration.origins
```
```powershell
python -B -X utf8 -m calibration.sensitivity
```
```powershell
python -B -X utf8 -m calibration.sessions replay calibration/mock_experiment --cases development
```

`calibration.origins --history` also needs the private release files.
