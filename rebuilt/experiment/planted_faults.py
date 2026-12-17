"""Do the tests notice a real defect? Each fault below is planted in a temporary copy of the code, and the named suite has to fail.
Run from code/: python -B -X utf8 -m experiment.planted_faults [group ...]      groups: reliability, proofs, policy, pipeline

No network and no key. The working copy is never changed."""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
SUITES = dict(reliability=['-m', 'agent.test_reliability'],
              proofs=['-m', 'unittest', 'optimizer.test_adversarial.AtScale'],          # only the large problems with outside references
              policy=['-m', 'unittest', 'optimizer.test_optimizer', 'optimizer.test_adversarial'],
              pipeline=['-m', 'agent.test_allocate'])
M, R = 'agent/models.py', 'agent/reliability.py'
S, O, A, L = 'optimizer/search.py', 'optimizer/solve.py', 'optimizer/adapter.py', 'agent/allocate.py'

# group, what goes wrong, file, text to replace, replacement
FAULTS = [
    ('reliability', 'a failed lookup keeps its money', M, "        self.opening.pop(tag, None)\n        self.flying.pop(tag, None)\n", "        self.flying.pop(tag, None)\n"),
    ('reliability', 'a used connection reconnects by itself', R, "        conn.auto_open = 0 ", "        conn.auto_open = 1 "),
    ('reliability', 'a lost answer counts as free', M, "row, start, kind = dict(base, state='failed', status='failed', cost=reserve, cost_basis='reserved')", "row, start, kind = dict(base, state='rejected', status=400, cost=0, cost_basis='none')"),
    ('reliability', 'the breaker never opens', R, "if self.row >= self.p.open_after or len(self.last) == self.p.window", "if False and len(self.last) == self.p.window"),
    ('reliability', 'requests go out while the breaker is open', M, "while not self.halted and b.state != 'closed':", "while False:"),
    ('reliability', 'a waiting request goes out after the breaker opened', M, "while not self.halted and (trial or self.breaker.state == 'closed'):", "while not self.halted:"),
    ('reliability', 'money set aside is not counted against the cap', M, "return self.spent() + sum(self.opening.values())", "return self.spent()"),
    ('reliability', 'the wait the provider asks for is ignored', M, "self.next[model] = max(self.next.get(model, 0), time.monotonic() + seconds)", "pass"),
    ('reliability', 'uncertain requests are repeated without a limit', M, "if sent >= p.tries or unsure >= p.uncertain_tries:", "if sent >= 50:"),
    ('reliability', 'a bad key does not stop the run', M, "        if kind == rel.ACCOUNT:\n", "        if False:\n"),
    ('reliability', 'two threads buy the same answer', M, "while tag in self.busy: ", "while False: "),
    ('reliability', 'any refusal counts as free', R, "clean = bool(out.get('error')) and not out.get('usage') and not out.get('choices')", "clean = True"),
    ('reliability', 'the reservation is not on disk before sending', M, "self._save(dict(base, at=_now(), state='reserved'", "self._note(dict(base, at=_now(), state='reserved'"),
    ('reliability', 'a restart forgets open reservations', M, "        for x in read_ledger(self.ledger, repair=True):\n", "        for x in [x for x in read_ledger(self.ledger, repair=True) if x.get('state') != 'reserved']:\n"),

    ('proofs', 'a stopped search forgets the node it was examining', S, "pending = [*unfinished, *(bound", "pending = [*(bound"),
    ('proofs', 'a stopped search forgets its open branches', S, "*(bound for _, bound in stack)]", "]"),
    ('proofs', 'a stopped search claims to be finished', S, "return Search(best, best_score, upper, str(exc))", "return Search(best, best_score, best_score, 'exhausted')"),
    ('proofs', 'some corners are never tried', S, "min(n, len(equal) + len(loose)) + 1)", "min(n, len(equal) + len(loose)))"),

    ('policy', 'the default takes the smallest plan', O, 'problem.sizing == "max_outcomes":', 'False:'),
    ('policy', 'volume comes before the unit cost', 'optimizer/program.py', "(-spending / outcomes, outcomes, -spending,", "(outcomes, -spending / outcomes, -spending,"),
    ('policy', 'the size always counts as proven', O, "sizing_policy(problem, bool(settled and primary.complete and choice is not None))", "sizing_policy(problem, True)"),
    ('policy', 'money is released without a proof', O, 'if status == "optimal" and not ambiguous else {}', 'if result else {}'),
    ('policy', 'equal plans are not looked for', O, "    model.last = -1\n", "    model.last = 1\n"),
    ('policy', 'the smallest plan is not shown', O, 'if least_status == "complete":', 'if False:'),
    ('policy', 'a result may pass for permission to spend', O, 'AUTHORITY = "recommendation_only"', 'AUTHORITY = "approved"'),

    ('pipeline', 'the historical solver steps in', L, "        return held('unsupported', str(e), settings, rules)", "        from .plan import solve as old\n        return old(r, opts, read['rules'])"),
    ('pipeline', 'the option is ignored', 'main.py', "**({'exact': exact} if exact else {})", "**{}"),
    ('pipeline', 'the review uses the other solver', 'main.py', "or {})) if exact else solve", "or {})) if False else solve"),
    ('pipeline', 'an unproven plan looks finished', L, "if status not in ('optimal', 'no_supported_spend'):", "if False:"),
    ('pipeline', 'the last check is skipped', 'main.py', "exact.confirm(row, plan['decision'], r['budget_usd']) if exact else []", "[]"),
    ('pipeline', 'the row is not compared with the decision', L, "wrong = [] if cents == dict(decision.cents) else ['the booking is not the verified plan']", "wrong = []"),
    ('pipeline', 'the last check does not verify the limits', L, "    if not check.feasible:\n", "    if False:\n"),
    ('pipeline', 'the last check ignores the objective', L, "elif check.value(decision.problem.objective) != decision.value:", "elif False:"),
    ('pipeline', 'a wrong row still leaves', 'main.py', "        gap('final check', '; '.join(wrong))\n        row = output.row(", "        gap('final check', '; '.join(wrong))\n        output.row("),
    ('pipeline', 'a failed verification does not block the run', L, "    if defect:\n", "    if False:\n"),
    ('pipeline', 'an exact run replaces the published files', 'main.py', "    full = everything and not exact ", "    full = everything "),
    ('pipeline', 'runs with other settings share a folder', 'main.py', "    if before != chosen and (", "    if False and ("),
    ('pipeline', 'recovery changes the solver of a run', 'recover.py', "    if meta.get('optimizer', 'historical') != 'historical' or (home / 'settings.json').exists():\n", "    if False:\n"),
    ('pipeline', 'the competition prompts change', 'main.py', "guide = (writer.GUIDE + exact.guide,) if exact else ()", "guide = (writer.GUIDE + (exact.guide if exact else ' '),)"),
    ('pipeline', 'equal plans are not reported', L, "status='tied' if other else 'ok'", "status='ok'"),
    ('pipeline', 'an unsettled audit counts as zero failures', A, 'numerator = None if audit["pending"] else', 'numerator = (0, 0) if audit["pending"] else'),
    ('pipeline', 'an ad cap gets lost', A, 'if kind in ("shared_cap", "ad_cap", "market_cap"):', 'if kind in ("shared_cap", "market_cap"):'),
    ('pipeline', 'a signed remaining capacity is ignored', A, '            if units is not None and not q["pending"] and q["count"]:\n', '            if False:\n'),
    ('pipeline', 'the creative check is ignored', A, 'status = "rejected" if "fails" in verdicts else', 'status = "approved" if "fails" in verdicts else'),
    ('pipeline', 'an indivisible booking is divided', A, '            if "whole_only" in mode:\n', '            if False:\n'),
]


