# Inference reliability

> **Public edition** of an internal report. Private paths read `PRIVATE`, and folder names follow this repository. Quotations from challenge requests are paraphrased, one row of sample data was removed, and links to unpublished files are plain text. The findings are unchanged. "I" is the coding agent, Claude Code, that wrote the report.

**Implemented and tested offline, accepted provisionally · 16 December 2026 · Compatibility with the live service is not verified**

The model client now separates failures that cannot have cost money from failures that might have, and stops sending while the service is unreachable. In a simulation of the failed run of 13 December, the released client held $7.55 for 515 failed name lookups and stopped with 183 of 500 requests complete. The new client holds nothing for failed lookups. After a 20-minute outage it finishes all 500 by itself.

No model was called, no credit was spent and no historical file was changed.

## 1. What went wrong on 13 December

The facts come from `rebuilt/runs/full/ledger.jsonl`.

| Failure | Attempts | Counted toward the $10.30 cap | Could it have been charged? |
|---|---:|---:|---|
| Name lookup failed (`gaierror`), almost all from minute 30 to 48 | 517 | $7.1959 | No. There was no connection. |
| Connection dropped or lost during a request | 13 | $0.7389 | Yes. The balance fell about $0.125 more than the confirmed charges. |
| Confirmed charges | | $2.3556 | |

The released client wrote a reservation before it connected and kept it after every exception. It also went on asking, about 30 times a minute, until the reservations had used up the cap.

## 2. Design

**Connect first, reserve on disk second, send third.**

1. The money is set aside in memory. It counts toward the cap from this moment, across all threads.
2. The client connects: name lookup, TCP and TLS. A failure here releases the money. It is noted in `connectivity.jsonl` beside the ledger, with no ledger line and no used attempt number.
3. The reservation is written to the ledger and flushed to disk.
4. The first byte of the request is sent. From here every failure keeps its reservation unless the reply proves otherwise.

What decides is where the failure happened, not the name of the error. The same `gaierror` raised after step 3 would keep its money. The ledger format is unchanged, so the cost checker, recovery command and reports work without a change.

| Part | File |
|---|---|
| Limits, failure classes, transport, circuit breaker | [reliability.py](../rebuilt/agent/reliability.py) |
| Budget, ledger, retries | [models.py](../rebuilt/agent/models.py) |
| 26 tests | [test_reliability.py](../rebuilt/agent/test_reliability.py) |
| Planted faults, to test the tests | [planted_faults.py](../rebuilt/experiment/planted_faults.py) |
| Simulation of 13 December | [outage_replay.py](../rebuilt/experiment/outage_replay.py) |

## 3. Failure classes

| Class | When | Money | Next step |
|---|---|---|---|
| `not_sent` | Lookup, connection or TLS handshake failed | Released | Retry with backoff, up to 8 times per call. Counts for the breaker. |
| `uncertain` | Timeout, dropped connection or unknown status after sending started | **Held** | At most 3 such attempts per call. Counts for the breaker. |
| `provider` | 5xx, 408, or an error inside a 200 reply | **Held**, or the reported charge | As above |
| `rate_limited` | 429 | Released only with proof | Every thread waits as long as the provider asks. 5 attempts per call. |
| `account` | 401, 402 | Released only with proof | The run stops and names the key or credit problem |
| `refused` | 400, 403, 404, 422 | Released only with proof | No retry. Five 403 replies in a row stop the run. |
| `billable` | The model answered, but the answer is empty or broken | Reported charge, or held | At most 3 such attempts per call |

**Proof** means the service's own JSON error message with no usage and no answer in it. A 403 login page from a hotel network is not proof, so its reservation is held.

**Held money is never released automatically.** It stays in the ledger as `cost_basis: reserved` until a person compares it with the provider's bill. The service offers no lookup for a request whose answer never arrived. If a reply carried an ID, the ledger keeps it as `generation`.

**Waits** start at 8 seconds and double up to 120, each multiplied by a random factor from 0.5 to 1. `Retry-After` is read as seconds or a date, and OpenRouter's `X-RateLimit-Reset` as a time. If the provider asks for more than 300 seconds, the run stops and can be resumed later, because asking earlier would ignore the instruction.

## 4. Circuit breaker

| State | What happens |
|---|---|
| Closed | Normal work |
| Open | No request goes out. Waiting calls hold no money and use no attempts. |
| Probing | One thread connects and hangs up. Nothing is sent, so it is free. |
| Trial | After a good probe, exactly one real request goes out. If it works, the breaker closes. If not, the wait doubles. |

It opens after 5 connection or provider failures in a row, or when half of the last 20 requests failed. Rate limits and refusals show that the service is reachable, so they do not open it.

**The run stops, with everything saved, when** the breaker stayed open for 30 minutes, 4 trial requests failed, or at least 5 failures together hold more than 20% of the cap. The same command then continues. Finished answers are never bought again.

### Limits

Each can be changed with an environment variable `INFERENCE_<NAME>`, for example `INFERENCE_GIVE_UP_S=3600`. Invalid values are rejected at the start.

| Name | Default | Name | Default |
|---|---:|---|---:|
| `TRIES` | 5 | `OPEN_AFTER` | 5 |
| `UNCERTAIN_TRIES` | 3 | `WINDOW` | 20 |
| `CONNECT_TRIES` | 8 | `OPEN_SHARE` | 0.5 |
| `BASE_WAIT_S` | 8 | `PROBE_WAIT_S` | 5 |
| `MAX_WAIT_S` | 120 | `PROBE_MAX_S` | 60 |
| `CONNECT_TIMEOUT_S` | 20 | `GIVE_UP_S` | 1800 |
| `ANSWER_TIMEOUT_S` | 150 | `TRIALS` | 4 |
| `MAX_RETRY_AFTER_S` | 300 | `HELD_SHARE` | 0.2 |
| `REFUSALS` | 5 | | |

