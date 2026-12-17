# Allocation optimizer

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

**Phase 2 with rollout policy and agent integration · 16 December 2026 · Accepted on the offline validation**

The optimizer in [rebuilt/optimizer](../rebuilt/optimizer) finds exact optima for small allocation problems and says so only when it has a proof. It fixes the overlapping-cap defect: 90 outcomes where the historical solver stops at 50. On the 500 historical cases that defect never mattered. With the same objective, the new solver buys exactly what was submitted in all 500.

The agent can now run on it: `python rebuilt/main.py --optimizer exact`. The historical solver stays the default and unchanged.

The design approved at the checkpoint is kept unchanged in OPTIMIZER_PROPOSAL.md. The state of the work and next steps are in HANDOFF.md.

## 1. Results

| Question | Measured |
|---|---|
| Both overlapping-cap counterexamples | Historical solver 50, new solver 90, independent reference 90 |
| Random crossing caps, 1,000 problems | Historical solver suboptimal in 56. Median loss 8.1%, largest 38.1%. The new solver was never worse and proved every optimum. The reference checked the 616 problems with up to four placements and agreed on all. |
| Unseen synthetic problems, 664 in two groups | 0 wrong optima, 0 illegal plans, 0 false infeasibility claims, 0 invalid bounds |
| Verifier against a separate definition of legality | 12,000 unseen random purchases, 0 disagreements |
| Historical cases adapted | 500 of 500 |
| Historical status | 497 optimal, 3 with no supported spend (cases 429, 513 and 639, all withheld in the submission too) |
| Unseen problems under each rollout policy, 400 | 0 faults with `max_outcomes`, `least_spend` and `review` |
| Claims on 6 to 14 placements, 840 results | 0 contradicted by outside references, although 580 searches were stopped early |
| Whole agent on the 500 recorded requests, without prose | 500 rows pass the final check. Bookings equal those of the benchmark. |
| Historical run time per solve | Median 1.4 ms, 95th percentile 6.0 ms, maximum 19 ms. 1 to 7 search nodes. |
| Reproducibility | Same decision bytes with repeated runs, reversed inputs, fresh processes and different hash seeds |
| Preserved historical files | 301 of 301 hashes match, in the archive and in the checkout |

Times are from one Windows host with Python 3.14.10. No inference was bought.

### Historical comparison: solver against policy

The historical solver filled the best rate first until a limit stopped it. For a cost-per-outcome request that amounts to maximizing outcomes. The shadow run therefore solves each case twice: once with that historical objective, then with the approved objective and rollout policy.

| Comparison | Cases | Meaning |
|---|---:|---|
| Same objective, same booking | 500 | No improvement and no regression from solver correctness |
| Approved policy, same booking as submitted | 416 | Includes 335 cost requests where the submission already was the largest plan at the lowest cost |
| Approved policy, lower unit cost and less volume | 80 | The submission also bought less efficient placements to use more budget. In 46 of them the request asks for that, see below. |
| Nothing booked in both | 4 | No supported spend in three. In one, booking nothing is the best net value. |

**What the rollout policy changed:** 415 cost requests that Phase 2 left open for review now have a recommended size. No objective value changed, and no solver defect was fixed on these cases.

