"""Focus mode: the problem types costing you the most score, one at a time.

    ./drill focus                # pick for me, go
    ./drill focus --show         # print the ranking and stop
    ./drill focus --seconds 120  # longer blocks (default 60)
    ./drill focus sub            # start on your costliest subtraction type
    ./drill focus 2              # start on #2 in the ranking
    ./drill focus S4             # start on an exact type

Flip types between blocks with one key -- no codes to remember:

    Enter   next auto-picked type      r   this type again
    b       back to the previous type  1-4 that type in the ranking
    a s m d costliest add / sub / mul / div type

Nothing to choose. Each start re-ranks the A1-D4 types by how many seconds
per run they cost you above goal-50 pace, using your regular mixed runs
(`./drill zetamac`) from the last 7 active days -- the same "lost/run" number
`./drill progress` prints. A type that is slow AND common costs the most.

Each block is ONE type, isolated, under Zetamac rules. The next block's type
is drawn from the top few, weighted by cost, never the same type twice in a
row: the costliest type comes up most, but the others still get reps.

Rankings move only with mixed runs. Isolated blocks run faster than the same
type inside a mixed run (no switching), so counting them would make a type
look fixed before it is. Keep doing ordinary zetamac runs and the ranking
follows you. Blocks are logged as "focus:<type>", so they never count toward
the PB, `progress` or --history.
"""

import csv
import random
import statistics as st
import sys
import time
from collections import defaultdict
from pathlib import Path

import zetamac as z
import weak

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from zetamac_progress import classify, TYPES   # noqa: E402  (one classifier)

TOP = 4            # types in rotation
MIN_SHARE = 0.12   # every type in rotation gets at least this share


def ranking(days):
    """Per type from mixed runs: n, mean seconds (fixes included), and
    seconds per run above goal-50 pace -- the progress report's lost/run."""
    sessions, active = weak._default_sessions(days)
    rows = [r for r in csv.DictReader(open(z.ATTEMPTS_FILE))
            if r["session"] in sessions and r["outcome"] in ("right", "fixed")]
    by = defaultdict(list)
    for r in rows:
        by[classify(r["prompt"])].append(r)
    n_runs = max(1, len(sessions))
    out = {}
    for k in TYPES:
        v = by.get(k, [])
        t = [float(r["elapsed"]) for r in v]
        m = st.mean(t) if t else 0.0
        out[k] = {
            "n": len(v),
            "mean": m,
            "first_try": 100 * sum(r["outcome"] == "right" for r in v) / len(v) if v else 0.0,
            "lost": max(0.0, m - TYPES[k][3]) * len(v) / n_runs,
        }
    return out, len(sessions), active


def rotation(rank):
    top = [k for k in sorted(rank, key=lambda k: -rank[k]["lost"])
           if rank[k]["lost"] > 0][:TOP]
    s = sum(rank[k]["lost"] for k in top) or 1.0
    w = {k: max(MIN_SHARE, rank[k]["lost"] / s) for k in top}
    s = sum(w.values())
    return {k: v / s for k, v in w.items()}


def next_type(share, last, rng):
    pool = {k: v for k, v in share.items() if k != last} or share
    return rng.choices(list(pool), list(pool.values()))[0]


def order(share):
    """The rotation as numbered on screen: biggest share first."""
    return sorted(share, key=lambda k: -share[k])


OP_KEYS = {"a": "A", "s": "S", "m": "M", "d": "D",
           "add": "A", "sub": "S", "mul": "M", "mult": "M", "div": "D"}


def resolve(token, share, rank):
    """A type from a rank number, an exact code, or an op (letter or word).
    An op picks that op's costliest type: from the rotation if it has one
    there, otherwise from every type of that op. None if nothing matches."""
    t = token.strip().lower()
    ranked = order(share)
    if t.isdigit():
        i = int(t)
        return ranked[i - 1] if 1 <= i <= len(ranked) else None
    if t.upper() in TYPES:
        return t.upper()
    if t in OP_KEYS:
        letter = OP_KEYS[t]
        pool = [k for k in ranked if k[0] == letter] or \
               sorted((k for k in TYPES if k[0] == letter),
                      key=lambda k: -rank[k]["lost"])
        return pool[0] if pool else None
    return None


def _label(k):
    return f"{z.BOLD}{k} {TYPES[k][0]}{z.RESET}"


def choose(k, prev, auto, share, rank, read_key, QUIT):
    """Between blocks: Enter takes `auto`; other keys flip. Returns the
    type for the next block, or QUIT. Unknown keys are ignored, so stray
    digits typed as a block ends can't start a block by accident --
    except 1-4, which only ever pick a type, never start the clock."""
    back = f"b back ({prev}) · " if prev and prev != k else ""
    n = len(order(share))
    prompt = (f"{z.DIM}Enter: {z.RESET}{_label(auto)}{z.DIM}  ·  r again ({k}) · "
              f"{back}1-{n} pick · a/s/m/d op · Esc stop{z.RESET} ")
    while True:
        c = read_key(prompt)
        if c is QUIT:
            return QUIT
        if c in ("\r", "\n"):
            return auto
        if c == "r":
            return k
        if c == "b" and back:
            return prev
        pick = resolve(c, share, rank) if c not in ("r", "b") else None
        if pick:
            return pick
        prompt = f"{z.DIM}(Enter, r, {'b, ' if back else ''}1-{n}, a/s/m/d or Esc){z.RESET} "


