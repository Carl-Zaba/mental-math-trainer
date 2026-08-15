#!/usr/bin/env python3
"""Mental math fact trainer.

Answers submit the instant you type the last digit - no Enter key.

Usage:
  python3 trainer.py                       # 2-minute session, default level
  python3 trainer.py drill --minutes 5
  python3 trainer.py drill --level automatic
  python3 trainer.py drill --decks multiplication subtraction division
  python3 trainer.py drill --minutes 0 --cards 50
  python3 trainer.py drill --cutoff 3          # card is taken away after 3s
  python3 trainer.py sprint                # 120s Zetamac-style scored run
  python3 trainer.py stats                 # mastery progress and trouble facts
  python3 trainer.py history               # slowest facts, orientation gaps, trends
  python3 trainer.py levels                # show the speed ladder
  python3 trainer.py reset                 # wipe saved progress

Because the answer submits as soon as it reaches full length, backspace can
fix an earlier digit but not the last one - the last keystroke commits.
Press Esc (or Ctrl+C) to quit. Progress is saved after every answer.
"""

import argparse
import csv
import json
import random
import re
import sys
import time
from pathlib import Path

from decks import DECKS, DEFAULT_DECKS, get_facts
from keyio import (
    PHRASE_CHARS,
    QUIT,
    TIMEOUT,
    chars_for,
    raw_available,
    read_answer,
)
from levels import DEFAULT_LEVEL, LEVELS, describe
from scheduler import (
    DAY_SECONDS,
    REVIEW_MAX_DAYS,
    REVIEW_START_DAYS,
    AttemptLog,
    Progress,
    build_queue,
    required_streak,
    schedule_next,
)

DEFAULT_DATA_FILE = Path(__file__).resolve().parent / "progress.json"
DEFAULT_LOG_FILE = Path(__file__).resolve().parent / "attempts.csv"

# How long a correction stays on screen after a miss. This is re-encoding
# time, not dead time: the pause is excluded from the session clock, so a
# generous hold costs nothing but wall clock. 0.7s was too short to actually
# read "12 x 7 = 84" and have it land.
DEFAULT_ERROR_PAUSE = 1.6
# Each further miss of the SAME fact in one session holds longer. A fact
# missed three times is not being read at all at the current duration --
# 12x7 -> 86 survived three corrections in one session -- so give it more
# time rather than the same ineffective flash again.
DEFAULT_REPEAT_HOLD = 1.6
MAX_ERROR_PAUSE = 6.0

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


def load_settings(data_file):
    p = settings_path(data_file)
    if p.exists():
        try:
            data = json.loads(p.read_text())
            if isinstance(data, dict):
                return data
        except (ValueError, OSError):
            pass
    return {}


# Set False by --once: this run reads settings but writes none of them.
# Added Day 12. Remembering flags is right for the daily drill (retyping
# --decks every session means it silently stops happening) but wrong for a
# one-off — `--decks halves` for a single warm-up quietly replaced the daily
# mix, so the next bare `drill` was halves only and the tables stopped coming
# up at all. A sticky default needs an explicit way to not stick.
_PERSIST = True


def save_settings(data_file, **kw):
    """Merge into settings.json rather than overwrite it — level and cutoff
    are set by different flags on different runs, and writing one must not
    silently forget the other."""
    if not _PERSIST:
        return
    p = settings_path(data_file)
    data = load_settings(data_file)
    data.update(kw)
    try:
        p.write_text(json.dumps(data, indent=1))
    except OSError:
        pass  # a read-only location should not break a drill


def load_level(data_file):
    """Last level explicitly chosen, so a bare `drill` keeps using it."""
    saved = load_settings(data_file).get("level")
    return saved if saved in LEVELS else DEFAULT_LEVEL


def save_level(data_file, level):
    save_settings(data_file, level=level)


def _remembered(args, key, default):
    """A setting that persists in settings.json once given explicitly."""
    val = getattr(args, key)
    if val is None:
        saved = load_settings(args.data_file).get(key)
        return default if saved is None else saved
    save_settings(args.data_file, **{key: val})
    return val


def resolve_decks(args):
    """Deck list, remembered between runs like --level.

    Without this, adding a deck to the daily mix means retyping the whole
    --decks list every session, which in practice means it silently stops
    happening.
    """
    if args.decks is None:
        saved = load_settings(args.data_file).get("decks")
        decks = saved if saved else list(DEFAULT_DECKS)
        return [d for d in decks if d in DECKS] or list(DEFAULT_DECKS)
    decks = parse_decks(args.decks)
    save_settings(args.data_file, decks=decks)
    return decks


def resolve_pause(args):
    """(base_hold, repeat_multiplier) — both remembered between runs."""
    return (_remembered(args, "error_pause", DEFAULT_ERROR_PAUSE),
            _remembered(args, "repeat_hold", DEFAULT_REPEAT_HOLD))


def hold_for(base, mult, misses):
    """How long to hold the correction for a fact missed `misses` times
    already this session. Capped, because past a few seconds a longer stare
    is not doing more encoding — it is just stalling the drill."""
    if base <= 0:
        return 0.0
    return min(base * (mult ** max(0, misses)), MAX_ERROR_PAUSE)


MAX_RETYPE_REPS = 3
# Phrase reps are capped lower than answer reps because they cost ~4x the
# keystrokes. The escalation ladder exists to give a stubborn fact more
# encoding, not to turn a third miss into a typing drill.
MAX_PHRASE_REPS = 2

# Spellings that mean the same operator. Prompts only ever use the ASCII
# forms today, but normalising both directions means a prompt written with
# "×" would not silently become impossible to type back.
_PHRASE_SUBS = str.maketrans({
    "×": "x", "*": "x", "X": "x", "÷": "/", "−": "-", "–": "-",
})

# A prompt that is "number operator number" and nothing else. Matching the
# shape rather than testing for letters is deliberate: "4 x 8" contains an
# "x", so a letters-mean-prose test would have excluded the multiplication
# deck — the one deck this whole feature exists for. Caught in testing, which
# is the only reason it is not a seventh entry in the standing-lesson list.
_EQUATION_PROMPT = re.compile(r"^\s*\d+\s*[x*+\-/×÷]\s*\d+\s*$")


