# The original submission

## The task

HackerRank Orchestrate, December 2026, asked: are the campaigns working? Each request named a client's remaining budget, a goal, a metric to protect and a cutoff date. The agent had to

- decide which ads to fund, in which markets, with how much,
- stay within budgets, caps and limits,
- use only evidence available by the cutoff and cite it,
- judge finished tests, propose new ones and explain the plan.

An independent evaluator, the agent traces and a cost report were part of the submission.

## The system

| Step | Done by | What happens |
|---|---|---|
| 1. Evidence | Code | Collects results, limits and caps known by the cutoff |
| 2. Read | Gemini 3.8 Flash | Lists the rules in the request. Code checks every quotation. |
| 3. Creative gate | Gemini 3.8 Flash | Judges what viewers saw, if a placement depends on it |
| 4. Plan | Code | Applies the limits and places the money |
| 5. Facts | Code | Computes every figure the answer may use |
| 6. Explain | Gemini 3.8 Flash | Writes findings, tests and the rationale |
| 7. Second look | Code and Gemini | Finds and repairs faulty sentences |
| 8. Check | Code | Checks the format, then runs the evaluator |

It answered 500 requests and allocated $63,054 to 584 placements. The published run made live model calls for $4.45. Including reused answers, the output is based on calls for $8.73.

The release was a mix of four versions, with 490, 1, 4 and 5 answers. The final version alone reproduces all 500 bookings but only 392 complete rows.

## The result

The campaign plans came out close to the top-ten median, and the development transcript was not far behind. The code archive left more room for improvement, and the interview did not go well. HackerRank does not publish reasons for its scores, so the audit below looks at the work itself and does not try to explain them.

## What the audit found

| Finding | Evidence | Effect on the 500 answers |
|---|---|---|
| **The optimizer can miss the best plan.** It buys the best rate first and never takes a purchase back. | With one cap across two markets it reaches 50 outcomes, and 90 are possible. It missed the best plan in 56 of 1,000 random problems with crossing caps. | None. With the same objective, the exact solver books the same in all 500. |
| **The rationale is not checked against the booking.** | All 500 rationales were replaced by a wrong instruction. No verdict changed. | One released rationale described an outcome that could not happen. |
| **A required audit can be missing.** | Removing both citations of a required audit from a correct row left it at PASS. An invented source got a FAIL. | One released answer left out a requested safety check. |
| **A failed name lookup uses up the spending cap.** | 517 failed lookups reserved $7.20 of $10.30 for requests that were never sent. | One production run stopped. It was repeated. |
| **The evaluator misses defects of meaning.** | None of 12 kinds of planted defects was noticed. | It reported 451 PASS, 49 REVIEW and no FAIL. |

The code is in [submission/](../submission/README.md), unchanged except for one test file. The [list of files](../submission/README.md) names what was changed or left out. The numbers behind the last row are in [submitted_evaluator_probe.json](../results/submitted_evaluator_probe.json).
