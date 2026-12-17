"""What a failed model call means for the money and for the run. See docs/rehabilitation/INFERENCE_RELIABILITY.md.

Three parts, used by models.Client: the limits, the classes of failure, and a circuit breaker that stops new requests while the service
cannot be reached. Nothing here decides that a request was free because it returned an error."""
import http.client
import json
import math
import os
from collections import deque
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

# Classes of failure. Only the first is known to have cost nothing because of where it happened.
NOT_SENT = 'not_sent'               # no connection, so no byte of the request left. The reservation is released
UNCERTAIN = 'uncertain'             # the connection broke, or no clear answer came. It may have run, so the reservation is held
PROVIDER = 'provider'               # 5xx, 408, or an error inside a 200. It may have run, so the reservation is held
RATE_LIMITED = 'rate_limited'       # 429
ACCOUNT = 'account'                 # 401 and 402: a bad key or no credit. The run stops
REFUSED = 'refused'                 # 400, 403, 404, 422: the same request would be refused again
BILLABLE = 'billable'               # the model answered but the answer is not usable. The charge stands

BROKEN = (NOT_SENT, UNCERTAIN, PROVIDER)        # what counts against the connection or the provider


@dataclass(frozen=True)
class Policy:
    """Every limit. Set INFERENCE_<NAME> in the environment to change one, for example INFERENCE_GIVE_UP_S=600. Times are in seconds."""
    tries: int = 5                  # requests sent for one call in one process
    uncertain_tries: int = 3        # of those, how many may end with a possible charge and no answer
    connect_tries: int = 8          # failed connections for one call before it is left for a later pass
    base_wait_s: float = 8          # first wait before a retry. It doubles each time
    max_wait_s: float = 120         # the longest such wait
    connect_timeout_s: float = 20
    answer_timeout_s: float = 150   # the slowest good answer in more than 4,000 calls took 101 s
    max_retry_after_s: float = 300  # if the provider asks for a longer wait, the run stops instead of asking too early
    open_after: int = 5             # failures in a row that open the breaker
    window: int = 20                # or a share of the last requests
    open_share: float = .5
    probe_wait_s: float = 5         # first wait before a probe. It doubles up to probe_max_s
    probe_max_s: float = 60
    give_up_s: float = 1800         # the run stops, resumable, when the breaker stayed open this long
    trials: int = 4                 # real requests that may fail while the breaker tries to close, before the run stops
    held_share: float = .2          # the run stops when possible charges without an answer pass this share of the cap
    refusals: int = 5               # 403 for this many requests in a row is taken as a problem with the key

    def __post_init__(self):
        for f in fields(self):
            x = getattr(self, f.name)
            if type(x) not in (int, float) or not math.isfinite(x) or x < 0 or f.type in (int, 'int') and (x != int(x) or x < 1):
                raise ValueError(f'{f.name} = {x!r} is not a valid limit')
        if not 0 < self.open_share <= 1:
            raise ValueError('open_share must be above 0 and at most 1')

    @classmethod
    def from_env(cls, env=None, **defaults):
        env = os.environ if env is None else env
        for f in fields(cls):
            raw = env.get('INFERENCE_' + f.name.upper())
            if raw is not None:
                try:
                    defaults[f.name] = int(raw) if f.type in (int, 'int') else float(raw)
                except ValueError:
                    raise ValueError(f'INFERENCE_{f.name.upper()} = {raw!r} is not a number') from None
        return cls(**defaults)


class NotSent(Exception):
    """The connection could not be made. Raised only before the first byte of a request."""


class Transport:
    """Two steps, so that the caller knows whether a request can have left: connect() first, then send() on what it returns."""
    def __init__(self, key, host='openrouter.ai', make=http.client.HTTPSConnection):
        self.key, self.host, self.make = key, host, make

    def connect(self, policy):
        """Look up the name, connect and agree on encryption. This sends no request and costs nothing."""
        conn = self.make(self.host, timeout=policy.connect_timeout_s)
        try:
            conn.connect()
            conn.sock.settimeout(policy.answer_timeout_s)
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            raise NotSent(type(e).__name__) from e
        except BaseException:
            conn.close()
            raise
        conn.auto_open = 0              # never reconnect on its own: that would send a request twice
        return Line(conn, self.key)


