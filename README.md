# A Marketing Agent in Retrospect

**Beyond the Submission, entry 01**

An interactive engineering retrospective on my HackerRank Orchestrate submission: what an audit found, how the agent was rebuilt, and what testing an LLM-based evaluator showed.

**Read it here:** [A Marketing Agent in Retrospect](https://v1has.github.io/agentic-marketing-retrospective/a-marketing-agent-in-retrospect/), part of the series [Beyond the Submission](https://v1has.github.io/agentic-marketing-retrospective/). The pages also open directly from the folder [showcase/](showcase), without a server or an installation.

> This is a technical case study. It is not a product, a production-ready agent or an academic paper.

## The short version

- **The submission** planned budgets for 500 requests. Its plans scored close to the top-ten median.
- **The audit** found an optimizer that could miss the best plan, explanations that could contradict the booking, a network failure that used up the spending cap, and an evaluator that noticed none of twelve kinds of planted defects.
- **The rebuild** replaced the optimizer, the inference client and the evaluator. All of it is tested offline. None of it has run in production.
- **The new evaluator did not pass its validation.** It met 6 of 10 criteria on 60 held-out cases.

| 60 held-out answers | Accepted | Rejected | Left open |
|---|---:|---:|---:|
| Correct, 20 | 8 | 7 | 5 |
| Defective, 25 | 0 | 25 | 0 |
| Open, 15 | 0 | 8 | 7 |

It accepted no defective answer, but it held back 12 of 20 correct ones. With 25 defective cases, a true rate of accepted defects of up to 13% would still fit the result. **This does not show that the evaluator is safe.**

## Key findings

| | Finding |
|---|---|
| **Measured** | Rejections by the model's own judgments: 1 of 20 correct answers. By the whole evaluator: 7 of 20. |
| **Measured** | Before the corrections, Claude and Codex led to the same outcome in all 20 development cases. In 11 of them both outcomes were wrong. |
| **Measured** | The submitted solver missed the best plan in 56 of 1,000 random problems with crossing caps, and in none of the 500 scored requests. |
| **Interpreted** | Six of the seven wrong rejections trace back to deterministic code. This comes from reading the code after the result. |
| **Proposed, untested** | Comparing contract and code line by line could have found at least two of these faults. No fix was made, so the effect is unknown. |

## The challenge

[HackerRank Orchestrate, December 2026](https://github.com/interviewstreet/hackerrank-orchestrate-december26) asked for an agent that plans marketing budgets. Each of 500 requests had a budget, a goal, a metric to protect and a cutoff date. The answer had to allocate money to ads and markets, cite its evidence and explain itself. Participants also had to build an independent evaluator. More in [The original submission](docs/ORIGINAL_SUBMISSION.md).

## Architecture

```
request ──► evidence ──► rules ──► plan ──► facts ──► explanation ──► check ──► answer
             code        model     code     code       model          code

answer ──► requirements ──► deterministic checks ──► semantic judge ──► adjudication
           model, quotes      code                   model, evidence     accept, reject
           checked by code                           checked by code     or leave open
```

A model may read and write. Only code decides an amount.

| Folder | Content |
|---|---|
| [submission/](submission/README.md) | The agent as released for the competition, with its known defects |
| [rebuilt/](rebuilt/README.md) | The rebuilt agent, optimizer, evaluator and calibration tools |
| [benchmark_kit/](benchmark_kit/AUTHORING.md) | What the author of the independent cases received |
| [results/](results) | Recorded results without any case text |
| [showcase/](showcase) | The website: the series page, the article with its reports, and the scripts that generate its data and check its links |
| [docs/](docs) | Methodology and engineering reports |

## Read more

1. [Methodology](docs/METHODOLOGY.md): pilot, trial, frozen validation, and what happened after scoring
2. [Final engineering report](docs/FINAL_REPORT.md): every criterion, cause and limitation
3. [The original submission](docs/ORIGINAL_SUBMISSION.md): result, architecture and audit
4. Details: [optimizer](docs/OPTIMIZER.md), [inference reliability](docs/INFERENCE_RELIABILITY.md), [evaluator](docs/EVALUATOR.md), [calibration](docs/CALIBRATION.md), [pilot review](docs/PILOT_REVIEW.md), [held-out protocol](docs/HELD_OUT.md)

## Reproduce

Python 3.12 or later, no packages, no key, no network. Run these from the folder `rebuilt/`:

| Command | Shows |
|---|---|
| `python -B -X utf8 -m optimizer.walkthrough` | The shared-cap failure, 50 against 90 outcomes |
| `python -B -X utf8 -m optimizer.benchmark synthetic` | The 1,000 random problems |
| `python -B -X utf8 -m evaluator demo` | Eight invented answers on their way through the evaluator |
| `python -B -X utf8 -m calibration.sessions replay calibration/mock_experiment --cases development` | A complete calibration run with invented replies |
| `python -B -X utf8 -m agent.test_core`<br>`python -B -X utf8 -m agent.test_allocate`<br>`python -B -X utf8 -m agent.test_reliability` | Agent tests with a local stand-in for the model |
| `python -B -X utf8 -m unittest optimizer.test_optimizer optimizer.test_adversarial evaluator.test_evaluator evaluator.test_corrections calibration.test_calibration calibration.test_sessions test_validate test_flash_pilot` | The other test suites, about three minutes |
| `python -B -X utf8 -c "from calibration.cases import evaluator_hash; print(evaluator_hash())"` | The hash of the frozen evaluator, as recorded in [final_freeze.json](rebuilt/calibration/final_freeze.json) |

From the top folder, `python -B -X utf8 showcase/export.py --check` recomputes the data of the website and compares every marked figure in its text.

**What cannot be reproduced from here:** the 500 scored answers, the pilot scores, the trial and the held-out validation. They need material that is not published.

- The challenge data belongs to the organizer. I found no license that allows redistribution.
- Benchmark cases and raw model replies are private. Only outcomes by case number are included.

## Known limitations

- **Evidence:** 60 invented cases by one author, one model, one run. Six labels are disputed, and none was changed.
- **Independence:** Claude wrote the evaluator and its reports, and a Claude model was the judge.
- **After scoring**, the coding agent opened 14 held-out cases with their labels, without permission, to find causes. The result was already fixed, but the set is used up.
- **Integration:** the rebuilt agent has never run end to end with a live model.
- **Optimizer:** from about ten crossing placements there is often no proof, and the agent then books nothing.

## How it was made

Claude Code and Codex did much of the engineering and wrote the internal reports. This is an independent project, not affiliated with HackerRank or with the makers of the models.

## Licence

[MIT](LICENSE). The challenge data is not part of this repository and not covered by it.