def _describe(share, rank, n_runs, active):
    span = f"{active[0]} to {active[-1]}" if active else "no runs"
    print(f"\n{z.BOLD}Focus{z.RESET} {z.DIM}(ranked from {n_runs} mixed runs, "
          f"{span}){z.RESET}")
    print(f"     {'type':<34}{'example':>10}{'avg':>7}{'goal':>7}{'lost/run':>10}{'share':>7}")
    for i, k in enumerate(order(share), 1):
        r, (lab, ex, _, goal) = rank[k], TYPES[k]
        ex = ex.replace(" x ", " × ").replace(" / ", " ÷ ")
        print(f"  {z.DIM}{i}{z.RESET}  {k} {lab:<31}{z._show(f'{ex:>10}')}"
              f"{r['mean']:>6.1f}s{goal:>6.1f}s{r['lost']:>9.1f}s{100 * share[k]:>6.0f}%")


def _block_report(k, game, rank):
    done = [r for r in game.results if r["outcome"] in ("right", "fixed")]
    if not done:
        return
    t = [r["elapsed"] for r in done]
    ft = 100 * sum(r["outcome"] == "right" for r in done) / len(done)
    goal = TYPES[k][3]
    m = st.mean(t)
    col = z.GREEN if m <= goal else z.YELLOW if m < rank[k]["mean"] else z.RED
    print(f"  {k} {TYPES[k][0]}:  {col}{m:.1f}s avg{z.RESET} this block · "
          f"{rank[k]['mean']:.1f}s in mixed runs · goal {goal:.1f}s · "
          f"first-try {ft:.0f}%")
    cues = [(r, weak.cue(r["prompt"], r["answer"], r["wrong_entries"][0]))
            for r in game.results if r["wrong_entries"]]
    for r, c in cues:
        if c:
            print(f"    {z._show(r['prompt'])} = {r['answer']:<5} typed "
                  f"{z.RED}{r['wrong_entries'][0]}{z.RESET}  {z.DIM}{c}{z.RESET}")
    print()


def cmd_focus(args):
    rank, n_runs, active = ranking(args.days)
    share = rotation(rank)
    if not share:
        sys.exit("No mixed runs in the window yet - do a few `./drill zetamac` "
                 "runs first so there is something to rank.")
    _describe(share, rank, n_runs, active)
    if active and active[-1] < time.strftime("%Y-%m-%d", time.localtime(time.time() - 3 * 86400)):
        print(f"  {z.YELLOW}Last mixed run was {active[-1]} - the ranking may be "
              f"stale. A couple of `./drill zetamac` runs refresh it.{z.RESET}")
    if args.show:
        print()
        return

    from keyio import raw_available, read_key, read_enter, QUIT
    if not raw_available():
        sys.exit("Focus mode needs a real terminal. Run it from Terminal.")
    rng = random.Random(args.seed)
    k = None
    if args.type:
        k = resolve(args.type, share, rank)
        if not k:
            sys.exit(f"don't know '{args.type}'. Use a rank number, an op "
                     f"(add/sub/mul/div or a/s/m/d) or a type: {' '.join(TYPES)}")
    auto = k or next_type(share, None, rng)
    print(f"\n{z.DIM}{args.seconds}s blocks, one type each. Esc mid-block "
          f"quits.{z.RESET}")
    k = choose(auto, None, auto, share, rank, read_key, QUIT)
    if k is QUIT:
        return
    prev = None
    while True:
        op = weak.OP_OF[k[0]]
        game = z._play((op,), args.seconds, rng, weak.make_maker({k: 1.0}))
        if not args.no_log:
            z._log(game, (op,), args.seconds, f"focus:{k}")
        z._report(game, (op,), args.seconds, [])
        _block_report(k, game, rank)
        if game.aborted:
            return
        time.sleep(1.0)           # let trailing digits land, then flush
        nxt = choose(k, prev, next_type(share, k, rng), share, rank, read_key, QUIT)
        if nxt is QUIT:
            return
        if nxt != k:
            prev = k
        k = nxt


def add_parser(sub):
    import argparse
    p = sub.add_parser(
        "focus",
        help="auto-picked: your costliest problem types, one per block",
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("type", nargs="?", default=None, metavar="TYPE",
                   help="where to start: rank number (2), op (sub or s), "
                        "or exact type (S4). Default: auto-picked")
    p.add_argument("--days", type=int, default=7,
                   help="active days of mixed runs to rank on (default 7)")
    p.add_argument("--seconds", type=int, default=60,
                   help="block length (default 60)")
    p.add_argument("--show", action="store_true",
                   help="print the ranking and stop")
    p.add_argument("--no-log", action="store_true",
                   help="don't write blocks to the zetamac logs")
    p.add_argument("--seed", type=int, default=None, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_focus)
    return p