The tries, first wait and answer timeout are the released values. The others are judgments and were not tuned on data.

## 5. Tests

The tests use the real client and transport against a provider inside the test process. Any other address is refused. Every ledger is also read by the existing, separate cost checker.

| Scenario | Shown by the tests |
|---|---|
| 1. DNS outage, 300 requests | 0 sent, $0 held, under 60 lookups, the run stops by itself |
| 2. Failure before sending | Five kinds of error: no ledger line, no cost, attempt number unused |
| 3. Timeout after the provider started | Reservation held next to the answered retry, also after a restart |
| 4. Intermittent network | All 200 waiting requests finish after an outage. 150 requests finish with 30% of lookups failing. Each is paid once. |
| 5. Bad key | At most 4 requests for 100 calls, then a stop that names the problem |
| 6. Rate limiting | All threads wait as asked. Attempts are bounded. |
| 7. Concurrent requests near the cap | 16 threads, mixed outcomes, 4 random seeds: spent plus set aside never passed the cap at any ledger write |
| 8. Process killed | Killed while connecting: nothing held. Killed after sending: held. Finished answers kept in both. Eight threads killed four times with requests on their way: at every restart the ledger counts at least what the provider could charge. |
| 9. Duplicates | 8 threads asking the same call buy it once. The provider's request count equals the ledger's in a mixed run with retries. |

All 26 pass on Python 3.14 and 3.12.

### Planted faults

`experiment.planted_faults` breaks a copy of the code in one place at a time and expects the tests to fail. **They catch all 14 faults.** Four faults had survived at some point:

| Surviving fault | What it was | Result |
|---|---|---|
| A failed lookup keeps its money | **A correctness risk if it ever happened, hidden by duplicate code.** The money was released in two places, so breaking one changed nothing. | Released in one place. Caught by the outage test. |
| A used connection reconnects by itself | **Equivalent today.** Each connection carries one request, so there is no second send to repeat. It would become a risk of double charges if connections were ever reused. | A test now sends twice on one connection and requires an error. Caught. |
| A second breaker check removed | **Equivalent.** The step before it returns only when the breaker allows the request, under the same lock. | Dead code, deleted. |
| A request waiting for its turn goes out after the breaker opened | **Unnecessary requests, up to one per thread.** Each is still reserved and within the cap. The code was right, but no test proved it. | New test with twelve waiting requests. Caught. |

Other groups of planted faults cover the optimizer and its integration. The existing agent, recovery, evaluator and optimizer suites pass. The release check on `full_v2` gives the same result as before: 0 failed, 49 for human review.

## 6. Simulation of 13 December

Both clients ran the 500 recorded requests through the real `main.run` with its four threads and three passes. Calls, charges, answer times, dropped connections and the moment the lookups failed come from the ledgers. Time ran 100 times faster.

| | Recorded run | Released client, simulated | New client, simulated |
|---|---:|---:|---:|
| **Network stays down** | | | |
| Requests complete | 189 | 183 | 174 |
| Failed lookups written to the ledger | 517 | 515 | **0** |
| Held for failed lookups | $7.20 | $7.55 | **$0** |
| Held for uncertain requests | $0.74 | $0.54 | $0.66 |
| Counted toward the cap | $10.29 | $10.29 | **$2.76** |
| Stopped because | cap used up | cap used up | unreachable for 30 minutes |
| **Same command again, network back** | | | |
| Requests complete | | 183, the cap is still used up | **500**, $7.26 counted |
| **Network back after 20 minutes** | | | |
| Requests complete | | 183 | **500**, $7.17 counted |
| Failed lookups | | 522 | 28, of which 22 were free probes |

**Prevented in the repeated historical outage:** 514 of 515 failed request attempts, and all $7.55 of wrong reservations. The new client made 32 free probes while it waited. The new client completes a few requests fewer before the outage only because thread timing differs from run to run.

The recorded run confirms that the simulation is realistic: 515 failed lookups against 517, and a stop after 49 minutes against 48. The simulated hold is somewhat larger because the mix of waiting calls differs.

## 7. Limitations

- **Not tested against the real service.** TLS to OpenRouter and its real 429 replies are covered only by simulated replies. The first paid run should be small.
- **A retry after an uncertain failure can be charged twice.** There is no key that makes OpenRouter ignore a repeat. Each attempt has its own reservation, so a double charge is counted, but it is not prevented.
- **The cap relies on the reservation being high enough.** If a charge were larger than its reservation, the cap could be passed by the difference. In 2,285 recorded charges the largest was 48% of its reservation.
- **Held money needs a person.** Nothing compares it with the bill automatically.
- **Two processes on one ledger are not prevented.** Do not start a second copy of a run.
- **The stop for held money looks only at the current process.** Otherwise a run could never be resumed. The cap itself covers earlier holds.
- **A long rate limit without a stated wait is slow.** Each call makes 5 attempts and is then left for a later pass. No money is held.
- **Connection failures after the handshake are held**, even if no byte arrived, because the client cannot know.
- **`code.zip` is historical.** It contains the released client. `check.py --archives` and `freeze_agent check agent_manifest_v3_4` now report `models.py` as different, as intended. The v3.4 source is in `rebuilt/runs/candidate_v3_4/`.

## 8. Reproduce

From `rebuilt/`, without credentials:

```powershell
python -B -X utf8 -m agent.test_reliability
```

```powershell
python -B -X utf8 -m experiment.planted_faults reliability
```

```powershell
python -B -X utf8 -m experiment.outage_replay
```

The last takes about four minutes, needs the private ledgers, and writes only `rebuilt/runs/inference_reliability/outage_replay.json`.
