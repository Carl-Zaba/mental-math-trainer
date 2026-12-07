"""Zetamac mode: arithmetic.zetamac.com's default game, in the terminal.

    ./drill zetamac                      # 120s, all four ops, default ranges
    ./drill zetamac --ops mul            # single-op warm-up (not a scored run)
    ./drill zetamac --history            # every run so far

After each run's report, Enter starts the next run (same settings);
Esc ends the session.

Why this exists alongside `sprint` (Day 21): `sprint` draws from the fact
decks — 7 x 8, 13 - 6 — so it measures recall of atoms. Zetamac's problems
are built ON the atoms: 12 x 59, 552 / 12, 149 - 96. That is where the
slow lanes and today's errors live, so a practice mode has to use the same
generator, or it is practising a different test.

Same rules as the site. VERIFIED 6 Nov 2026 line by line against the
site's own game code (arithmetic.zetamac.com/dist/app.js?v=2, saved from
Safari): identical ranges, op picked uniformly among those enabled, the
2-12 factor always shown first, sub = (a+b) - a, div = (a*b) / a, and an
answer is accepted the moment the field equals it:
  * Ranges: add (2-100) + (2-100); sub is addition reversed;
    mul (2-12) x (2-100); div is multiplication reversed.
  * No Enter, no auto-submit. The problem advances the instant the typed
    text EQUALS the answer. A wrong answer just sits there until you
    backspace it — exactly like the site, including the cost.
  * The clock is hard: the run ends at 0 even mid-problem.

What it adds over the site: it remembers what you typed. Every wrong entry
is kept (that is how `2460` for 12 x 25 gets caught — the site throws it
away), with the time each problem took and the one on screen when time ran
out. Logged to zetamac-attempts.csv and zetamac-runs.csv, NOT attempts.csv:
these are one-off problems, not deck facts, and must not touch progress.json
or the per-fact history.
"""

import csv
import math
import random
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ATTEMPTS_FILE = HERE / "zetamac-attempts.csv"
RUNS_FILE = HERE / "zetamac-runs.csv"

OPS = ("add", "sub", "mul", "div")
SYMBOL = {"add": "+", "sub": "-", "mul": "×", "div": "÷"}

ATTEMPT_FIELDS = ["ts", "session", "ops", "seconds", "n", "op", "prompt",
                  "answer", "outcome", "elapsed", "wrong_entries", "t_left"]
RUN_FIELDS = ["ts", "session", "ops", "seconds", "score", "sec_per_problem",
              "fixed", "unfinished", "aborted"]

USE_COLOR = sys.stdout.isatty()
BOLD = "\033[1m" if USE_COLOR else ""
DIM = "\033[2m" if USE_COLOR else ""
RED = "\033[31m" if USE_COLOR else ""
GREEN = "\033[32m" if USE_COLOR else ""
RESET = "\033[0m" if USE_COLOR else ""
YELLOW = "\033[33m" if USE_COLOR else ""
BLUE = "\033[34m" if USE_COLOR else ""
# One colour per operator, so the sign registers before you read it:
# + green (gain), - red (loss), × blue, ÷ yellow (the one most often
# misread as +, so it gets the loudest colour).
OP_COLOR = {"+": GREEN, "-": RED, "×": BLUE, "÷": YELLOW}


def _show(prompt, after=""):
    """Prompt as drawn on screen, each operator sign in its own bold colour.
    Display only; logs keep the plain prompt. `after` restores any style
    the surrounding text was in (e.g. BOLD in the live problem line)."""
    return " ".join(f"{BOLD}{OP_COLOR[t]}{t}{RESET}{after}" if t in OP_COLOR
                    else t for t in prompt.split(" "))


# ---------------------------------------------------------------- problems

class Problem:
    __slots__ = ("op", "prompt", "answer")

    def __init__(self, op, prompt, answer):
        self.op, self.prompt, self.answer = op, prompt, str(answer)


def make_problem(ops, rng):
    """One problem from zetamac's default ranges.

    Reversed ops are built from their forward op, as the site does: a
    subtraction is a sum minus one addend, a division is a product divided
    by the 2-12 factor. Answers are therefore always whole and positive.
    """
    op = rng.choice(ops)
    if op in ("add", "sub"):
        a, b = rng.randint(2, 100), rng.randint(2, 100)
        if op == "add":
            return Problem(op, f"{a} + {b}", a + b)
        return Problem(op, f"{a + b} - {a}", b)
    a, b = rng.randint(2, 12), rng.randint(2, 100)
    if op == "mul":
        return Problem(op, f"{a} × {b}", a * b)
    return Problem(op, f"{a * b} ÷ {a}", b)


