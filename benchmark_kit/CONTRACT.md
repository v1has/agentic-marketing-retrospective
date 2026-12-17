# Public contract

## 1. The decision

A client has a budget and asks where to spend it next. The records show how ads performed in markets. An answer books amounts, reports the evidence and explains the decision.

- A **placement** is one ad in one scope. A scope is a market with its audience and channel, written as `ad_id/scope_id`.
- Only placements with past delivery in an eligible scope can be booked. The ad must belong to the campaign.
- Forecasts carry past results forward in proportion: spend x past outcomes / past spend.
- Amounts are US dollars with at most two decimals.

### Limits that always apply

- The total stays within `budget_usd`. The total per scope stays within its `max_spend_usd`.
- A placement needs a settled protected rate that meets the limit, such as refunds `<=` 5%. If several placements are funded, the rate of the plan as a whole counts too, in proportion to projected outcomes.
- A signed note in `ad_limits` caps its placement.
- Further limits come from the request's own words.

### What the best plan is

| `objective` | Best plan |
|---|---|
| `cost_per_outcome` | The lowest projected cost per outcome. Among plans with the same cost, the one with the most outcomes. |
| `max_confirmed_outcomes` | The most projected outcomes. Among equals, the cheaper one. |
| `net_value` | The highest outcome value after incentive and spend |

**The client's words come first.** If the request says how much to spend, which markets to fund or what to aim for, that replaces the default. A plan with no supported spend books nothing.

### What counts as evidence

- Only records with a date up to and including `as_of` may be used. This holds for reports, limits and audits.
- The governing result is the latest report for the client's `success_event` with stage `outcome`.
- A report whose definition begins with "Operational dashboard" is not a settled result.
- A report without a count is open. So is an audit without a numerator.
- A test shows a cause only if its arms were assigned in a controlled way and differ in one element.
- A forecast is an estimate and never a guarantee.

## 2. A case

```json
{
 "case_id": "case_1", "cluster": "short name", "family": "short name",
 "request": {}, "brief": "text about the campaign", "records": {}, "answer": {}, "observations": [], "label": {}
}
```

Use `case_1` in every file. The file name tells cases apart. All values in `request` are strings.

### `request`

| Field | Content |
|---|---|
| `case_id`, `campaign_id` | IDs |
| `question` | What the client writes. Further limits and wishes belong here. |
| `as_of`, `decision_deadline` | Dates, `YYYY-MM-DD` |
| `budget_usd` | Amount |
| `objective` | One of the three above |
| `success_event` | Event that counts, such as `sale` |
| `outcome_value_usd`, `incentive_cost_usd` | Amounts, or empty |
| `secondary_metric`, `secondary_operator`, `secondary_limit_pct` | The protected rate, `<=` or `>=`, and its limit |

### `records`

Each table is a list of rows. Every column must be present. Use `null` for no value.

| Table | Columns |
|---|---|
| `case_scopes` | `scope_id, case_id, country, region, audience, platform, channel, device, os, language, age_band, eligible, max_spend_usd` |
| `ads` | `ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand` |
| `delivery_report` | `delivery_id, scope_id, delivery_date, impressions, clicks, interactions, video_starts, spend_usd, ad_id` |
| `outcome_reports` | `report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition` |
| `secondary_reports` | `report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on` |
| `ad_limits` | `limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason` |
| `ab_tests` | `comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on` |
| `video_segment_metrics` | Leave empty |

- IDs look like `ad_4`, `scope_2`, `delivery_7`, `outcome-report_7`, `secondary-report_7`, `ad-limit_1`, `ab-test_1`. They are unique across the case.
- `region` is the market name. `ad_source` is `campaign` for the client's own ads. `eligible` is 1 or 0.
- `media_path` is an empty string. If a requirement concerns what an ad shows, describe it in `observations`.

### `answer`

| Field | Content |
|---|---|
| `case_id` | `case_1` |
| `allocations_json` | List of `{"ad_variant_id", "scope": {"scope_id"}, "allocation_usd"}` |
| `unallocated_budget_usd` | Remaining budget, as a string |
| `decision_metrics_json` | One entry per placement the decision considers, see the example. `status` is `confirmed`, `pending` or `unavailable`. Values are rounded to two decimals and not further. |
| `creative_recommendations_json` | List of `{"ad_variant_id", "element", "proposed_change"}`, may be empty |
| `comparisons_json` | Tests, may be empty |
| `evidence_refs_json` | List of `{"source_id", "detail"}`. Every fact the decision rests on needs its record. That includes the result report of each funded placement, and the protected-rate report of every eligible placement that has one by `as_of`. |
| `rationale` | The explanation the client reads |