def normalize_phrase(s):
    """Compare equations by content, ignoring spacing and operator spelling.

    "4x8=32", "4 x 8 = 32" and "4*8=32" are the same rehearsal, so all three
    pass. Strictness here would buy nothing: the string is on screen already,
    this is a copy task, and the only thing a rejected space teaches is
    irritation.
    """
    return "".join(s.translate(_PHRASE_SUBS).lower().split())


def phrase_for(fact):
    """The full equation to type back — "4 x 8 = 32" — or None if the fact
    has no equation form.

    Multiplication facts are stored verbally, not numerically: bilinguals
    retrieve times tables in the language they learned them in, which is the
    signature of recalling a *phrase*, not computing a quantity. So the unit
    that has to be installed is the whole chant, and retyping only "32"
    rehearses its tail while leaving the cue attached to nothing. That is
    Carl's argument on Day 16 and it is a better one than the answer-only
    retype it replaces.

    `halves` and `doubles` prompt in words ("half of 36"), where the phrase
    would be "halfof36=18" — a spelling exercise, not an arithmetic chunk.
    Those keep the answer-only retype. The test is mechanical (the prompt has
    to be number-operator-number) so a future word-prompt deck gets the right
    behaviour without an edit here.

    Known weaker case, worth revisiting rather than pre-solving: subtraction.
    Nobody chanted subtraction tables, and fluent subtraction usually runs
    through the addition complement (13 - 5 via 8 + 5 = 13) rather than a
    stored phrase, so "13 - 5 = 8" is not reinforcing an existing chant the
    way the tables one is. It still buys the pause and the full-cue encoding,
    which is most of the value. If it comes to feel like busywork, the change
    to try is requiring the complement on a subtraction miss — not dropping
    the phrase.
    """
    if not _EQUATION_PROMPT.match(fact.prompt):
        return None
    return f"{fact.prompt} = {fact.answer}"


def accepted_phrases(fact, phrase):
    """Normalised strings that count as a correct copy.

    Includes the entry spelling as well as the written one, so the halves-style
    answer/entry split (18.5 is typed "185", see Fact.typed) does not quietly
    become a second thing to get wrong. Only the written form is ever shown,
    because the written form is what has to be learned — but a rehearsal is
    not worth failing over a period.
    """
    forms = {normalize_phrase(phrase)}
    if fact.typed != fact.answer:
        forms.add(normalize_phrase(f"{fact.prompt} = {fact.typed}"))
    return forms


def force_retype(fact, reps, raw, phrase=True):
    """After a miss, make the correction be TYPED, not merely displayed.

    Carl's request, Day 15. It replaces the passive hold — a 1.6s sleep with
    the correction on screen — which assumed that *seeing* the answer re-encodes
    it. Typing is production rather than recognition: it cannot be no-opped by
    looking away, and it rehearses the same motor path the next attempt has to
    produce. The answer stays visible on the line above, so this is deliberately
    a copy task and not a second test.

    Day 16 widens it from the answer to the whole equation — see `phrase_for`
    for why the chant is the unit. `phrase=False` (`--no-retype-phrase`) keeps
    the Day 15 answer-only behaviour, and word-prompt decks fall back to it
    automatically.

    Copying is exactly why this is **never written to attempts.csv**. The answer
    is on screen, so every one of these would be a guaranteed hit, and logging
    them would inflate accuracy, drag `avg_time` toward typing speed, and feed
    the mastery criterion reps that contain no retrieval. Days 11-14 were four
    consecutive measurement bugs; a training feature that quietly writes to the
    measurement is precisely where the fifth would come from.

    One thing the code cannot enforce: the auditory encoding is the inner
    speech, not the keystrokes. Say it out loud while typing it. The typing is
    here to force the pause and make the rep verifiable.

    Returns (ok, seconds, lines_printed). ok=False means the user asked to quit.
    """
    target = phrase_for(fact) if phrase else None
    spent, lines = 0.0, 0
    if target is not None:
        forms = accepted_phrases(fact, target)
        reps = min(reps, MAX_PHRASE_REPS)
    for _ in range(max(1, reps)):
        while True:
            if target is None:
                typed, el = read_answer(
                    f"  {DIM}type it:{RESET} {fact.prompt} = ", fact.typed,
                    raw=raw, allowed=chars_for(fact.typed), cutoff=None,
                )
            else:
                # expected=None: no auto-submit, because several spellings are
                # acceptable and none of them owns the submitting length.
                typed, el = read_answer(
                    f"  {DIM}type the whole thing:{RESET} ", None,
                    raw=raw, allowed=PHRASE_CHARS, cutoff=None,
                )
            spent += el
            lines += 1
            if typed is QUIT:
                return False, spent, lines
            if typed is TIMEOUT:      # no cutoff is passed, so this is defensive
                continue
            if target is None:
                if typed == fact.typed:
                    break
            elif normalize_phrase(typed) in forms:
                break
            else:
                # Say what is wanted rather than re-prompting in silence: a
                # bare re-prompt leaves it ambiguous whether the maths or the
                # typing was rejected.
                print(f"  {DIM}not quite — the whole equation: "
                      f"{target}{RESET}")
                lines += 1
    return True, spent, lines


def resolve_cutoff(args):
    """Per-card deadline in seconds, or None.

    Remembered like the level, so a bare `drill` keeps whatever was last set.
    `--cutoff 0` turns it off and remembers that too. Line mode (--enter)
    cannot interrupt a blocking read, so the cutoff is silently inactive
    there rather than pretending to be enforced.
    """
    if args.cutoff is None:
        cutoff = load_settings(args.data_file).get("cutoff")
    else:
        cutoff = args.cutoff or None
        save_settings(args.data_file, cutoff=cutoff)
    if not cutoff or (args.enter or not raw_available()):
        return None
    return float(cutoff)


