#!/usr/bin/env python3
"""Mental math fact trainer.

Answers submit the instant you type the last digit - no Enter key.

Usage:
  python3 trainer.py                       # 2-minute session, default level
  python3 trainer.py drill --minutes 5
  python3 trainer.py drill --level automatic
  python3 trainer.py drill --decks multiplication subtraction division
  python3 trainer.py drill --minutes 0 --cards 50
  python3 trainer.py sprint                # 120s Zetamac-style scored run
  python3 trainer.py stats                 # mastery progress and trouble facts
  python3 trainer.py levels                # show the speed ladder
  python3 trainer.py reset                 # wipe saved progress

Because the answer submits as soon as it reaches full length, backspace can
fix an earlier digit but not the last one - the last keystroke commits.
Press Esc (or Ctrl+C) to quit. Progress is saved after every answer.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

from decks import DECKS, DEFAULT_DECKS, get_facts
from keyio import QUIT, raw_available, read_answer
from levels import DEFAULT_LEVEL, LEVELS, describe
from scheduler import (
    Progress,
    build_queue,
    next_gap,
    reinsert,
)

DEFAULT_DATA_FILE = Path(__file__).resolve().parent / "progress.json"

USE_COLOR = sys.stdout.isatty()
GREEN = "\033[32m" if USE_COLOR else ""
RED = "\033[31m" if USE_COLOR else ""
YELLOW = "\033[33m" if USE_COLOR else ""
DIM = "\033[2m" if USE_COLOR else ""
BOLD = "\033[1m" if USE_COLOR else ""
RESET = "\033[0m" if USE_COLOR else ""


def erase_lines(n):
    """Erase the previous n lines and leave the cursor where they began, so
    the next prompt draws in a fixed screen position."""
    for _ in range(n):
        sys.stdout.write("\x1b[1A\x1b[2K")
    sys.stdout.write("\r")
    sys.stdout.flush()


def settings_path(data_file):
    return Path(data_file).with_name("settings.json")


def load_level(data_file):
    """Last level explicitly chosen, so a bare `drill` keeps using it."""
    p = settings_path(data_file)
    if p.exists():
        try:
            saved = json.loads(p.read_text()).get("level")
            if saved in LEVELS:
                return saved
        except (ValueError, OSError):
            pass
    return DEFAULT_LEVEL


def save_level(data_file, level):
    p = settings_path(data_file)
    try:
        p.write_text(json.dumps({"level": level}, indent=1))
    except OSError:
        pass  # a read-only location should not break a drill


def resolve_threshold(args):
    """--threshold wins if given, then an explicit --level, then the level
    remembered from last time."""
    if args.level is not None:
        save_level(args.data_file, args.level)
        level = args.level
    else:
        level = load_level(args.data_file)
    if args.threshold is not None:
        return args.threshold, f"{args.threshold:.2f}s"
    return LEVELS[level], f"{LEVELS[level]:.2f}s ({level})"


def cmd_drill(args):
    facts = get_facts(args.decks)
    progress = Progress(args.data_file)
    threshold, label = resolve_threshold(args)
    queue, mastered_count = build_queue(facts, progress, maintenance_n=8)

    if not queue:
        print("Everything in these decks is mastered at this level. Try a "
              "faster --level, add --decks, or run `sprint`.")
        return

    if args.minutes > 0:
        cap = f"{args.minutes:g} min"
    elif args.cards > 0:
        cap = f"{args.cards} cards"
    else:
        cap = "until the queue empties"
    print(f"\nDrill: {', '.join(args.decks)}  |  threshold {label}, "
          f"retire after {args.streak} fast in a row  |  {cap}")
    print(f"{len(facts) - mastered_count} facts in the learning list, "
          f"{mastered_count} already mastered.")
    if raw_available() and not args.enter:
        print(f"{DIM}Answer submits on the last digit - no Enter. Backspace "
              f"fixes an earlier digit, Esc quits.{RESET}\n")
    else:
        print(f"{DIM}Line mode: type the answer and press Enter. "
              f"q quits.{RESET}\n")

    cards = 0
    n_correct = 0
    times = []          # (elapsed, fact) for every correct answer
    newly_mastered = []
    demoted = []
    missed = []         # facts answered wrong, in order, for the summary

    # Feedback modes: per-card results are deferred to the summary so the
    # drill itself feels like the real test. "errors" still flashes the
    # correction on a miss -- the recovery gaps assume the right answer has
    # been seen before the fact returns two cards later. "full" restores
    # the old per-card readout; "none" is completely silent.
    show_full = args.feedback == "full"
    show_errors = args.feedback in ("full", "errors")

    recovery = {}       # fact_id -> step in the post-error recovery sequence
    paused_total = 0.0  # error pauses, excluded from the session clock

    # Single-problem display: each answered card is erased before the next
    # prompt draws, so every problem appears in the same screen position and
    # nothing stays visible to look answers up from -- in particular, the
    # printed correction for a miss is gone before that fact returns two
    # cards later. --scroll keeps the old accumulating history.
    clear_mode = (raw_available() and not args.enter and not args.scroll
                  and sys.stdout.isatty())
    prev_lines = 0      # lines the previous card left on screen

    session_start = time.perf_counter()
    deadline = session_start + args.minutes * 60 if args.minutes > 0 else None

    while queue:
        # Check the clock before showing a card, never mid-answer, so the
        # session always ends on a completed problem.
        if deadline is not None and time.perf_counter() >= deadline:
            print(f"{DIM}  -- time --{RESET}")
            break
        if args.cards > 0 and cards >= args.cards:
            break
        fact = queue.pop(0)
        if clear_mode and prev_lines:
            erase_lines(prev_lines)
        typed, elapsed = read_answer(
            f"  {BOLD}{fact.prompt}{RESET} = ", fact.answer, raw=not args.enter
        )
        if typed is QUIT:
            break
        prev_lines = 1  # the prompt+answer line; feedback lines add below
        cards += 1
        correct = typed == fact.answer
        was_new, was_demoted = progress.record(
            fact.id, correct, elapsed, threshold, args.streak
        )
        progress.save()

        fast = correct and elapsed <= threshold

        if correct:
            n_correct += 1
            times.append((elapsed, fact))
            if was_new:
                newly_mastered.append(fact)
                recovery.pop(fact.id, None)
                if show_full:
                    print(f"  {GREEN}✓ {elapsed:.2f}s — mastered, retired "
                          f"from learning list{RESET}")
                    prev_lines += 1
            elif fast:
                if show_full:
                    streak = progress.stats(fact.id)["fast_streak"]
                    print(f"  {GREEN}✓ {elapsed:.2f}s{RESET} {DIM}(streak "
                          f"{streak}/{args.streak}){RESET}")
                    prev_lines += 1
                reinsert(queue, fact, next_gap(fact.id, True, True, recovery))
            else:
                if show_full:
                    note = " — back to learning list" if was_demoted else ""
                    print(f"  {YELLOW}✓ {elapsed:.2f}s — over "
                          f"{threshold:.2f}s, streak reset{note}{RESET}")
                    prev_lines += 1
                if was_demoted:
                    demoted.append(fact)
                reinsert(queue, fact, next_gap(fact.id, True, False, recovery))
        else:
            missed.append(fact)
            if show_errors:
                note = " — back to learning list" if was_demoted else ""
                print(f"  {RED}✗  {fact.prompt} = {fact.answer}{note}{RESET}")
                prev_lines += 1
            if was_demoted:
                demoted.append(fact)
            reinsert(queue, fact, next_gap(fact.id, False, False, recovery))
            # Hold the next prompt briefly so the correction actually lands
            # before attention moves on. Pauses do not eat the session clock.
            # Pointless without a visible correction, so "none" skips it.
            if show_errors and args.error_pause > 0:
                time.sleep(args.error_pause)
                paused_total += args.error_pause
                if deadline is not None:
                    deadline += args.error_pause

    session_len = time.perf_counter() - session_start - paused_total

    print(f"\n{BOLD}Session summary{RESET}")
    print(f"  Time           : {session_len / 60:.1f} min")
    print(f"  Cards answered : {cards}", end="")
    if session_len > 0 and cards:
        print(f"  ({cards / (session_len / 60):.0f}/min)")
    else:
        print()
    if cards:
        print(f"  Accuracy       : {n_correct}/{cards} ({100 * n_correct / cards:.0f}%)")
    if times:
        secs = [t for t, _ in times]
        under = sum(1 for t in secs if t <= threshold)
        print(f"  Avg time       : {sum(secs) / len(secs):.2f}s  "
              f"(fastest {min(secs):.2f}s, slowest {max(secs):.2f}s)")
        print(f"  Under {threshold:.2f}s     : {under}/{len(secs)} "
              f"({100 * under / len(secs):.0f}% of correct answers)")
    if missed:
        # Deduplicate but keep order; show corrections here since they were
        # not dwelt on (or not shown at all) during the run.
        seen_ids = set()
        uniq = [f for f in missed
                if not (f.id in seen_ids or seen_ids.add(f.id))]
        print(f"  {RED}Missed         : "
              f"{',  '.join(f'{f.prompt} = {f.answer}' for f in uniq)}{RESET}")
    # Worst time per fact, so one stubborn fact cannot fill every slot.
    # Answers are shown here (as on the Missed line) to read back after a run.
    worst = {}
    for t, f in times:
        if t > threshold and (f.id not in worst or t > worst[f.id][0]):
            worst[f.id] = (t, f)
    slow = sorted(worst.values(), key=lambda x: x[0], reverse=True)[:3]
    if slow:
        print(f"  {YELLOW}Slowest        : "
              f"{',  '.join(f'{f.prompt} = {f.answer} ({t:.1f}s)' for t, f in slow)}"
              f"{RESET}")
    if newly_mastered:
        print(f"  {GREEN}Newly mastered : "
              f"{', '.join(f.prompt for f in newly_mastered)}{RESET}")
    if demoted:
        print(f"  {YELLOW}Demoted        : "
              f"{', '.join(f.prompt for f in demoted)}{RESET}")
    total_mastered = sum(1 for f in facts if progress.is_mastered(f.id))
    print(f"  Mastered       : {total_mastered}/{len(facts)} in these decks\n")


def cmd_sprint(args):
    facts = get_facts(args.decks)
    progress = Progress(args.data_file)
    threshold, _ = resolve_threshold(args)

    print(f"\nSprint: {args.seconds}s, decks: {', '.join(args.decks)}")
    if raw_available() and not args.enter:
        print(f"{DIM}Answers submit on the last digit. A wrong answer "
              f"re-prompts until you get it (Zetamac rules). Esc quits.{RESET}")
    print(f"{DIM}Press Enter to start.{RESET}")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        return

    clear_mode = (raw_available() and not args.enter and not args.scroll
                  and sys.stdout.isatty())
    prev_lines = 0

    end_time = time.perf_counter() + args.seconds
    score = 0
    quit_early = False
    while not quit_early:
        remaining = end_time - time.perf_counter()
        if remaining <= 0:
            break
        fact = random.choice(facts)
        q_start = time.perf_counter()
        first_try = True
        solved = False
        while True:
            remaining = max(0.0, end_time - time.perf_counter())
            if clear_mode and prev_lines:
                erase_lines(prev_lines)
            typed, _ = read_answer(
                f"  [{remaining:4.0f}s] {BOLD}{fact.prompt}{RESET} = ",
                fact.answer,
                raw=not args.enter,
            )
            prev_lines = 1
            if typed is QUIT:
                quit_early = True
                break
            if typed == fact.answer:
                solved = True
                break
            first_try = False
        elapsed = time.perf_counter() - q_start
        # Sprint answers feed the same spaced-repetition stats as drills.
        progress.record(fact.id, solved and first_try, elapsed,
                        threshold, args.streak)
        progress.save()
        if solved and time.perf_counter() <= end_time:
            score += 1

    print(f"\n{BOLD}Sprint score: {score}{RESET} in {args.seconds}s", end="")
    if args.seconds != 120:
        print(f"  (≈ {score * 120 / args.seconds:.0f} at Zetamac's 120s)")
    else:
        print("  (Zetamac target: 50+)")
    print()


def cmd_stats(args):
    progress = Progress(args.data_file)
    print()
    all_facts = []
    for name, gen in DECKS.items():
        facts = gen()
        all_facts.extend(facts)
        seen = [f for f in facts if f.id in progress.data
                and progress.data[f.id]["attempts"] > 0]
        mastered = [f for f in facts if progress.is_mastered(f.id)]
        line = (f"  {name:<14} {len(mastered):>3}/{len(facts):<3} mastered, "
                f"{len(seen)} seen")
        avg = [progress.data[f.id]["avg_time"] for f in seen
               if progress.data[f.id]["avg_time"] is not None]
        if avg:
            line += f", avg {sum(avg) / len(avg):.2f}s"
        print(line)

    trouble = []
    for f in all_facts:
        s = progress.data.get(f.id)
        if not s or s["attempts"] == 0 or s["mastered"]:
            continue
        trouble.append((s["lapses"], s["avg_time"] or 0.0, f))
    trouble.sort(key=lambda t: (-t[0], -t[1]))
    if trouble:
        print(f"\n  {BOLD}Trouble facts (learning list){RESET}")
        for lapses, avg_t, f in trouble[:10]:
            print(f"    {f.prompt:<10} {lapses} wrong, avg {avg_t:.2f}s")
    print()


def cmd_levels(args):
    print(f"\n{BOLD}Speed ladder{RESET} (wall clock: reading the problem + "
          f"typing, no Enter)\n")
    print(describe())
    print(f"\n  Default is {DEFAULT_LEVEL} ({LEVELS[DEFAULT_LEVEL]:.1f}s). "
          f"Use --level NAME or --threshold SECONDS.\n")


def cmd_reset(args):
    path = Path(args.data_file)
    if not path.exists():
        print("No progress file to reset.")
        return
    try:
        confirm = input(f"Delete all progress in {path}? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return
    if confirm == "y":
        path.unlink()
        print("Progress reset.")
    else:
        print("Cancelled.")


def parse_decks(values):
    if "all" in values:
        return list(DECKS)
    for v in values:
        if v not in DECKS:
            sys.exit(f"Unknown deck '{v}'. Available: {', '.join(DECKS)}, all")
    return values


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command")

    def common(p, with_cards=False):
        p.add_argument("--decks", nargs="+", default=DEFAULT_DECKS,
                       help=f"decks to include: {', '.join(DECKS)}, or 'all'")
        p.add_argument("--level", choices=list(LEVELS), default=None,
                       help="speed level; remembered for next time "
                            f"(first-run default {DEFAULT_LEVEL})")
        p.add_argument("--threshold", type=float, default=None,
                       help="explicit threshold in seconds; overrides --level")
        p.add_argument("--streak", type=int, default=3,
                       help="fast answers in a row needed to retire a fact (default 3)")
        p.add_argument("--enter", action="store_true",
                       help="require Enter to submit (line mode)")
        p.add_argument("--data-file", default=str(DEFAULT_DATA_FILE),
                       help="progress file (default: progress.json next to this script)")
        p.add_argument("--error-pause", type=float, default=0.7,
                       help="seconds to hold after a wrong answer so the "
                            "correction registers; 0 disables (default 0.7)")
        p.add_argument("--feedback", choices=["errors", "full", "none"],
                       default="errors",
                       help="per-card output during a drill: 'errors' shows "
                            "only corrections on misses (default), 'full' is "
                            "the old per-card readout, 'none' is silent — "
                            "everything waits for the summary")
        p.add_argument("--scroll", action="store_true",
                       help="keep answered prompts on screen instead of the "
                            "default single-problem fixed-position display")
        if with_cards:
            p.add_argument("--minutes", type=float, default=2.0,
                           help="session length in minutes, 0 = no time cap "
                                "(default 2)")
            p.add_argument("--cards", type=int, default=0,
                           help="max cards this session, 0 = no card cap "
                                "(default 0). Whichever cap is hit first ends "
                                "the session.")

    p_drill = sub.add_parser("drill", help="spaced-repetition flashcard drill")
    common(p_drill, with_cards=True)
    p_drill.set_defaults(func=cmd_drill)

    p_sprint = sub.add_parser("sprint", help="timed scored run (Zetamac-style)")
    common(p_sprint)
    p_sprint.add_argument("--seconds", type=int, default=120,
                          help="sprint length in seconds (default 120)")
    p_sprint.set_defaults(func=cmd_sprint)

    p_stats = sub.add_parser("stats", help="show mastery progress")
    p_stats.add_argument("--data-file", default=str(DEFAULT_DATA_FILE))
    p_stats.set_defaults(func=cmd_stats)

    p_levels = sub.add_parser("levels", help="show the speed ladder")
    p_levels.set_defaults(func=cmd_levels)

    p_reset = sub.add_parser("reset", help="delete saved progress")
    p_reset.add_argument("--data-file", default=str(DEFAULT_DATA_FILE))
    p_reset.set_defaults(func=cmd_reset)

    return parser, p_drill


def main():
    parser, p_drill = build_parser()
    # Bare `python3 trainer.py [options]` means drill.
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("-"):
        if argv and argv[0] in ("-h", "--help"):
            parser.parse_args(argv)
            return
        args = p_drill.parse_args(argv)
        args.func = cmd_drill
    else:
        args = parser.parse_args(argv)

    if hasattr(args, "decks"):
        args.decks = parse_decks(args.decks)
    args.func(args)


if __name__ == "__main__":
    main()
