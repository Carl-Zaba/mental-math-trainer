"""Weak-types mode: Zetamac rules, but only the problem types you miss.

    ./drill weak                 # types picked from your last 7 active days
    ./drill weak S4 S2           # just these types
    ./drill weak --show          # print the picked types and why, then stop
    ./drill weak --days 14       # judge on a wider window

Same engine and rules as `./drill zetamac` (no Enter; the problem moves on
the moment the field equals the answer; a wrong entry sits until you fix it).
The difference is the problem mix. Each problem is drawn from one of the
A1-D4 types in the Zetamac Training Guide, and the types are chosen from
your log: the ones whose MISSES cost the most seconds per run, until they
cover ~75% of all the time your fixes cost (at most 8 types). Each type
appears in proportion to that cost, so the costliest one comes up most.
It is re-computed every time you start, so as a type gets fixed it drops out.

After each run, every miss is labelled with what went wrong where the shape
says so (dropped carry, forgotten borrow, ones digit) and the check that
catches it.

Logged to the zetamac CSVs with ops "weak:<types>", so it never counts as a
default run in `./drill progress`, the PB line or --history medians.
"""

import csv
import random
import statistics as st
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import zetamac as z

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from zetamac_progress import classify, TYPES   # noqa: E402  (one classifier)

OP_OF = {"A": "add", "S": "sub", "M": "mul", "D": "div"}
COVER = 0.75
MAX_TYPES = 8
MIN_SHARE = 0.06       # no picked type is so rare you never see it


# ---------------------------------------------------------------- analysis

def _default_sessions(days):
    """Sessions of full default runs in the last `days` active days."""
    runs = [r for r in csv.DictReader(open(z.RUNS_FILE))
            if r["ops"] == "add+sub+mul+div" and r["seconds"] == "120"
            and r["aborted"] == "0" and int(r["score"] or 0) > 0]
    active = sorted({r["ts"][:10] for r in runs})[-days:]
    return {r["session"] for r in runs if r["ts"][:10] in active}, active


def type_costs(days=7):
    """Per type: problems, first-try %, clean median, and the seconds per
    run its misses cost (fixed time minus the clean median for that type)."""
    sessions, active = _default_sessions(days)
    rows = [r for r in csv.DictReader(open(z.ATTEMPTS_FILE))
            if r["session"] in sessions and r["outcome"] in ("right", "fixed")]
    by = defaultdict(list)
    for r in rows:
        by[classify(r["prompt"])].append(r)
    n_runs = max(1, len(sessions))
    out = {}
    for k in TYPES:
        v = by.get(k, [])
        clean = [float(r["elapsed"]) for r in v if r["outcome"] == "right"]
        fixed = [float(r["elapsed"]) for r in v if r["outcome"] == "fixed"]
        cm = st.median(clean) if clean else 0.0
        out[k] = {
            "n": len(v),
            "first_try": 100 * len(clean) / len(v) if v else 0.0,
            "clean": cm,
            "cost": sum(max(0.0, t - cm) for t in fixed) / n_runs,
        }
    return out, len(sessions), active


def pick(costs):
    total = sum(c["cost"] for c in costs.values()) or 1.0
    ranked = sorted(costs, key=lambda k: -costs[k]["cost"])
    chosen, acc = [], 0.0
    for k in ranked:
        if costs[k]["cost"] <= 0 or len(chosen) >= MAX_TYPES:
            break
        chosen.append(k)
        acc += costs[k]["cost"]
        if acc / total >= COVER:
            break
    return chosen, total


def weights(chosen, costs):
    w = {k: max(costs[k]["cost"], 1e-9) for k in chosen}
    s = sum(w.values())
    w = {k: max(MIN_SHARE, v / s) for k, v in w.items()}
    s = sum(w.values())
    return {k: v / s for k, v in w.items()}


# ---------------------------------------------------------------- problems

def _has_by(prompt, by):
    """--by N: x / N for division, N as either factor for multiplication.
    Add/sub types are never filtered."""
    x, o, y = prompt.split()
    if o == "÷":
        return int(y) == by
    if o == "×":
        return by in (int(x), int(y))
    return True


def make_maker(share, by=None):
    types, ws = list(share), list(share.values())

    def maker(rng):
        k = rng.choices(types, ws)[0]
        op = OP_OF[k[0]]
        for _ in range(20000):         # rejection-sample zetamac's own ranges
            p = z.make_problem((op,), rng)
            if classify(p.prompt) == k and (by is None or _has_by(p.prompt, by)):
                return p
        return p
    return maker


# ---------------------------------------------------------------- coaching

def cue(prompt, answer, wrong):
    """One line naming the slip, when its shape identifies it."""
    if not wrong.isdigit():
        return ""
    x, o, y = prompt.split()
    x, y, a, w = int(x), int(y), int(answer), int(wrong)
    d = w - a
    if len(wrong) > len(answer):
        return "too many digits - size-check before typing"
    if o == "+":
        carry = x % 10 + y % 10 >= 10
        if d == -10 and carry:
            return f"dropped the carry: {x % 10} + {y % 10} carries"
        if d == 10 and not carry:
            return f"carried when nothing carries: {x % 10} + {y % 10} < 10"
    elif o == "-":
        borrow = x % 10 < y % 10
        if d == 10 and borrow:
            return f"forgot the borrow: {x % 10} < {y % 10}"
        if d == -10 and not borrow:
            return f"borrowed when you didn't need to: {x % 10} >= {y % 10}"
    elif o == "×" and w // 10 == a // 10:
        s, b = sorted((x, y))
        return f"ones digit: {s} × {b % 10} ends in {s * (b % 10) % 10}"
    elif o == "÷" and w // 10 == a // 10:
        c = [u for u in range(10) if u * y % 10 == x % 10]
        if len(c) == 1:
            return f"last-digit check: only {c[0]} × {y} ends in {x % 10}"
        if len(c) == 2:
            return f"last digit is {c[0]} or {c[1]} (× {y} must end in {x % 10})"
    return ""