def resolve_deck_cutoffs(args):
    """Per-deck cutoff overrides, remembered like everything else.

    Added Day 12, because one global number cannot serve two decks at
    different stages of learning. Measured on the same 3.0s setting:

        multiplication + subtraction   1 timeout in 122   (0.8%)
        halves                        16 timeouts in 28   (57%)

    The target is ~8% out-of-time (HANDOFF §11). Mult/sub are near-mastered
    and 3.0s is right for them. Halves are four days old, and 3.0s was not
    bounding retrieval there — it was preventing it. A fact you are still
    learning is legitimately slower to retrieve than one you have retired,
    and a cutoff calibrated on retired facts will strangle a new deck every
    time it is introduced.

    Kept as an explicit number per deck rather than a formula over fact
    maturity: the cutoff has to stay a thing you can reason about and ratchet
    by hand, which was the whole point of setting it at 3.0 rather than 2.0.
    """
    saved = dict(load_settings(args.data_file).get("cutoff_by_deck") or {})
    for name, secs in getattr(args, "cutoff_deck", None) or []:
        if name not in DECKS:
            sys.exit(f"unknown deck: {name} (have: {', '.join(DECKS)})")
        secs = float(secs)
        if secs > 0:
            saved[name] = secs
        else:
            saved.pop(name, None)  # 0 = fall back to the global cutoff
        save_settings(args.data_file, cutoff_by_deck=saved)
    return {k: float(v) for k, v in saved.items() if k in DECKS}


def current_level(args):
    """Level name in force, for the attempt log. --threshold has no level
    name of its own, so it is recorded as the raw number."""
    if args.threshold is not None:
        return f"custom:{args.threshold:g}"
    return args.level if args.level is not None else load_level(args.data_file)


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
    args.decks = resolve_decks(args)
    facts = get_facts(args.decks)
    progress = Progress(args.data_file)
    threshold, label = resolve_threshold(args)
    cutoff = resolve_cutoff(args)
    # Resolved unconditionally: --cutoff-deck must still be *recorded* on a run
    # that cannot enforce it (line mode, or --cutoff 0), or setting it from a
    # --enter session would silently do nothing.
    deck_cutoffs = resolve_deck_cutoffs(args)

    def cutoff_for(fact):
        return deck_cutoffs.get(fact.deck, cutoff)

    error_pause, repeat_hold = resolve_pause(args)
    retype_phrase = _remembered(args, "retype_phrase", True)
    attempts = AttemptLog(args.log_file, "drill", current_level(args),
                          enabled=not args.no_log, cutoff=cutoff)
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
    cut = f"  |  cutoff {cutoff:.2f}s" if cutoff else ""
    if cutoff and deck_cutoffs:
        # Keyed off the facts actually in play, not the --decks names: a
        # diagnostic slice like halvesdigits carries deck="halves", and the
        # header must report the cutoff that will really be enforced.
        in_play = {f.deck for f in facts}
        shown = [f"{d} {s:.2g}s" for d, s in sorted(deck_cutoffs.items())
                 if d in in_play]
        if shown:
            cut += f" ({', '.join(shown)})"
    print(f"\nDrill: {', '.join(args.decks)}  |  threshold {label}, "
          f"retire after {args.streak} fast in a row  |  {cap}{cut}")
    print(f"{len(facts) - mastered_count} facts in the learning list, "
          f"{mastered_count} already mastered.")
    if raw_available() and not args.enter:
        print(f"{DIM}Answer submits on the last digit - no Enter. Backspace "
              f"fixes an earlier digit, Esc quits.{RESET}")
    else:
        print(f"{DIM}Line mode: type the answer and press Enter. "
              f"q quits.{RESET}")
    # The retype is the one prompt in the drill that does need Enter, and it
    # is also the one the user has not seen before. Say so once, up front,
    # rather than leaving them holding a finished equation wondering why
    # nothing happened.
    if args.retype and retype_phrase and any(phrase_for(f) for f in facts):
        print(f"{DIM}On a miss, type the whole equation back - "
              f"'4 x 8 = 32', then Enter. Spaces optional.{RESET}")
    print()

    cards = 0
    n_correct = 0
    times = []          # (elapsed, fact) for every correct answer
    newly_mastered = []
    demoted = []
    missed = []         # facts answered wrong, in order, for the summary
    timed_out_facts = []  # cutoff expired: not retrieved, but not "wrong"

    # Feedback modes: per-card results are deferred to the summary so the
    # drill itself feels like the real test. "errors" still flashes the
    # correction on a miss -- the recovery gaps assume the right answer has
    # been seen before the fact returns two cards later. "full" restores
    # the old per-card readout; "none" is completely silent.
    show_full = args.feedback == "full"
    show_errors = args.feedback in ("full", "errors")

    recovery = {}       # fact_id -> step in the post-error recovery sequence
    miss_count = {}     # fact_id -> misses so far this session, for the hold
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
            f"  {BOLD}{fact.prompt}{RESET} = ", fact.typed, raw=not args.enter,
            allowed=chars_for(fact.typed), cutoff=cutoff_for(fact),
        )
        if typed is QUIT:
            break
        prev_lines = 1  # the prompt+answer line; feedback lines add below
        cards += 1
        timed_out = typed is TIMEOUT
        correct = (not timed_out) and typed == fact.typed
        was_new, was_demoted = progress.record(
            fact.id, correct, elapsed, threshold, args.streak, timeout=timed_out
        )
        progress.save()
        attempts.append(fact, correct, elapsed, threshold,
                        "" if timed_out else typed, timeout=timed_out,
                        cutoff=cutoff_for(fact))

        fast = correct and elapsed <= threshold
        # Misses of this fact BEFORE this one, in this session — the hold
        # grows with each repeat.
        prior_misses = miss_count.get(fact.id, 0)
        if timed_out or not correct:
            miss_count[fact.id] = prior_misses + 1

        if timed_out:
            timed_out_facts.append(fact)
            # A cutoff is only worth having if the answer lands immediately
            # after it: the whole mechanism is retrieval-failure followed by
            # the correct answer, which is what re-encodes the fact. Denying
            # the answer would just be denial.
            if show_errors:
                note = " — back to learning list" if was_demoted else ""
                print(f"  {YELLOW}⏱  {fact.prompt} = {fact.answer}{note}{RESET}")
                prev_lines += 1
            if was_demoted:
                demoted.append(fact)
            schedule_next(queue, fact, False, False, recovery)
            if show_errors and args.retype:
                ok, spent, lines = force_retype(
                    fact, 1 + min(prior_misses, MAX_RETYPE_REPS - 1),
                    not args.enter, phrase=retype_phrase)
                prev_lines += lines
                paused_total += spent
                if deadline is not None:
                    deadline += spent
                if not ok:
                    break
            else:
                held = hold_for(error_pause, repeat_hold, prior_misses)
                if show_errors and held > 0:
                    time.sleep(held)
                    paused_total += held
                    if deadline is not None:
                        deadline += held
        elif correct:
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
                    st = progress.stats(fact.id)
                    # Show the bar this fact actually has to clear, not the
                    # global default: a repeat offender needs a longer clean
                    # streak (Day 13), and a progress display that under-reports
                    # the target is the same class of bug as the old criterion.
                    need = required_streak(st, args.streak)
                    extra = f" {DIM}+{need - args.streak} lapse{RESET}" if need > args.streak else ""
                    print(f"  {GREEN}✓ {elapsed:.2f}s{RESET} {DIM}(streak "
                          f"{st['fast_streak']}/{need}){RESET}{extra}")
                    prev_lines += 1
                schedule_next(queue, fact, True, True, recovery)
            else:
                if show_full:
                    note = " — back to learning list" if was_demoted else ""
                    print(f"  {YELLOW}✓ {elapsed:.2f}s — over "
                          f"{threshold:.2f}s, streak reset{note}{RESET}")
                    prev_lines += 1
                if was_demoted:
                    demoted.append(fact)
                schedule_next(queue, fact, True, False, recovery)
        else:
            missed.append(fact)
            if show_errors:
                note = " — back to learning list" if was_demoted else ""
                print(f"  {RED}✗  {fact.prompt} = {fact.answer}{note}{RESET}")
                prev_lines += 1
            if was_demoted:
                demoted.append(fact)
            schedule_next(queue, fact, False, False, recovery)
            # Make the correction land before attention moves on. Typing it
            # (Day 15) is the default; the passive hold below is the fallback
            # when --no-retype is set. Repeats of the same fact in one session
            # escalate — one extra rep per miss, capped — which is the same
            # intent the escalating hold had (Day 11: 12x7 -> 86 survived three
            # corrections in one sitting). Neither eats the session clock.
            # Pointless without a visible correction, so "none" skips both.
            if show_errors and args.retype:
                ok, spent, lines = force_retype(
                    fact, 1 + min(prior_misses, MAX_RETYPE_REPS - 1),
                    not args.enter, phrase=retype_phrase)
                prev_lines += lines
                paused_total += spent
                if deadline is not None:
                    deadline += spent
                if not ok:
                    break
            else:
                held = hold_for(error_pause, repeat_hold, prior_misses)
                if show_errors and held > 0:
                    time.sleep(held)
                    paused_total += held
                    if deadline is not None:
                        deadline += held

    # Corrections — the old sleep and the Day 15 retype alike — are not
    # problem-solving time, so they come off the clock. Floor at 0: the
    # subtraction can overshoot in line mode, and a negative session length
    # printed in a summary is exactly the kind of number this project has
    # learned not to let past.
    session_len = max(0.0, time.perf_counter() - session_start - paused_total)

    print(f"\n{BOLD}Session summary{RESET}")
    print(f"  Time           : {session_len / 60:.1f} min")
    print(f"  Cards answered : {cards}", end="")
    if session_len > 0 and cards:
        print(f"  ({cards / (session_len / 60):.0f}/min)")
    else:
        print()
    if cards:
        print(f"  Accuracy       : {n_correct}/{cards} ({100 * n_correct / cards:.0f}%)")
    if cutoff:
        n_to = len(timed_out_facts)
        # Report the cutoffs actually enforced, not the global one: with
        # per-deck overrides the session no longer has a single number, and
        # a summary that says "inside 3.00s" about cards judged at 4.50s is
        # an instrument lying about its own setting.
        enforced = sorted({cutoff_for(f) for f in facts if cutoff_for(f)})
        secs = " / ".join(f"{c:.2f}s" for c in enforced)
        print(f"  Out of time    : {n_to}/{cards} ({100 * n_to / cards:.0f}%)"
              f"  {DIM}no answer inside {secs}{RESET}")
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
    if timed_out_facts:
        seen_ids = set()
        uniq = [f for f in timed_out_facts
                if not (f.id in seen_ids or seen_ids.add(f.id))]
        print(f"  {YELLOW}Ran out        : "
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
    args.decks = resolve_decks(args)
    facts = get_facts(args.decks)
    progress = Progress(args.data_file)
    threshold, _ = resolve_threshold(args)
    attempts = AttemptLog(args.log_file, "sprint", current_level(args),
                          enabled=not args.no_log)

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
                fact.typed,
                raw=not args.enter,
                allowed=chars_for(fact.typed),
            )
            prev_lines = 1
            if typed is QUIT:
                quit_early = True
                break
            if typed == fact.typed:
                solved = True
                break
            first_try = False
        elapsed = time.perf_counter() - q_start
        # Sprint answers feed the same spaced-repetition stats as drills.
        progress.record(fact.id, solved and first_try, elapsed,
                        threshold, args.streak)
        progress.save()
        attempts.append(fact, solved and first_try, elapsed, threshold,
                        typed if typed is not QUIT else "")
        if solved and time.perf_counter() <= end_time:
            score += 1

    print(f"\n{BOLD}Sprint score: {score}{RESET} in {args.seconds}s", end="")
    if args.seconds != 120:
        print(f"  (≈ {score * 120 / args.seconds:.0f} at Zetamac's 120s)")
    else:
        print("  (Zetamac target: 50+)")
    print()