class Line:
    def __init__(self, conn, key):
        self.conn, self.key = conn, key

    def send(self, route, data):
        self.conn.request('POST', route, data, headers={'Authorization': 'Bearer ' + self.key(), 'Content-Type': 'application/json'})
        res = self.conn.getresponse()
        return res.status, res.read(), dict(res.getheaders())

    def close(self):
        self.conn.close()


def read_body(raw):
    """The reply as a dict, or None if it is not one."""
    try:
        out = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return out if isinstance(out, dict) else None


def classify(status, out):
    """The class of a reply, and whether it proves that the request did no billable work.
    A refusal proves that only if it is the service's own error message without any usage. A login page of a hotel network does not."""
    out = out or {}
    clean = bool(out.get('error')) and not out.get('usage') and not out.get('choices')
    if status == 200:
        return (PROVIDER, False) if out.get('error') else (None, False)
    if status == 429:
        return RATE_LIMITED, clean
    if status in (401, 402):
        return ACCOUNT, clean
    if status in (400, 403, 404, 422):
        return REFUSED, clean
    if status == 408 or status >= 500:
        return PROVIDER, False
    return UNCERTAIN, False


def asked_wait(headers, out, now=None):
    """How many seconds the provider asks to wait, or None. Retry-After is a number or a date. X-RateLimit-Reset is a time in milliseconds."""
    now = now or datetime.now(timezone.utc)
    error = (out or {}).get('error')
    meta = error.get('metadata') if isinstance(error, dict) else None
    inner = meta.get('headers') if isinstance(meta, dict) else None
    found = {str(k).lower(): str(v).strip() for part in (inner, headers) if isinstance(part, dict) for k, v in part.items()}
    waits = []
    if found.get('retry-after'):
        try:
            waits.append(float(found['retry-after']))
        except ValueError:
            try:
                when = parsedate_to_datetime(found['retry-after'])
                waits.append((when.replace(tzinfo=when.tzinfo or timezone.utc) - now).total_seconds())
            except (ValueError, TypeError):
                pass
    if not waits and found.get('x-ratelimit-reset'):
        try:
            x = float(found['x-ratelimit-reset'])
            waits.append((x / 1000 if x > 1e11 else x) - now.timestamp())
        except ValueError:
            pass
    return max(0.0, waits[0]) if waits and math.isfinite(waits[0]) else None


class Breaker:
    """closed: requests go out. open: none do. probing: one thread tries to connect, without sending anything. trial: one real request is out.
    It holds no lock. The client calls it with its own lock held."""
    def __init__(self, policy):
        self.p, self.state, self.row, self.last = policy, 'closed', 0, deque(maxlen=policy.window)
        self.since = self.next = self.wait = self.failed_trials = 0
        self.opened = self.probes = 0

    def _open(self, now):
        self.state, self.next = 'open', now + self.wait
        self.wait = min(self.wait * 2, self.p.probe_max_s)

    def failed(self, now, trial=False):
        """Returns True if this opened the breaker."""
        if trial:
            self.failed_trials += 1
            self._open(now)
        elif self.state == 'closed':                # late failures of requests that were already out change nothing
            self.row += 1
            self.last.append(True)
            if self.row >= self.p.open_after or len(self.last) == self.p.window and sum(self.last) >= self.p.open_share * self.p.window:
                self.since, self.wait, self.failed_trials, self.opened = now, self.p.probe_wait_s, 0, self.opened + 1
                self._open(now)
                return True
        return False

    def worked(self, trial=False):
        """Returns True if this closed the breaker."""
        if trial:
            self.state, self.row = 'closed', 0
            self.last.clear()
            return True
        if self.state == 'closed':
            self.row = 0
            self.last.append(False)
        return False

    def probed(self, ok, now):
        self.probes += 1
        if ok:
            self.state = 'trial'
        else:
            self._open(now)

    def unused(self, now):
        """The trial was not sent after all, for example because the cap was reached. Another call may take it at once."""
        if self.state == 'trial':
            self.state, self.next = 'open', now

    def exhausted(self, now):
        """Why the run should stop, or None."""
        if self.state != 'closed' and now - self.since >= self.p.give_up_s:
            return f'the service could not be reached for {self.p.give_up_s / 60:g} minutes'
        if self.failed_trials >= self.p.trials:
            return f'{self.p.trials} trial requests failed after the connection came back'