# ---------------------------------------------------------------- game core
#
# Pure state machine, no terminal: feed it keys and timestamps. Kept apart
# from the I/O so it can be tested without a TTY.

class Game:
    def __init__(self, ops, seconds, rng, start, maker=None):
        self.ops, self.seconds, self.rng = ops, seconds, rng
        # maker(rng) -> Problem overrides the default generator (`weak` mode).
        self.maker = maker
        self.end = start + seconds
        self.score = 0
        self.results = []          # one dict per problem, in order
        self.over = False
        self.aborted = False
        self._next(start)

    def _next(self, now):
        self.problem = (self.maker(self.rng) if self.maker
                        else make_problem(self.ops, self.rng))
        self.q_start = now
        self.buf = ""
        self.wrong = []            # wrong entries typed on this problem

    def _close(self, now, outcome):
        self.results.append({
            "n": len(self.results) + 1,
            "op": self.problem.op,
            "prompt": self.problem.prompt,
            "answer": self.problem.answer,
            "outcome": outcome,
            "elapsed": now - self.q_start,
            "wrong_entries": list(self.wrong),
            "t_left": max(0.0, self.end - now),
        })

    def left(self, now):
        return max(0.0, self.end - now)

    def tick(self, now):
        """Call whenever time passes. Ends the run at 0, mid-problem or not."""
        if not self.over and now >= self.end:
            self._close(self.end, "unfinished")
            self.over = True

    def key(self, ch, now):
        self.tick(now)
        if self.over:
            return
        if ch == "quit":
            self._close(now, "abandoned")
            self.over = self.aborted = True
            return
        if ch == "backspace":
            self.buf = self.buf[:-1]
            return
        if not ch.isdigit():
            return
        self.buf += ch
        ans = self.problem.answer
        if self.buf == ans:
            self._close(now, "fixed" if self.wrong else "right")
            self.score += 1
            self._next(now)
            return
        # A wrong entry is any buffer at least as long as the answer that is
        # not the answer. Typing on past that point (511 -> 5118) extends the
        # same entry rather than counting a new one; backspacing below the
        # answer's length and coming back up starts a new one.
        if len(self.buf) >= len(ans):
            if self.wrong and self.buf.startswith(self.wrong[-1]) \
                    and self._extending:
                self.wrong[-1] = self.buf
            else:
                self.wrong.append(self.buf)
            self._extending = True
        else:
            self._extending = False

    _extending = False


# ---------------------------------------------------------------- terminal

