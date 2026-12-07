#!/usr/bin/env python3
"""Zetamac progress report: scores in 3-day blocks + per-problem-type times vs goal times.

    ./drill progress            # last 3 active days vs your next milestone
    ./drill progress --days 7   # wider window
    ./drill progress --all      # every logged run

Counts only full mixed 120s runs (quit runs and 0-score runs are excluded).
Times are the full cost of a problem, INCLUDING any fixes - that is what the clock charges.
"""
import argparse, csv, statistics as st
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "trainer"
RUNS, ATTEMPTS = HERE / "zetamac-runs.csv", HERE / "zetamac-attempts.csv"

# type: (label, example, baseline mean s on Nov 28-30 2026, goal-50 mean s)
TYPES = {
    "A1": ("add, no carry",               "41 + 35",  2.41, 1.5),
    "A2": ("add, carry",                  "27 + 24",  3.01, 1.9),
    "A3": ("add into 3 digits",           "82 + 53",  2.92, 1.8),
    "A4": ("add into 3 digits + carry",   "87 + 46",  4.81, 2.3),
    "S1": ("sub, no borrow",              "76 - 45",  2.73, 1.7),
    "S2": ("sub, borrow",                 "63 - 44",  4.27, 2.2),
    "S3": ("sub across 100",              "134 - 63", 4.91, 2.4),
    "S4": ("sub across 100 + borrow",     "151 - 83", 6.42, 2.8),
    "M1": ("table fact / x10",            "7 x 8",    1.58, 1.2),
    "M2": ("x2 x5 x11 by 2-digit",        "5 x 94",   4.25, 2.4),
    "M3": ("x3 x4 x6 x8 by 2-digit",      "6 x 73",   4.89, 2.8),
    "M4": ("x7 x9 x12 by 2-digit",        "7 x 97",   6.83, 3.2),
    "D1": ("table fact / div 10",         "72 / 6",   1.63, 1.2),
    "D2": ("div 2 5 11, 2-digit answer",  "475 / 5",  4.11, 2.4),
    "D3": ("div 3 4 6 7 8 9, 2-digit ans","666 / 9",  7.31, 3.3),
    "D4": ("div 12, 2-digit answer",      "816 / 12", 10.47, 3.8),
}
FREQ = {"A1": 7.8, "A2": 5.5, "A3": 7.6, "A4": 5.6, "S1": 7.5, "S2": 5.5, "S3": 7.1, "S4": 6.3,
        "M1": 4.8, "M2": 5.7, "M3": 7.4, "M4": 6.0, "D1": 5.1, "D2": 6.1, "D3": 10.1, "D4": 1.9}
MILESTONES = [30, 35, 40, 45, 50]


def classify(prompt):
    x, o, y = prompt.split(); x, y = int(x), int(y)
    if o == "+":
        return {(0, 0): "A1", (1, 0): "A2", (0, 1): "A3", (1, 1): "A4"}[(x % 10 + y % 10 >= 10, x + y >= 100)]
    if o in "-−":
        borrow, cross = x % 10 < y % 10, x >= 100 and x % 100 < y
        return ("S4" if borrow else "S3") if cross else ("S2" if borrow else "S1")
    if o in "×x*":
        s, b = sorted((x, y))
        if b <= 12 or s == 10: return "M1"
        return "M2" if s in (2, 5, 11) else "M3" if s in (3, 4, 6, 8) else "M4"
    q = x // y
    if q <= 12 or y == 10: return "D1"
    return "D2" if y in (2, 5, 11) else "D4" if y == 12 else "D3"


def sec_needed(score):
    # empirically score ~= 120/t - 0.9 (the last, unfinished problem eats time)
    return 120 / (score + 0.9)


def targets_for(score):
    """Per-type targets for a milestone: same fraction of the way from baseline to goal-50 for every type."""
    base = sum(FREQ[k] * TYPES[k][2] for k in TYPES) / 100
    goal = sum(FREQ[k] * TYPES[k][3] for k in TYPES) / 100
    f = max(0.0, min(1.0, (sec_needed(score) - goal) / (base - goal)))
    return {k: TYPES[k][3] + f * (TYPES[k][2] - TYPES[k][3]) for k in TYPES}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3, help="active days in the type window (default 3)")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    runs = [r for r in csv.DictReader(open(RUNS))
            if r["aborted"] == "0" and r["ops"] == "add+sub+mul+div" and r["seconds"] == "120" and int(r["score"]) > 0]
    days = sorted({r["ts"][:10] for r in runs})
    print("\nSCORES - 3-active-day blocks (full mixed runs only)")
    print(f"  {'block':25} {'runs':>4} {'avg':>5} {'med':>5} {'best':>5}")
    blocks = [days[i:i + 3] for i in range(0, len(days), 3)]
    for b in blocks:
        s = [int(r["score"]) for r in runs if r["ts"][:10] in b]
        print(f"  {b[0] + ' - ' + b[-1][5:]:25} {len(s):4} {st.mean(s):5.1f} {st.median(s):5.1f} {max(s):5}")
    cur = st.mean(int(r["score"]) for r in runs if r["ts"][:10] in blocks[-1])
    nxt = next((m for m in MILESTONES if m > cur), 50)
    print(f"\n  Current block average {cur:.1f}  ->  next milestone: AVERAGE {nxt}"
          f"  (needs ~{sec_needed(nxt):.2f}s per problem)")

    win = set(days) if a.all else set(days[-a.days:])
    keep = {r["session"] for r in runs if r["ts"][:10] in win}
    att = [x for x in csv.DictReader(open(ATTEMPTS))
           if x["session"] in keep and x["outcome"] in ("right", "fixed")]
    g = defaultdict(list)
    for x in att:
        g[classify(x["prompt"])].append(x)
    tgt = targets_for(nxt)
    allt = [float(x["elapsed"]) for x in att]
    print(f"\nPROBLEM TYPES - {'all days' if a.all else f'last {a.days} active days'}"
          f" ({len(att)} problems, {st.mean(allt):.2f}s avg, first-try {100*sum(x['outcome']=='right' for x in att)/len(att):.0f}%)")
    print(f"  {'':3} {'type':29} {'n':>4} {'avg':>6} {'1st-try':>7} {'target':>7} {'goal50':>7}  status   lost/run")
    lost = {}
    nruns = max(1, len(keep))
    for k, (lab, ex, base, g50) in TYPES.items():
        v = g.get(k, [])
        if not v:
            print(f"  {k:3} {lab:29} {0:4}"); continue
        e = [float(x["elapsed"]) for x in v]
        m = st.mean(e); ft = 100 * sum(x["outcome"] == "right" for x in v) / len(v)
        ok = "HIT" if m <= tgt[k] else "  -"
        lost[k] = max(0, m - g50) * len(v) / nruns
        print(f"  {k:3} {lab:29} {len(v):4} {m:6.2f} {ft:6.0f}% {tgt[k]:7.2f} {g50:7.2f}  {ok:6}  {lost[k]:6.1f}s")
    top = sorted(lost, key=lost.get, reverse=True)[:3]
    print("\n  Biggest gaps to goal-50 (seconds per run above goal pace):")
    for k in top:
        print(f"    {k}  {TYPES[k][0]:29} {lost[k]:5.1f}s/run   e.g. {TYPES[k][1]}")
    print("  -> train those first. Retest with this command every 3 active days.\n")


if __name__ == "__main__":
    main()