**Correction, found while designing Phase 3: 46 of the 80 plans miss an instruction.** Those requests say how far to go, for example that all the room in the approved markets should be used. The reader has no rule type for this, so the optimizer never received it and applied the default size. These 46 are a gap in reading the request. They are not an effect of policy, as this document said before, and not a solver defect. Another 16 ask how to split a stated amount and 18 how many dollars can be spent, which is open to interpretation. **Until this is settled, do not use the exact path for cost requests that state a size.** [EVALUATOR.md](EVALUATOR.md#6-the-80-changed-bookings-corrected-attribution) has the details.

**The 80 differences are not improvements by themselves.** Across them the submission spent $9,990 for 1,915 projected outcomes. The recommended plans spend $5,655 for 1,270. Over all 500 cases it is $63,054 for 12,158 against $58,719 for 11,513. Each of the 80 is cheaper per outcome and delivers fewer outcomes.

**Our policy differs from the organizer's samples on purpose.** The difference was reviewed and the policy confirmed on 16 December.

| | Our default | Organizer's samples |
|---|---|---|
| Takes "lowest cost per outcome" as | A limit on quality: only placements at the lowest achievable unit cost | An order of purchase: cheapest first, then the next, while budget and caps allow |
| Unused budget | Stays unallocated | Often moves to more expensive placements |
| Seen in | All 415 cost requests with a default size | 20 of 34 sample answers fund several unit costs |

The samples show one valid preference, and the optimizer is not tuned to copy them. A client who wants volume can say so in the request. Rows from the exact optimizer should therefore not be expected to score like the submission.

All 500 submitted plans pass the new verifier, and rerunning the historical solver on the recorded rules reproduces all 500 submitted bookings. These comparisons depend on the recorded interpretation of each request. A misread request would be misread on both sides. Nothing here predicts an official score, and this run does not reproduce the historical CSV.

## 2. What the solver promises

| Status | Meaning |
|---|---|
| `optimal` | The plan passed the verifier, and an exhausted exact search proves the objective and the tie-breaks |
| `optimal_primary` | The main objective is proven. The tie-break is open, because work stopped or because no smallest plan exists. |
| `feasible_unproven` | A legal plan was found, but a better one might exist. Any bound shown is valid. |
| `no_solution_found` | Work stopped before a legal plan was found. This says nothing about feasibility. |
| `no_supported_spend` | No purchase with positive projected outcomes is allowed, so the ratio has no value |
| `infeasible` | Exhausted search found no legal plan. The certificate says so if options blocked by unresolved evidence might change that. |
| `unsupported`, `invalid_input` | The problem cannot be represented faithfully. The reason is named. |
| `verification_failed` | The verifier disagreed with the solver. Nothing is released. |

Every result carries `authority: recommendation_only`. No status is permission to spend.

`allocations` holds the recommended booking. It is filled only for `optimal` results whose size needs no review. `candidate_allocations` shows the plan under consideration in every other case. Released money plus `unallocated_budget` always equals the budget.

Every result has the same fields: objective values with units, bound with direction, gap, limit findings with slack, verified alternatives, unresolved evidence, work done and stop reason. The alternatives are candidates that were actually evaluated. The spend–outcome frontier is built from them and is labelled `sampled`.

## 3. Formulation

Each action *i* is a purchase option with quantity *x<sub>i</sub>*, exact cost *c<sub>i</sub>* and projected outcomes *q<sub>i</sub>* per unit. An action can have several placement legs, which are always bought together.

- **Cents domain.** All quantities are whole units, and every leg and limit is a whole number of cents. A divisible placement uses one-cent units. An indivisible booking has a maximum of one.
- **Rational domain.** Actions can be continuous, and amounts can be fractions of a cent. Whole bookings can be mixed in. Floats are rejected in both domains.
- **Limits.** Budget, spending and outcome floors, and any number of overlapping caps over placement spend. Further rules cover exclusive choices, prerequisites, minimum purchase sizes and pooled protective rates.
- **Evidence.** A purchase needs an outcome projection, a source and passing gates. Protective rates use the least favourable counts in the stated range and an inclusive limit. Missing evidence blocks spending.

| Objective | Exact problem | Comparison order |
|---|---|---|
| Maximum outcomes | max Σ q·x | Outcomes, client priorities, least spend, stable IDs |
| Maximum net value | max Σ (v·q − c)·x | Net value, client priorities, least spend, stable IDs |
| Minimum spend | min Σ c·x, usually with an outcome floor | Spend, client priorities, stable IDs |
| Minimum cost per outcome | min Σ c·x / Σ q·x, over plans with positive outcomes | Ratio, client priorities, rollout policy, least spend, stable order |

`floor_outcomes` adds a whole-number count *y* with *y ≤ q·x* and *y ≥ q·x − (1 − 1/d)*, where *d* is the denominator of *q*. With whole *x*, this makes *y* exactly the rounded-down projection.

**Not supported:** rounding a continuous purchase, a ratio as a secondary priority, nonlinear response such as diminishing returns, and a prerequisite on a continuous purchase that has no stated minimum.

## 4. Why a finished search is a proof

1. **Relaxation.** Dropping whole units, exclusive choices, minimum sizes and prerequisites leaves a bounded polytope. A linear objective, and each linear tie-break after it, is optimal at a corner.
2. **Ratio.** A plan's ratio is an average of its corners' ratios, weighted by outcomes. Corners with no outcomes can only add cost. The best corner with positive outcomes is therefore a valid lower bound on unit cost.
3. **Corners.** At a corner, *k* general limits hold exactly and the other variables sit on their own bounds. The solver tries each such combination in exact arithmetic and drops partial ones that already break a limit. Equality rows are always active.
4. **Branching.** If the best corner breaks a dropped rule, the node splits into children that together contain every legal plan. Each child inherits its parent's bound.
5. **Pruning.** A node is dropped only if its bound is no better than the current plan in the complete comparison order.
6. **Interruption.** The reported bound is the best among the current plan and all open nodes. If the first relaxation never finished, there is no bound, and the result says so.

**Equal unit cost.** At the proven ratio the solver finds the largest plan and the smallest. If buying nothing is legal, continuous purchases without a minimum can shrink forever, so no smallest plan exists. The largest plan still exists. Under `least_spend` the result is then `optimal_primary` with reason `tie_break_not_attained`.

### Rollout size

A request for the lowest cost per outcome does not say how much to buy. **The default below is a business interpretation and not a mathematical consequence of minimizing unit cost.**

1. Satisfy every hard limit.
2. Minimize cost per outcome.
3. Maximize projected outcomes without giving up step 2.
4. Spend the least among plans that are still equal.
5. Break the last ties in a fixed order: the better protected rate first, then the ID.

| `sizing` | Recommended size |
|---|---|
| `max_outcomes`, default | The largest projected volume at the proven lowest cost |
| `least_spend` | The smallest plan at that cost |
| `review` | None. Both sizes are shown and nothing is recommended. |

A size stated by the client comes before the policy. The result records who decided (`sizing_policy.source`), whether the size is proven, and the smallest plan for comparison. If the cost or the size is not proven, the status says so and nothing is recommended. All outcome counts of a plan are projections from past rates. Confirmed past results stay in their own fields.

**Work.** For *n* variables and *m* general limits there can be up to Σ<sub>k</sub> C(m,k)·C(n,k)·2<sup>n−k</sup> corners per node, and node counts can grow exponentially. Default limits are 256 nodes and 150,000 partial or complete active sets. Both are deterministic. The optional wall-clock limit is not, so results stopped by it can differ between runs.

**Planned, not implemented:** a tolerance for a higher unit cost in exchange for more projected outcomes, with a spend–outcome efficiency frontier. It sits between our default and the samples' behaviour. See the roadmap.

## 5. Independent checks

- [verify.py](../rebuilt/optimizer/verify.py) recomputes every limit and objective from the typed input. It does not see the solver's matrix or search. It shares the input validation and field definitions with the solver, so a wrong validation rule would affect both.
- [oracle.py](../rebuilt/optimizer/oracle.py) enumerates whole-unit grids.
- [referee.py](../rebuilt/optimizer/referee.py) imports nothing from the package. It enumerates whole purchases and solves the continuous part by Fourier–Motzkin elimination, so it can check continuous and mixed problems. It is practical up to about four continuous placements.

**The verifier establishes legality and value. It cannot see a missed better plan.** Tests with injected faults show both sides. Dropped caps, inflated yields, ignored gates, ignored exclusivity, ignored whole units and an optimistic safety bound were all stopped as `verification_failed`. When half the corners were skipped on purpose, some inferior plans passed as optimal. Only the reference solvers detected those. The solver also rejects its own claim if a verified alternative it already holds is better, which catches some of these.

### Is a claim ever wrong when the search is cut off?

An earlier note called proofs "unreliable" from about ten placements. That wording was wrong. **The solver stops finding proofs. It does not give false ones.**

[at_scale.py](../rebuilt/optimizer/at_scale.py) tests this on problems with 6 to 14 placements. An exact simplex method settles the continuous ones and full enumeration the whole-unit ones. Both are independent of the solver's search. With 12 different work limits, 840 results contained 260 claims of optimality and 323 bounds. None was wrong, and none of the 580 stopped searches released money. As a check on the check, four faults planted in the bound and stopping logic were all detected.

This is a performance limit. It is documented in section 7 and deferred, without a native solver.

### Defects found and fixed during validation

| Defect in the first implementation | Fix |
|---|---|
| A cost-per-outcome request whose spending floor could be met only by purchases with no outcomes was called `infeasible` | A second search separates an undefined ratio from an empty feasible region |
| A smallest plan was reported as not attainable when continuous purchases had a minimum size | Purchases that cannot shrink are now separated from those that can |
| Small problems with rounded counts exhausted the work limit. Three of 64 development problems failed. | Corner enumeration with early rejection and equality handling. One case that was unfinished at 150,000 active sets now finishes in about 2,100. |
| Released money plus the unallocated balance did not equal the budget when a size needed review | Separate balances for released and candidate plans |
| A plan whose bound matched its value was still labelled unproven | Reported as `optimal_primary` |
| An explicit client priority for volume still triggered a size review | The client's priority now settles the size |
| Recorded counts stored as JSON floats made case 643 invalid | Converted exactly in the adapter. The case had failed closed, with no spend released. |
| The adapter checked zero tolerance on the protected metric and left out other audited metrics. No historical result changed. | One check per audited metric |
| The adapter ignored a signed remaining capacity, as the historical solver does. All 17 in the scored set are zero with a $0 cap, so no plan was affected. | Projected outcomes may not exceed the capacity |
| One test expected a looser bound than the solver correctly gave | Corrected the test: whole-unit limits tighten 92.5 to 92⅓ |

### Protocol

Development used seeds 2026121601 and 2026121701. The solver source was hashed, and then the unseen groups (seeds 2026121699 and 2026121799) were run once, with no faults. The size-review fix came after that. It changes only whether a proven plan is released. The second run is therefore a regression check, also clean, and these seeds no longer count as unseen.

For the rollout policy the source was hashed again, and seed 2026121688 was run once under all three policies, with no faults. The solver files have not changed since. The adapter gained the capacity limit afterwards. The synthetic group does not use the adapter.

## 6. Two worked examples

Output below is from `python -B -m optimizer.walkthrough`.

### Overlapping caps

There is $100 to spend. East and West hold $50 each, and ad A may use $50 in total. A earns 1 outcome per dollar in East and 0.9 in West. B earns 0.9 in East.

The historical solver takes the best rate first: $50 on A in East. That uses up East and ad A together. B has no room in East, A has no allowance left for West, and $50 stays idle at **50 outcomes**.

The new solver treats the caps as one system and compares its corners:

| Corner | Outcomes |
|---|---:|
| A/West $50 + B/East $50 | **90** |
| A/East $50 | 50 |
| A/West $50 | 45 |

The best corner already uses whole cents and breaks no rule, so the first node finishes the search. Its value is also the upper bound, so the gap is 0. The verifier recomputes $100 and 90 outcomes from the original input and finds the budget and all three caps exactly used.

The bound can be checked by hand. Every dollar earns at most 0.9, except that A/East earns 0.1 more. Each dollar in A/East also uses two caps at once, which lowers the most that can be spent by a dollar. The trade loses 0.8 outcomes per dollar, so 0.9 × 100 = 90 cannot be beaten.

### Equal unit cost

One ad projects 10 outcomes per $20 at any size, and the budget is $80. The client asks only for the lowest cost per outcome.

1. The ratio search finds $2.00 per outcome and proves nothing is cheaper. Buying nothing is excluded because its ratio is undefined.
2. At $2.00, the largest plan is $80 for 40 outcomes.
3. The smallest plan is **$0.01 for 0.005 outcomes**. It meets the stated goal and is useless as a rollout.
4. The request names no size, so the default policy recommends $80 and shows the $0.01 plan beside it.

If the client asks for the least spend, the answer is $0.01. With at least 10 outcomes as well, it is $20. Under `review`, nothing is recommended.

## 7. Limits

| Problem type, five runs each | 2 placements | 4 | 6 | 8 | 10 | 12 |
|---|---:|---:|---:|---:|---:|---:|
| Continuous spend | 5 proven | 5 | 5 | 5 | 1 | 0 |
| Divisible cents | 5 | 5 | 5 | 5 | 0 | 0 |
| Whole bookings | 5 | 5 | 5 | 5 | 3 | 4 |
| Rounded counts on divisible cents | **0** | 0 | 0 | 0 | 0 | 0 |

These problems have about half as many crossing caps as placements. Median time at eight placements is about half a second for divisible spend. Past the limit the solver reports an unproven plan or no plan.

- **Rounded counts on divisible spend are the weakest area.** Realistic cent amounts exhaust the node limit even with two placements. All 20 historical requests with rounding use whole bookings and solve in 7 nodes or fewer.
- **There is no bound if the first relaxation is cut off.** This happens from about ten placements, or four with rounded counts. The agent then books nothing for the request.
- **The 500-case result says little about scale.** Those cases have at most four placements.
- **The reading of the request is trusted.** If a rule was misread or missed, the plan is proven for the wrong problem. In 46 historical cases the competition reader missed an instruction on size, see section 1. The agent now asks for the size separately, see section 8.
- **A capacity is compared with outcomes.** One unit per outcome is the least it can mean. If an outcome uses more, the limit is too loose.
- **Forecasts are linear.** They carry past rates forward without diminishing returns or uncertainty in the yield.

An exact simplex method in standard Python could replace corner enumeration without a new dependency, and would address the second limit first. A native solver would go further but needs floating-point proposals rechecked in exact arithmetic. Neither is needed for the current workload.

## 8. In the agent

```text
read rules -> adapter -> optimizer -> verifier -> facts, draft, review -> row -> verifier again
```

[allocate.py](../rebuilt/agent/allocate.py) connects the parts. `--optimizer historical|exact` selects the solver and `--sizing` the policy.

| Requirement | How it is met |
|---|---|
| No silent fallback | Unsupported, unproven and unsized requests book nothing, and the reason is in the row and the trace. The historical solver is never called. A solver that disagrees with its verifier also marks the case incomplete. |
| Final candidate verified | The finished row is read back. Its amounts must equal the verified plan, add up to the budget, satisfy every limit again and reach the proven objective. |
| Composition cannot change money | The model writes text only. A row that differs is replaced by one that books nothing, and the run is not published. |
| Sizes stated by the client | `fill_room`, `least_spend`, `spend_exactly`, `target_outcomes` and `fund_markets` come from a second, short question to the model, and code checks quote and amount. A size that is seen in the text but not read, or that has no clear amount, holds the money as `size_needs_review`. |
| Visible decisions | `decision` in the trace holds status, proof, bound, gap, policy, smallest and largest plan, more volume at a higher cost, blocked placements with sources, limits with slack, unresolved evidence and work. |
| Historical path | It is the default and does not load the optimizer. Its 500 rows and traces on recorded answers are byte for byte the same as before, and the mixed-version replay still reproduces the submitted CSV. |
| Separate runs | Exact runs use their own folder and publish only to a path named with `--output`. A folder cannot be reused with other settings. `recover.py` refuses these runs. |

**The two solvers on made-up requests.** [test_allocate.py](../rebuilt/agent/test_allocate.py) runs 24 requests through the real pipeline with a local stand-in for the model. The plans were worked out by hand. The historical solver differs in four: it misses the crossing caps, buys volume at a worse cost, books an indivisible $120 block for $100, and plans 50 sales from a stock of 20. None of the 500 historical cases has the last two situations.

**Not shown:** how well the model writes about these plans. The writing prompt has an added section on size, so recorded answers do not fit and no new ones were bought.

## 9. Reproduce

From `rebuilt/`, with no credentials. The benchmark blocks network access.

```powershell
python -B -X utf8 -m unittest optimizer.test_optimizer optimizer.test_adversarial
python -B -X utf8 -m optimizer.walkthrough
python -B -X utf8 -m optimizer.benchmark hashes
python -B -X utf8 -m optimizer.benchmark historical
python -B -X utf8 -m optimizer.benchmark held_out
python -B -X utf8 -m optimizer.benchmark policy
python -B -X utf8 -m optimizer.benchmark synthetic
python -B -X utf8 -m optimizer.at_scale
python -B -X utf8 -m agent.test_allocate
python -B -X utf8 -m experiment.planted_faults proofs policy pipeline
```

`at_scale` takes about eleven minutes, `synthetic` and the planted faults about four each, and the others less than one. Reports go to `rebuilt/runs/rollout_policy/`. Those of Phase 2 stay in `rebuilt/runs/optimizer_phase2/`. The `hashes` and `historical` jobs need the private checkout, and `historical.json` contains challenge-derived rows that should stay private. The decision digest for the 500 cases is `483c0f1d8186b9a6bd27ff8f8af392ce7bd53ebc74809f5ddccdf107dcfe1c5d`.