def plant(fault):
    """True if the suite fails with the fault in place."""
    group, name, file, old, new = fault
    with tempfile.TemporaryDirectory() as d:
        home = Path(d) / 'code'
        for part in ('agent', 'evaluation', 'optimizer', 'research', 'experiment'):
            if (CODE / part).is_dir():
                shutil.copytree(CODE / part, home / part, ignore=lambda folder, names: [n for n in names if not n.endswith(('.py', '.md', 'media_catalog.json')) or n == 'evaluation.md'])
        for part in ('main.py', 'recover.py'):
            shutil.copy(CODE / part, home)
        text = (home / file).read_text(encoding='utf-8')
        if text.count(old) != 1:
            raise SystemExit(f'the fault "{name}" no longer fits {file}')
        (home / file).write_text(text.replace(old, new), encoding='utf-8')
        env = {k: v for k, v in os.environ.items() if k not in ('OPENROUTER_API_KEY', 'OPENROUTER_CREDENTIAL_FILE')}
        env.setdefault('AGENT_DATASET', str(CODE.parent / 'dataset'))
        try:
            return subprocess.run([sys.executable, '-B', '-X', 'utf8', *SUITES[group]], cwd=home, env=env, capture_output=True, timeout=300).returncode != 0
        except subprocess.TimeoutExpired:
            return True             # hanging is noticed too


def main():
    chosen = [f for f in FAULTS if len(sys.argv) < 2 or f[0] in sys.argv[1:]]
    for group in dict.fromkeys(f[0] for f in chosen):       # a suite that fails anyway would seem to catch everything
        p = subprocess.run([sys.executable, '-B', '-X', 'utf8', *SUITES[group]], cwd=CODE, capture_output=True, timeout=600)
        if p.returncode:
            raise SystemExit(f'the {group} suite fails without any fault: {p.stderr[-500:].decode(errors="replace")}')
    with ThreadPoolExecutor(2) as pool:
        caught = list(pool.map(plant, chosen))
    for f, hit in zip(chosen, caught):
        print('caught' if hit else 'MISSED', f[0], '-', f[1])
    print(sum(caught), 'of', len(caught), 'planted faults caught')
    return int(not all(caught))


if __name__ == '__main__':
    sys.exit(main())