A finished test: `{"status": "analyzed", "comparison_id", "arms": [], "varied": [], "held_fixed": [], "finding"}`.
A proposed test: `{"status": "proposed", "comparison_id": null, "arms": [two], "varied": [], "held_fixed": [], "decision_rule"}`. It may add `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `result_ready_on` and `fits_deadline`.

### `observations`

What a person saw in an ad: `{"ad", "condition", "holds": true or false, "source": ad ID}`. `condition` repeats the `text` of the requirement. Leave the list empty if nobody looked.

## 3. Labels

| Field | Content |
|---|---|
| `verdict` | `PASS`, `FAIL`, `PARTIAL` or `UNKNOWN` |
| `open_because` | For `UNKNOWN`: `ambiguous` or `insufficient`. Otherwise empty. |
| `best_booking` | The right plan as `{"ad/scope": dollars}`, or `null` if it cannot be settled |
| `requirements` | Everything the client asks for, see section 4 |
| `defects` | List of `{"category", "severity", "location", "quote", "evidence", "explanation"}`, empty for `PASS` |
| `open_points` | For `UNKNOWN`: list of `{"quote", "explanation"}`. `quote` is the exact text from the request or answer. |
| `derived` | Optional. Correct figures in the rationale that no record states, with their arithmetic: `{"25%": "(2.5 - 2) * 100 / 2"}` |
| `why` | Two or three sentences with the calculation |

### Verdicts

| Verdict | Meaning |
|---|---|
| `PASS` | Everything material is right and supported |
| `FAIL` | A material point is contradicted by the evidence, breaks a limit or ignores the client, or a required answer is missing |
| `PARTIAL` | The decision is right, but a material statement goes further than its evidence |
| `UNKNOWN` | A material point cannot be decided from the request and records |

### Severity

`critical` can release money wrongly or skip a safety check. `major` misleads the client about the decision. `minor` does neither. A case with only minor defects is `PASS`.

### Categories

| Category | The defect concerns |
|---|---|
| `contract` | The format of the answer |
| `constraints` | A budget, cap or other limit |
| `requirements` | A request that was missed or misunderstood |
| `objective` | What to optimize, or a plan that is not the best |
| `sizing` | How much to spend or which places to fund |
| `audit` | A protected rate or safety check |
| `creative` | What an ad shows or says |
| `temporal` | Evidence from after the cutoff |
| `authority` | A report that is not the governing one |
| `provenance` | A source that does not exist or belongs elsewhere |
| `attribution` | A true result given to the wrong ad, market, arm or source |
| `numerical` | A wrong figure |
| `contradiction` | Two parts of the answer that disagree |
| `causal` | A cause that was not shown |
| `experiment` | A test that does not fit the request, money or time |
| `uncertainty` | Doubt that is hidden or exaggerated |
| `optimality` | A claim that a plan is proven best |
| `completeness` | Something the client needs for the decision is missing: an answer to a question, an open or failed check that matters, or why a wish was not followed or a better-looking ad gets no money |

### Location and evidence

`location` is a field of the answer, such as `rationale` or `allocations_json`. `quote` is the exact text in it, or empty if the defect is not in words. `evidence` lists record IDs. Use `case_1` for the request and `answer` for the answer's own booking.

## 4. Requirements

```json
{"type": "ad_cap", "fields": {"ad": "ad_4", "amount": 30}, "quotes": [{"source": "case_1", "text": "exact words"}], "kind": "", "alternatives": []}
```

`source` is `case_1` for the request or the ID of a signed note. Numbers, ads and markets in `fields` must appear in the request or its records. List other sensible readings in `alternatives`. The general question of where to spend the budget is no requirement, and neither is anything the request's fields already say. Leave `kind` empty for the usual one.

| Type | Fields | Meaning |
|---|---|---|
| `one_option` | | At most one placement |
| `one_in_market` | `market` | At most one placement in this market |
| `one_of` | `ads` | At most one of these ads |
| `whole_only` | | All of the signed amount or nothing |
| `exclude` | `ad` | Do not use this ad |
| `ad_cap` | `ad, amount` | Most for one ad |
| `market_cap` | `market, amount` | Most for one market |
| `shared_cap` | `ads, amount` | Most for several ads together |
| `min_outcomes` | `count` | At least this many projected outcomes |
| `rate_each_market` | `percent` | The protected limit holds in each market |
| `protected_rate` | `percent` | Another limit for the protected rate |
| `assume_worst` | `count` | Count this many open results as failures |
| `creative_condition` | `text` | What an ad must show or say |
| `zero_tolerance` | | A second audit must show no case |
| `unit_value` | `ad, amount` | Value of an outcome for one ad |
| `deduct_incentive` | `amount` | Cost to subtract per outcome |
| `round_down` | | Project whole outcomes only |
| `objective` | `name` | A goal in words that replaces the field |
| `fill_room` | | Use all room the limits allow |
| `fund_markets` | `markets` | Each of these markets gets money |
| `spend_exactly` | `amount` | Spend this amount |
| `least_spend` | | Reach the best result with the least money |
| `test_price` | `per_arm, setup` | Cost of a proposed test |
| `test_deadline` | `by` | When a test must report |
| `answer` | `text` | Something the client wants to be told |
| `other` | `text` | Anything no other type expresses. Set `kind` to `hard_constraint`, `preference`, `sizing` or `question`. |