def _frame(game, now, cols, rows):
    """The whole screen as a list of `rows` strings, in the normal terminal
    font (zoom with Cmd+ to make it bigger).

    Top corners: seconds left and score, dim, as on the site (whole seconds,
    so nothing flickers in the corner of your eye). Dead centre: the problem
    and the answer you are typing, with a dim _ caret. The line is centred
    on the problem plus a 4-digit answer slot, so it doesn't slide sideways
    as you type, and only changes position when the problem changes."""
    cols, rows = max(cols, 20), max(rows, 3)    # some terminals report 0x0
    secs = str(math.ceil(game.left(now)))
    score = f"Score: {game.score}"
    gap = max(1, cols - 4 - len(secs) - len(score))
    screen = [""] * rows
    if rows > 2:
        screen[0] = f"  {DIM}{secs}{RESET}{' ' * gap}{DIM}{score}{RESET}"
    prompt = game.problem.prompt
    pad = max(0, (cols - (len(prompt) + 3 + 4)) // 2)
    screen[rows // 2] = (" " * pad + f"{BOLD}{_show(prompt, BOLD)} = "
                         f"{game.buf}{RESET}{DIM}_{RESET}")
    return screen


def _play(ops, seconds, rng, maker=None):
    """Run one game in the terminal. Returns the finished Game."""
    import os
    import termios
    from keyio import (BACKSPACE, CTRL_C, CTRL_D, ESCAPE, _Cbreak,
                       _drain_escape, _peek_pending)

    last = {"frame": None, "size": None}

    def draw(game, now):
        size = os.get_terminal_size(sys.stdout.fileno()) \
            if sys.stdout.isatty() else shutil.get_terminal_size((80, 24))
        if size != last["size"]:
            sys.stdout.write("\033[2J")        # resized: wipe stale cells
            last["size"], last["frame"] = size, None
        frame = _frame(game, now, size.columns, size.lines)
        if frame == last["frame"]:
            return
        out = []
        prev = last["frame"]
        for i, line in enumerate(frame):
            if prev is None or len(prev) != len(frame) or prev[i] != line:
                out.append(f"\033[{i + 1};1H{line}\033[K")
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        last["frame"] = frame

    # Full screen for the run itself: alternate screen buffer (so the
    # terminal's scrollback is untouched and the report prints where you
    # left off), cursor hidden.
    sys.stdout.write("\033[?1049h\033[?25l\033[2J")
    sys.stdout.flush()
    try:
        return _play_loop(ops, seconds, rng, draw, os, termios, BACKSPACE,
                          CTRL_C, CTRL_D, ESCAPE, _Cbreak, _drain_escape,
                          _peek_pending, maker)
    finally:
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()


def _play_loop(ops, seconds, rng, draw, os, termios, BACKSPACE, CTRL_C,
               CTRL_D, ESCAPE, _Cbreak, _drain_escape, _peek_pending,
               maker=None):
    with _Cbreak() as term:
        fd = term.fd
        termios.tcflush(fd, termios.TCIFLUSH)
        game = Game(ops, seconds, rng, time.perf_counter(), maker)
        while not game.over:
            now = time.perf_counter()
            game.tick(now)
            if game.over:
                break
            draw(game, now)
            # Redraw every 10 ms so the hundredths digit moves smoothly; a
            # keypress wakes it immediately, so input is never delayed.
            if not _peek_pending(fd, min(0.01, game.left(now) + 0.002)):
                continue
            try:
                data = os.read(fd, 1)
            except OSError:
                data = b""
            now = time.perf_counter()
            if data == b"":
                game.key("quit", now)
                break
            ch = data.decode("latin-1")
            if ch == ESCAPE:
                if _peek_pending(fd):        # arrow key: swallow, not a quit
                    _drain_escape(fd)
                    continue
                game.key("quit", now)
            elif ch in (CTRL_C, CTRL_D):
                game.key("quit", now)
            elif ch in BACKSPACE:
                game.key("backspace", now)
            else:
                game.key(ch, now)
    return game


# ---------------------------------------------------------------- logging

def _append(path, fields, rows):
    try:
        new = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            if new:
                w.writeheader()
            w.writerows(rows)
    except OSError as exc:
        print(f"warning: could not write {path.name} ({exc})", file=sys.stderr)


def _log(game, ops, seconds, label=None):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    session = time.strftime("%Y%m%dT%H%M%S")
    # `label` marks non-standard runs (e.g. "weak:D3,S4") so they can never
    # be mistaken for a default run by progress, history or the PB line.
    opstr = label or "+".join(ops)
    _append(ATTEMPTS_FILE, ATTEMPT_FIELDS, [{
        "ts": ts, "session": session, "ops": opstr, "seconds": seconds,
        "n": r["n"], "op": r["op"], "prompt": r["prompt"],
        "answer": r["answer"], "outcome": r["outcome"],
        "elapsed": round(r["elapsed"], 3),
        "wrong_entries": "|".join(r["wrong_entries"]),
        "t_left": round(r["t_left"], 1),
    } for r in game.results])
    _append(RUNS_FILE, RUN_FIELDS, [{
        "ts": ts, "session": session, "ops": opstr, "seconds": seconds,
        "score": game.score,
        "sec_per_problem": round(seconds / game.score, 2) if game.score else "",
        "fixed": sum(r["outcome"] == "fixed" for r in game.results),
        "unfinished": next((r["prompt"] for r in game.results
                            if r["outcome"] == "unfinished"), ""),
        "aborted": int(game.aborted),
    }])


def _read_runs():
    if not RUNS_FILE.exists():
        return []
    with RUNS_FILE.open(newline="") as fh:
        return list(csv.DictReader(fh))


def _is_default(ops, seconds):
    return set(ops) == set(OPS) and int(seconds) == 120


# ---------------------------------------------------------------- report

def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 0.0
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _report(game, ops, seconds, prior_runs):
    done = [r for r in game.results if r["outcome"] in ("right", "fixed")]
    print(f"\n{BOLD}Score: {game.score}{RESET}  in {seconds}s  "
          f"({'+'.join(ops)})", end="")
    if game.score:
        print(f"   {seconds / game.score:.1f} s/problem", end="")
    if game.aborted:
        print(f"   {DIM}(quit early — not a full run){RESET}", end="")
    print()

    if _is_default(ops, seconds) and not game.aborted:
        best = [int(r["score"]) for r in prior_runs
                if _is_default(r["ops"].split("+"), r["seconds"])
                and r["aborted"] == "0"]
        if best:
            pb = max(best)
            tag = (f"{GREEN}new app PB{RESET}" if game.score > pb
                   else f"app PB {pb}")
            print(f"{DIM}  {tag} · last runs: "
                  f"{', '.join(str(s) for s in best[-5:])}{RESET}")

    if done:
        print(f"\n  {'op':<5}{'solved':>7}{'median':>9}")
        for op in ops:
            ts = [r["elapsed"] for r in done if r["op"] == op]
            if ts:
                print(f"  {_show(SYMBOL[op])}    {len(ts):>7}{_median(ts):>8.1f}s")

        slow = sorted(done, key=lambda r: -r["elapsed"])[:5]
        print(f"\n  Slowest:")
        for r in slow:
            print(f"    {_show(r['prompt'])} = {r['answer']:<6} {r['elapsed']:5.1f}s")

    wrongs = [r for r in game.results if r["wrong_entries"]]
    if wrongs:
        print(f"\n  Typed wrong:")
        for r in wrongs:
            entries = ", ".join(r["wrong_entries"])
            # The size check: more digits than the answer is wrong on sight.
            # On Day 21 both misses (5118, 2460) were partial products glued
            # side by side, and both would have failed it.
            big = any(len(e) > len(r["answer"]) for e in r["wrong_entries"])
            note = f"  {DIM}← too many digits{RESET}" if big else ""
            print(f"    {_show(r['prompt'])} = {r['answer']:<6} "
                  f"you typed {RED}{entries}{RESET}{note}")

    stuck = [r for r in game.results if r["outcome"] == "unfinished"]
    if stuck and stuck[0]["elapsed"] >= 3:
        r = stuck[0]
        print(f"\n  On screen at 0: {_show(r['prompt'])} = {r['answer']} "
              f"({r['elapsed']:.0f}s in)")
    print()


def show_history():
    runs = _read_runs()
    if not runs:
        print("No zetamac runs logged yet.")
        return
    print(f"\n  {'date':<17}{'ops':<17}{'score':>6}{'s/prob':>8}")
    for r in runs:
        flag = "  (quit)" if r["aborted"] == "1" else ""
        print(f"  {r['ts'][:16]:<17}{r['ops']:<17}{r['score']:>6}"
              f"{r['sec_per_problem']:>8}{flag}")
    full = [int(r["score"]) for r in runs
            if _is_default(r["ops"].split("+"), r["seconds"])
            and r["aborted"] == "0"]
    if full:
        print(f"\n  Default runs: {len(full)} · best {max(full)} · "
              f"median {_median(full):.0f}")
    print()


# ---------------------------------------------------------------- command

def cmd_zetamac(args):
    if args.history:
        show_history()
        return
    from keyio import raw_available, read_key, read_enter, QUIT
    if not raw_available():
        sys.exit("Zetamac mode needs a real terminal (it reads keys as you "
                 "type). Run it from Terminal, not a piped or IDE console.")
    ops = tuple(op for op in OPS if op in set(args.ops))
    rng = random.Random(args.seed)

    print(f"\n{BOLD}Zetamac{RESET}: {args.seconds}s, "
          f"{', '.join(SYMBOL[o] for o in ops)}, default ranges")
    if not _is_default(ops, args.seconds):
        print(f"{DIM}Not default settings — a warm-up, not a scored run.{RESET}")
    print(f"{DIM}Type the answer; it moves on the moment it's right. "
          f"Backspace fixes. Esc quits.{RESET}")
    if read_key(f"{DIM}Any key to start.{RESET}") is QUIT:
        return

    # Back-to-back runs: after each report, Enter starts the next run with
    # the same settings; Esc (or Ctrl+C) ends the session.
    while True:
        prior = _read_runs()       # re-read so the PB line counts the last run
        game = _play(ops, args.seconds, rng)
        if not args.no_log:
            _log(game, ops, args.seconds)
        _report(game, ops, args.seconds, prior)
        # Keys still being typed when the clock hit 0 must not launch the
        # next run: wait a beat, then read_key flushes anything buffered.
        time.sleep(1.0)
        # Only Enter starts the next run; stray digits typed after the
        # buzzer are ignored. Answers never need Enter, so it can't misfire.
        if read_enter(f"{DIM}Enter for the next run · Esc to stop.{RESET}") is QUIT:
            return


def add_parser(sub):
    p = sub.add_parser("zetamac",
                       help="zetamac's real problems and rules, logged")
    p.add_argument("--ops", nargs="+", choices=OPS, default=list(OPS),
                   help="operations to include (default: all four). "
                        "One op = warm-up, e.g. --ops mul")
    p.add_argument("--seconds", type=int, default=120,
                   help="run length (default 120)")
    p.add_argument("--history", action="store_true",
                   help="list every logged zetamac run and stop")
    p.add_argument("--no-log", action="store_true",
                   help="don't write this run to the zetamac logs")
    p.add_argument("--seed", type=int, default=None, help=__import__("argparse").SUPPRESS)
    p.set_defaults(func=cmd_zetamac)
    return p