def cmd_audit(args):
    """Test every MASTERED fact once, cold, and report what actually held.

    Added Day 14, because "202 mastered" turned out to be a claim about the
    past. 48% of those facts had not been tested in 8+ days: the pool is 260
    facts and a 15-minute session sees ~30 distinct ones, so each comes round
    about every 8.7 days. Mastery is therefore an assertion inherited from
    whenever the fact last came up, not a statement about today.

    This is MEASUREMENT, and it is built to not behave like training:

    * **No scheduler.** Facts come in random order, once each. `build_queue`
      deliberately front-loads weak material — correct for drilling, fatal for
      an audit, which needs an unbiased sample of the whole pool.
    * **No corrections, no recovery reps.** Seeing the answer teaches the fact,
      and a fact taught mid-audit is no longer being measured.
    * **No writes to progress.json.** The instrument must not move the thing it
      measures, and a session quit halfway through would otherwise leave a
      partial demotion. Failures are reported, then applied by a separate
      deliberate `--apply` pass that takes a backup first.
    * **Three-way outcome, not two.** The cutoff sits above the speed bar so
      "slow but correct" stays distinguishable from "gone" — that gap is the
      whole finding from Day 14, where only 23% of retested facts cleared both
      correctness and 2.0s.

    `--include-learning` (Day 15) adds the unmastered facts. Carl asked for
    evidence that he has learned facts he did not know, and the honest answer
    was that this program could not produce it: the pool is built from
    `is_mastered`, so every fact the project has diagnosed as broken — 7x12 at
    20/32, sub:11-3 at 14/24, 3x8 at 18/25 — was excluded by construction. The
    audit measured only facts already believed good, which is precisely the
    population that cannot show learning. Two facts in the whole attempt log
    met even the weakest version of the test, and both were already at 80%+.

    The two groups are reported **separately and never pooled** — a blended
    "held %" across a believed-good set and a known-weak set describes neither.
    And a learning-list fact that holds cold is NOT promoted: one cold hit is
    not mastery, and quietly retiring facts on a single reading is the exact
    criterion Day 13 had to fix. For those facts the audit is pure measurement.
    """
    args.once = True   # an audit must never rewrite the daily settings (s12)
    progress = Progress(args.data_file)
    threshold, label = resolve_threshold(args)
    cutoff = args.cutoff if args.cutoff is not None else max(4.0, threshold * 2)

    names = parse_decks(args.decks) if args.decks else list(DECKS)
    seen, pool, learning = set(), [], set()
    for name in names:
        for fact in DECKS[name]():
            if fact.id in seen:      # weakmul/halvesdigits share ids upstream
                continue
            seen.add(fact.id)
            if progress.is_mastered(fact.id):
                pool.append(fact)
            elif (args.include_learning
                  and progress.data.get(fact.id, {}).get("attempts", 0) > 0):
                # Only facts with a history. A fact never attempted has no
                # baseline to establish and would swamp the sample with
                # material the drill has not reached yet.
                pool.append(fact)
                learning.add(fact.id)

    if not pool:
        print("Nothing is marked mastered in those decks — nothing to audit.")
        return

    random.shuffle(pool)
    if args.limit > 0:
        pool = pool[:args.limit]
        learning &= {f.id for f in pool}

    attempts = AttemptLog(args.log_file, "audit", current_level(args),
                          enabled=not args.no_log, cutoff=cutoff)

    n_mast = len(pool) - len(learning)
    if learning:
        print(f"\n{BOLD}Audit{RESET}: {n_mast} mastered + {len(learning)} "
              f"learning-list facts, once each, interleaved at random.")
        print(f"{DIM}The two groups are scored separately. Learning-list facts "
              f"are measured only — a cold hit does not retire a fact.{RESET}")
    else:
        print(f"\n{BOLD}Audit{RESET}: {len(pool)} mastered facts, once each, "
              f"random order.")
    print(f"Bar {threshold:.1f}s ({label}), cutoff {cutoff:.1f}s. "
          f"No corrections. Nothing is written to progress.")
    print(f"{DIM}Roughly {len(pool) * 2.5 / 60:.0f} min. Esc quits and reports "
          f"on what you got through.{RESET}")
    print(f"{DIM}Press Enter to start.{RESET}")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        return

    clear_mode = (raw_available() and not args.enter and not args.scroll
                  and sys.stdout.isatty())
    prev_lines = 0
    held, slow, lost = [], [], []

    for fact in pool:
        if clear_mode and prev_lines:
            erase_lines(prev_lines)
        typed, elapsed = read_answer(
            f"  {BOLD}{fact.prompt}{RESET} = ", fact.typed,
            raw=not args.enter, allowed=chars_for(fact.typed), cutoff=cutoff,
        )
        if typed is QUIT:
            break
        prev_lines = 1
        timed_out = typed is TIMEOUT
        correct = (not timed_out) and typed == fact.typed
        attempts.append(fact, correct, elapsed, threshold,
                        "" if timed_out else typed, timeout=timed_out,
                        cutoff=cutoff)
        if not correct:
            lost.append((fact, "timeout" if timed_out else typed))
        elif elapsed <= threshold:
            held.append((fact, elapsed))
        else:
            slow.append((fact, elapsed))

    done = len(held) + len(slow) + len(lost)
    if not done:
        return
    if clear_mode and prev_lines:
        erase_lines(prev_lines)

    # Split before scoring. Pooling a believed-good set with a known-weak one
    # produces a percentage that describes neither, and the whole reason
    # --include-learning exists is that the blended view hid the weak set.
    def score(items, group):
        h = [x for x in items[0] if (x[0].id in learning) == group]
        s = [x for x in items[1] if (x[0].id in learning) == group]
        l = [x for x in items[2] if (x[0].id in learning) == group]
        return h, s, l, len(h) + len(s) + len(l)

    def report(h, s, l, n, title, tail):
        if not n:
            return
        p = lambda k: f"{100 * k / n:.0f}%"
        print(f"\n{BOLD}{title}: {n} tested{RESET}")
        print(f"  held   (right, under {threshold:.1f}s) : "
              f"{len(h):4}  {p(len(h)):>5}")
        print(f"  slow   (right, over  {threshold:.1f}s) : "
              f"{len(s):4}  {p(len(s)):>5}   flagged, not judged (n=1)")
        print(f"  LOST   (wrong or timed out)   : "
              f"{len(l):4}  {p(len(l)):>5}")
        print(f"\n  {BOLD}{tail}: {p(len(h))}{RESET}")

    groups = (held, slow, lost)
    if learning:
        mh, ms, ml, mn = score(groups, False)
        lh, ls, ll, ln = score(groups, True)
        report(mh, ms, ml, mn, "Mastered pool",
               "Genuinely mastered today")
        report(lh, ls, ll, ln, "Learning list — baseline",
               "Right and fast, cold, with no credit for it yet")
        print(f"\n{DIM}These two numbers are the comparison worth keeping. Run "
              f"the same audit next week: the mastered figure says whether the "
              f"pool is holding, the learning figure says whether anything is "
              f"actually being learned. Only the second one answers that.{RESET}")
    else:
        pct = lambda n: f"{100 * n / done:.0f}%"
        print(f"\n{BOLD}Audit: {done} of {len(pool)} tested{RESET}")
        print(f"  held   (right, under {threshold:.1f}s) : "
              f"{len(held):4}  {pct(len(held)):>5}")
        print(f"  slow   (right, over  {threshold:.1f}s) : "
              f"{len(slow):4}  {pct(len(slow)):>5}   flagged, not judged (n=1)")
        print(f"  LOST   (wrong or timed out)   : "
              f"{len(lost):4}  {pct(len(lost)):>5}")
        print(f"\n  {BOLD}Genuinely mastered today: {pct(len(held))}{RESET} "
              f"of what was marked mastered.")

    if lost:
        print(f"\n{BOLD}Lost{RESET} — these are not mastered:")
        for fact, got in sorted(lost, key=lambda x: x[0].id):
            print(f"  {fact.prompt:>10} = {fact.answer:<6} "
                  f"you said {got if got != 'timeout' else '(ran out)'}")
    if slow:
        print(f"\n{BOLD}Slow{RESET} — correct, over the bar. One reading is not "
              f"evidence (within-fact sd ~0.3s); flagged, not demoted. Slow "
              f"again next audit and it drops.")
        for fact, t in sorted(slow, key=lambda x: -x[1])[:20]:
            prior = progress.data.get(fact.id, {}).get("audit_slow", 0)
            mark = "  <- second time, demoting" if prior else ""
            print(f"  {fact.prompt:>10} = {fact.answer:<6} {t:.2f}s{mark}")

    # Day 15: `slow` used to demote alongside `lost`. Carl objected — "some of
    # these i was just slow on, i didn't compute 1x7" — and the log agrees.
    # Within-fact sd across repeat drill timings is 0.31s, so a single sample
    # cannot separate 2.05s from 1.95s: 11 of that day's 14 slow readings sat
    # inside one sd of the bar and were coin flips. `avg_time` also includes
    # typing (~0.16s per extra digit, measured), so a flat bar taxes 2- and
    # 3-digit answers for keystrokes rather than thought.
    #
    # So a slow reading is EVIDENCE, not a verdict — the same shape as Day 13's
    # recent_lapses rule, and for the same reason: one bad reading is noise,
    # a repeated one is about the fact. Slow flags; slow TWICE demotes. It also
    # earns no interval credit, so a flagged fact comes back round soon.
    #
    # Worth naming: every prior measurement bug here (Days 11-14) made the data
    # look BETTER than reality. This one is the first that made it look worse,
    # and it was caught the same way most of them were — by Carl, on his own
    # data, against what the program told him.
    #
    # Learning-list facts are excluded from every write below. They are already
    # unmastered, so "demote" would only reset a fast_streak the drill is
    # actively building; and a cold hit must not promote, because retiring a
    # fact on one reading is the criterion Day 13 had to fix. For them this run
    # is a logged measurement and nothing more.
    repeat_slow = [f.id for f, _ in slow
                   if f.id not in learning
                   and progress.data.get(f.id, {}).get("audit_slow", 0) >= 1]
    failures = [f.id for f, _ in lost if f.id not in learning] + repeat_slow
    held = [x for x in held if x[0].id not in learning]
    slow = [x for x in slow if x[0].id not in learning]
    if not args.apply:
        # Day 15: `--apply` used to be documented as a second command, which
        # meant re-running the whole 8-minute audit to commit the first one —
        # and committing the SECOND run's numbers, taken on facts that had just
        # been seen. That is no longer a cold measurement, so the two-step flow
        # destroyed the very property the audit exists to have. Ask at the end
        # of the one run instead: still a deliberate, separate yes, but the
        # thing being committed is the thing that was measured.
        if sys.stdin.isatty():
            print(f"\n{BOLD}Apply?{RESET} Demote the {len(failures)} that "
                  f"failed, credit the {len(held)} that held. [y/N] ",
                  end="", flush=True)
            try:
                if input().strip().lower() not in ("y", "yes"):
                    print(f"{DIM}Nothing written.{RESET}")
                    return
            except (EOFError, KeyboardInterrupt):
                print(f"\n{DIM}Nothing written.{RESET}")
                return
        else:
            print(f"\n{DIM}Nothing was written. To commit this audit — demote "
                  f"the {len(failures)} that failed, credit the {len(held)} "
                  f"that held:\n  ./drill audit --apply{RESET}")
            return

    backup = Path(args.data_file).with_suffix(".json.bak-audit")
    backup.write_text(Path(args.data_file).read_text())
    for fid in failures:
        s = progress.data.get(fid)
        if not s:
            continue
        s["mastered"] = False
        s["fast_streak"] = 0
        s["review_interval"] = REVIEW_START_DAYS
        s.pop("due", None)

    # Credit the passes too. An audit hit IS a retention check — cold,
    # unscheduled, no corrections, at or past the due date — so it is better
    # evidence than the in-session check `Progress.record` gives credit for,
    # and it has to earn the same doubled interval.
    #
    # Demoting failures without crediting passes would be worse than doing
    # nothing: 192 of 202 mastered facts are already overdue, the daily drill
    # only clears 8 of them a session, and the interval can ONLY grow by
    # passing a check. Shrinking the pool while leaving every survivor stuck
    # at a 1-day interval keeps the deadlock and just hides it.
    # Flag the slow ones that survived, clear the flag on anything that held.
    for fact, _ in slow:
        s = progress.data.get(fact.id)
        if s is not None and fact.id not in failures:
            s["audit_slow"] = s.get("audit_slow", 0) + 1

    now = time.time()
    credited = 0
    for fact, _ in held:
        s = progress.data.get(fact.id)
        if s is not None:
            s.pop("audit_slow", None)   # a clean fast pass clears the flag
    for fact, _ in held:
        s = progress.data.get(fact.id)
        if not s or now < s.get("due", 0):
            continue        # not actually due: credit requires the spacing
        s["review_interval"] = min(
            s.get("review_interval", REVIEW_START_DAYS) * 2, REVIEW_MAX_DAYS)
        s["due"] = round(now + s["review_interval"] * DAY_SECONDS)
        if s.get("recent_lapses", 0) > 0:
            s["recent_lapses"] -= 1
        credited += 1
    progress.save()

    print(f"\n{len(failures)} demoted into the learning list.")
    print(f"{credited} confirmed and pushed out to their next interval.")
    still_due = sum(1 for k, v in progress.data.items()
                    if v.get("mastered") and v.get("due", 0) <= now)
    print(f"{still_due} mastered facts still overdue "
          f"(the daily drill clears 8 a session — run `audit` again in a week).")
    print(f"{DIM}Backup: {backup.name}{RESET}")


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