def _type_report(game, costs):
    done = [r for r in game.results if r["outcome"] in ("right", "fixed")]
    if not done:
        return
    by = defaultdict(list)
    for r in done:
        by[classify(r["prompt"])].append(r)
    print(f"  {'type':<34}{'n':>3}{'1st-try':>9}{'usual':>7}")
    for k in sorted(by, key=lambda k: list(TYPES).index(k)):
        v = by[k]
        ft = 100 * sum(r["outcome"] == "right" for r in v) / len(v)
        print(f"  {k} {TYPES[k][0]:<31}{len(v):>3}{ft:>8.0f}%"
              f"{costs[k]['first_try']:>6.0f}%")
    cues = [(r, cue(r["prompt"], r["answer"], r["wrong_entries"][0]))
            for r in game.results if r["wrong_entries"]]
    cues = [(r, c) for r, c in cues if c]
    if cues:
        print("\n  What went wrong:")
        for r, c in cues:
            print(f"    {z._show(r['prompt'])} = {r['answer']:<5} "
                  f"typed {z.RED}{r['wrong_entries'][0]}{z.RESET}  {z.DIM}{c}{z.RESET}")
    print()


def _describe(chosen, share, costs, total, n_runs, active):
    span = f"{active[0]} to {active[-1]}" if active else "no runs"
    print(f"\n{z.BOLD}Weak types{z.RESET} {z.DIM}(from {n_runs} default runs, "
          f"{span}; misses cost {total:.0f}s per run){z.RESET}")
    print(f"  {'type':<34}{'example':>9}{'1st-try':>9}{'miss cost':>11}{'share':>7}")
    for k in chosen:
        c = costs[k]
        print(f"  {k} {TYPES[k][0]:<31}{TYPES[k][1]:>9}{c['first_try']:>8.0f}%"
              f"{c['cost']:>8.1f}s/run{100 * share[k]:>6.0f}%")


# ---------------------------------------------------------------- command

def cmd_weak(args):
    costs, n_runs, active = type_costs(args.days)
    total = sum(c["cost"] for c in costs.values())
    if args.types:
        bad = [t for t in args.types if t.upper() not in TYPES]
        if bad:
            sys.exit(f"unknown type {', '.join(bad)}. Types: {' '.join(TYPES)}")
        chosen = [t.upper() for t in args.types]
        share = {k: 1 / len(chosen) for k in chosen}
    else:
        chosen, total = pick(costs)
        if not chosen:
            sys.exit("No misses in the log window yet - run some default "
                     "zetamac runs first, or name types: ./drill weak S4 D3")
        share = weights(chosen, costs)
    _describe(chosen, share, costs, total, n_runs, active)
    if args.show:
        print()
        return

    from keyio import raw_available, read_key, read_enter, QUIT
    if not raw_available():
        sys.exit("Weak mode needs a real terminal. Run it from Terminal.")
    label = "weak:" + ",".join(chosen) + (f"/by{args.by}" if args.by else "")
    ops = tuple(op for op in z.OPS if any(OP_OF[k[0]] == op for k in chosen))
    maker = make_maker(share, args.by)
    rng = random.Random(args.seed)
    print(f"\n{z.DIM}{args.seconds}s, Zetamac rules. Settle the carry/borrow "
          f"before the first digit. Esc quits.{z.RESET}")
    if read_key(f"{z.DIM}Any key to start.{z.RESET}") is QUIT:
        return
    while True:
        prior = z._read_runs()
        game = z._play(ops, args.seconds, rng, maker)
        if not args.no_log:
            z._log(game, ops, args.seconds, label)
        z._report(game, ops, args.seconds, prior)
        _type_report(game, costs)
        time.sleep(1.0)
        if read_enter(f"{z.DIM}Enter for the next run · Esc to stop.{z.RESET}") is QUIT:
            return


def add_parser(sub):
    import argparse
    p = sub.add_parser(
        "weak",
        help="Zetamac rules, only the problem types you miss most",
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("types", nargs="*", metavar="TYPE",
                   help=f"pick types yourself: {' '.join(TYPES)}")
    p.add_argument("--days", type=int, default=7,
                   help="active days of default runs to judge on (default 7)")
    p.add_argument("--seconds", type=int, default=120,
                   help="run length (default 120)")
    p.add_argument("--show", action="store_true",
                   help="print the picked types and stop")
    p.add_argument("--by", type=int, default=None, metavar="N",
                   help="only problems divided by N (or multiplied by N), "
                        "e.g. ./drill weak D3 --by 6")
    p.add_argument("--no-log", action="store_true",
                   help="don't write this run to the zetamac logs")
    p.add_argument("--seed", type=int, default=None, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_weak)
    return p