def _read_log(path):
    p = Path(path)
    if not p.exists():
        sys.exit(f"No attempt log at {p}. Run a drill first — logging starts "
                 f"with the next session.")
    with p.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["elapsed"] = float(r["elapsed"])
        r["correct"] = r["correct"] == "1"
        r["fast"] = r["fast"] == "1"
        # Rows written before cutoffs existed have no outcome column.
        r["outcome"] = r.get("outcome") or ("right" if r["correct"] else "wrong")
        r["timeout"] = r["outcome"] == "timeout"
    if not rows:
        sys.exit("The attempt log is empty.")
    return rows


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def cmd_history(args):
    """Analysis of the append-only log — the questions progress.json cannot
    answer, because it keeps only a running average and no past."""
    rows = _read_log(args.log_file)
    if args.days:
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S",
                               time.localtime(time.time() - args.days * 86400))
        rows = [r for r in rows if r["ts"] >= cutoff]
        if not rows:
            sys.exit(f"No attempts in the last {args.days} days.")

    sessions = sorted({r["session"] for r in rows})
    print(f"\n{BOLD}Attempt history{RESET}  —  {len(rows)} answers, "
          f"{len(sessions)} sessions, {rows[0]['ts'][:10]} to "
          f"{rows[-1]['ts'][:10]}\n")

    by_fact = {}
    for r in rows:
        by_fact.setdefault(r["fact_id"], []).append(r)

    # Slowest by median of the most recent attempts. Median, not mean, so one
    # distracted 9-second answer cannot brand a fact as slow; recent-only, so
    # a fact that has since sped up is not condemned by its history.
    ranked = []
    for fid, rs in by_fact.items():
        recent = rs[-args.window:]
        oks = [r["elapsed"] for r in recent if r["correct"]]
        if len(recent) < args.min_attempts:
            continue
        wrong = sum(1 for r in recent if not r["correct"] and not r["timeout"])
        outs = sum(1 for r in recent if r["timeout"])
        ranked.append((_median(oks) if oks else 99.0, wrong, outs, len(recent),
                       recent[0]["prompt"], fid))
    ranked.sort(reverse=True)

    print(f"  {BOLD}Slowest facts{RESET} "
          f"{DIM}(median of last {args.window}, ≥{args.min_attempts} "
          f"attempts; timed-out cards excluded — they have no time){RESET}")
    for med, wrong, outs, n, prompt, fid in ranked[:args.top]:
        shown = "  —  " if med > 90 else f"{med:>5.2f}s"
        flags = []
        if wrong:
            flags.append(f"{wrong} wrong")
        if outs:
            flags.append(f"{outs} ran out")
        flag = ("  " + ", ".join(flags)) if flags else ""
        print(f"    {prompt:<10} {shown}  ({n} attempts){flag}")

    # Once a cutoff is on, response time stops being the useful signal: every
    # hard fact piles up at the ceiling. What separates them is how often the
    # card is lost entirely, so rank by that instead.
    timed = [r for r in rows if r.get("cutoff")]
    if timed:
        print(f"\n  {BOLD}Not retrieved in time{RESET} "
              f"{DIM}(cutoff sessions only, ≥{args.min_attempts} attempts){RESET}")
        rate = []
        for fid, rs in by_fact.items():
            rs = [r for r in rs if r.get("cutoff")][-args.window:]
            if len(rs) < args.min_attempts:
                continue
            outs = sum(1 for r in rs if r["timeout"])
            if outs:
                rate.append((outs / len(rs), outs, len(rs), rs[0]["prompt"]))
        rate.sort(reverse=True)
        for pct, outs, n, prompt in rate[:args.top]:
            print(f"    {prompt:<10} {100 * pct:>3.0f}%  ({outs}/{n})")
        if not rate:
            print(f"    {DIM}nothing timed out{RESET}")

    # Orientation asymmetry: a x b against b x a. Commutativity is a fact
    # about arithmetic, not about recall — the two orderings are stored and
    # retrieved separately, and a gap here means one of them is not automatic.
    print(f"\n  {BOLD}Orientation gaps{RESET} "
          f"{DIM}(same fact, both ways round){RESET}")
    pairs = []
    for fid, rs in by_fact.items():
        if not fid.startswith("mul:") or "x" not in fid:
            continue
        a, b = fid.split(":", 1)[1].split("x")
        if a >= b:
            continue
        twin = by_fact.get(f"mul:{b}x{a}")
        if not twin:
            continue
        f_ok = [r["elapsed"] for r in rs[-args.window:] if r["correct"]]
        t_ok = [r["elapsed"] for r in twin[-args.window:] if r["correct"]]
        if len(f_ok) < 2 or len(t_ok) < 2:
            continue
        m1, m2 = _median(f_ok), _median(t_ok)
        pairs.append((abs(m1 - m2), f"{a}x{b}", m1, f"{b}x{a}", m2))
    pairs.sort(reverse=True)
    if pairs:
        for gap, n1, m1, n2, m2 in pairs[:args.top]:
            slow, fast = ((n2, m2), (n1, m1)) if m2 > m1 else ((n1, m1), (n2, m2))
            print(f"    {slow[0]:<7} {slow[1]:.2f}s  vs  {fast[0]:<7} "
                  f"{fast[1]:.2f}s   {DIM}gap {gap:.2f}s{RESET}")
    else:
        print(f"    {DIM}not enough paired attempts yet{RESET}")

    # Trend: first half of the log against the second, per fact. This is the
    # question an EMA structurally cannot answer.
    print(f"\n  {BOLD}Moving{RESET} {DIM}(first half vs second half, "
          f"≥6 attempts){RESET}")
    moves = []
    for fid, rs in by_fact.items():
        oks = [r for r in rs if r["correct"]]
        if len(oks) < 6:
            continue
        half = len(oks) // 2
        early = _median([r["elapsed"] for r in oks[:half]])
        late = _median([r["elapsed"] for r in oks[half:]])
        moves.append((late - early, oks[0]["prompt"], early, late))
    moves.sort()
    # Sub-0.05s drift is noise, not a trend; showing it would invite reading
    # meaning into nothing. Slices are deduped so a short list cannot print
    # the same fact as both the biggest gain and the biggest loss.
    real = [m for m in moves if abs(m[0]) >= 0.05]
    shown = real[:3]
    shown += [m for m in real[-3:] if m not in shown]
    for delta, prompt, early, late in shown:
        arrow = f"{GREEN}▼{RESET}" if delta < 0 else f"{YELLOW}▲{RESET}"
        print(f"    {arrow} {prompt:<10} {early:.2f}s → {late:.2f}s "
              f"{DIM}({delta:+.2f}s){RESET}")
    if not shown:
        print(f"    {DIM}nothing has moved more than 0.05s yet — "
              f"needs more attempts per fact{RESET}")

    print(f"\n  {DIM}Raw log: {args.log_file}{RESET}\n")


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
        p.add_argument("--decks", nargs="+", default=None,
                       help=f"decks to include: {', '.join(DECKS)}, or 'all'. "
                            f"Remembered for next time, like --level "
                            f"(default {' '.join(DEFAULT_DECKS)})")
        p.add_argument("--cutoff-deck", nargs=2, action="append",
                       metavar=("DECK", "SECONDS"), default=None,
                       help="per-deck cutoff override, e.g. --cutoff-deck "
                            "halves 4.5. A deck you are still learning needs "
                            "more time than one you have retired. 0 removes "
                            "the override. Remembered, repeatable")
        p.add_argument("--once", action="store_true",
                       help="use this run's flags without remembering them; "
                            "settings.json is left exactly as it was. For a "
                            "one-off warm-up on a deck you do not want in the "
                            "daily mix, e.g. --decks halves --once")
        p.add_argument("--level", choices=list(LEVELS), default=None,
                       help="speed level; remembered for next time "
                            f"(first-run default {DEFAULT_LEVEL})")
        p.add_argument("--threshold", type=float, default=None,
                       help="explicit threshold in seconds; overrides --level")
        p.add_argument("--streak", type=int, default=3,
                       help="fast answers in a row needed to retire a fact (default 3)")
        p.add_argument("--enter", action="store_true",
                       help="require Enter to submit (line mode)")
        p.add_argument("--no-retype", dest="retype", action="store_false",
                       help="after a miss, just show the answer and pause "
                            "instead of requiring it to be typed back. The "
                            "retype is on by default (Day 15) — typing the "
                            "correction is a production, not a recognition, "
                            "and the pause it replaces could be looked away "
                            "from. Retyped corrections are never logged")
        p.set_defaults(retype=True)
        p.add_argument("--retype-phrase", dest="retype_phrase",
                       action="store_true", default=None,
                       help="on a miss, retype the whole equation "
                            "('4 x 8 = 32'), not just the answer. On by "
                            "default (Day 16): a times-table fact is stored "
                            "as a phrase, so the phrase is the unit worth "
                            "rehearsing. Spaces optional, x or * both fine. "
                            "Word-prompt decks (halves, doubles) always fall "
                            "back to answer-only. Remembered, like --level")
        p.add_argument("--no-retype-phrase", dest="retype_phrase",
                       action="store_false", default=None,
                       help="retype only the answer, as before Day 16. Try "
                            "this if the full equation starts to feel like "
                            "typing practice rather than rehearsal")
        p.set_defaults(retype_phrase=None)
        p.add_argument("--data-file", default=str(DEFAULT_DATA_FILE),
                       help="progress file (default: progress.json next to this script)")
        p.add_argument("--log-file", default=str(DEFAULT_LOG_FILE),
                       help="append-only attempt log (default: attempts.csv "
                            "next to this script)")
        p.add_argument("--no-log", action="store_true",
                       help="do not record this session in the attempt log")
        p.add_argument("--cutoff", type=float, default=None,
                       help="per-card deadline in seconds; the card is taken "
                            "away and the answer shown. 0 disables. "
                            "Remembered for next time, like --level. "
                            "Drill only; needs raw mode (not --enter)")
        p.add_argument("--error-pause", type=float, default=None,
                       help=f"seconds to hold the correction on screen after a "
                            f"miss; 0 disables. Remembered for next time, like "
                            f"--level (default {DEFAULT_ERROR_PAUSE})")
        p.add_argument("--repeat-hold", type=float, default=None,
                       help="multiplier on the hold each time the same fact is "
                            "missed again in one session, so a stubborn fact "
                            f"gets longer looks (default {DEFAULT_REPEAT_HOLD}, "
                            f"1.0 = always the same)")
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

    p_audit = sub.add_parser("audit",
                             help="test every mastered fact once, cold — "
                                  "measurement, not training")
    common(p_audit)
    p_audit.add_argument("--limit", type=int, default=0,
                         help="stop after N facts, 0 = all (default 0). "
                              "A partial audit is still a random sample.")
    p_audit.add_argument("--include-learning", action="store_true",
                         help="also test the unmastered facts that have a "
                              "history, scored as a SEPARATE group. Without "
                              "it the pool is built from is_mastered, so every "
                              "fact known to be weak is excluded and the run "
                              "cannot show learning (Day 15). Measurement "
                              "only — these are never promoted or demoted.")
    p_audit.add_argument("--apply", action="store_true",
                         help="demote the facts that failed back into the "
                              "learning list (takes a backup first). Without "
                              "this, the audit writes nothing.")
    p_audit.set_defaults(func=cmd_audit)

    p_stats = sub.add_parser("stats", help="show mastery progress")
    p_stats.add_argument("--data-file", default=str(DEFAULT_DATA_FILE))
    p_stats.set_defaults(func=cmd_stats)

    p_hist = sub.add_parser("history",
                            help="analyse the attempt log: slowest facts, "
                                 "orientation gaps, what is moving")
    p_hist.add_argument("--log-file", default=str(DEFAULT_LOG_FILE))
    p_hist.add_argument("--window", type=int, default=8,
                        help="how many recent attempts per fact to judge on "
                             "(default 8)")
    p_hist.add_argument("--min-attempts", type=int, default=3,
                        help="ignore facts with fewer attempts than this "
                             "(default 3)")
    p_hist.add_argument("--top", type=int, default=12,
                        help="rows per section (default 12)")
    p_hist.add_argument("--days", type=float, default=0,
                        help="only attempts from the last N days (default: all)")
    p_hist.set_defaults(func=cmd_history)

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

    if getattr(args, "decks", None) is not None:
        parse_decks(args.decks)   # validate early so a typo fails fast
    if getattr(args, "once", False):
        global _PERSIST
        _PERSIST = False          # every save_settings this run becomes a no-op
    args.func(args)


if __name__ == "__main__":
    main()
