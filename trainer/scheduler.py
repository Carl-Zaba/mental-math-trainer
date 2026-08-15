"""Progress tracking and response-time-based scheduling.

Each fact accumulates stats in a JSON file. A fact is "mastered" (removed
from the learning list) once it is answered correctly under the time
threshold `streak_target` times in a row. A wrong answer, or a slow answer,
resets the streak — and demotes a mastered fact back into the learning list.

progress.json holds only the *current* state of each fact: an EMA of response
time, a streak, a count. That is what the scheduler needs to pick the next
card, but it cannot answer questions about the past — it has no memory of
individual answers, so "is 8x6 getting faster?" is unanswerable from it.
AttemptLog fixes that: an append-only CSV with one row per answer, never
rewritten, so the history stays intact and can be analysed after the fact.
"""

import csv
import json
import os
import random
import sys
import time
from pathlib import Path

EMA_ALPHA = 0.3  # weight of the newest response time in the running average

# Retention schedule for mastered facts: first check ~1 day after mastery,
# doubling on each passed check (1, 2, 4, 8, ... days), capped. A slow or
# wrong answer at any point demotes the fact and the schedule restarts.
DAY_SECONDS = 86400
REVIEW_START_DAYS = 1.0
REVIEW_MAX_DAYS = 60.0

# Repeat offenders have to earn a longer clean streak (added Day 13).
#
# The bug this fixes: mastery asked only for `streak_target` fast answers in a
# row, and a lapse merely reset the streak. So a genuinely miswired fact could
# cycle forever -- lapse, demote, three quick answers, mastered again -- and
# read as retired in every summary. `sub:13-7` did exactly this: 9 lapses in 15
# attempts (60%) while counting toward "mastered 49/55" for the crossing facts.
# A fact you get wrong three times in five is not mastered under any useful
# meaning of the word, and a criterion that says otherwise hides the very facts
# the trainer exists to find.
#
# The fix mirrors the Day 11 correction hold, which escalates on repeat misses
# for the same reason: repeated failure of the same fact is evidence about the
# fact, not noise, and the response should scale with it.
#
#     required streak = streak_target + min(recent_lapses, LAPSE_PENALTY_CAP)
#
# `recent_lapses` is separate from the lifetime `lapses` count so the penalty is
# payable rather than permanent. Crucially, the ONLY thing that pays it down is
# passing a retention check at or after its due date -- i.e. recalling the fact
# a day or more later. Within-session reps cannot buy it down, because massed
# practice is exactly what produced the fake mastery on Day 9 and it is the
# evidence we already know not to trust.
LAPSE_PENALTY_CAP = 4


def required_streak(stats, streak_target):
    """Fast answers in a row this fact needs before it may retire."""
    return streak_target + min(stats.get("recent_lapses", 0), LAPSE_PENALTY_CAP)

# How soon a card resurfaces in the session queue after an answer.
GAP_SLOW = 8
GAP_FAST = 15

# After a wrong answer a fact enters a short recovery sequence: it comes back
# almost immediately, then at an expanding interval, then rejoins the normal
# rotation -- 2, then 6, then 15. A successful retrieval shortly after an
# error is what keeps the wrong association from setting. The printed
# correction cannot do that job, because by the time it is on screen the
# next prompt already has the user's attention.
RECOVERY_GAPS = [2, 6]


def next_gap(fact_id, correct, fast, recovery):
    """Reinsertion gap for a fact just answered.

    `recovery` is a per-session dict of fact_id -> position in
    RECOVERY_GAPS, mutated in place. Facts not in it use the normal gaps.
    """
    if not correct:
        recovery[fact_id] = 0
        return RECOVERY_GAPS[0]
    if fact_id in recovery:
        step = recovery[fact_id]
        if not fast:
            # Correct but slow: hold at the current short interval rather
            # than promoting, so the fact gets another close repetition.
            return RECOVERY_GAPS[step]
        step += 1
        if step < len(RECOVERY_GAPS):
            recovery[fact_id] = step
            return RECOVERY_GAPS[step]
        del recovery[fact_id]          # recovered; back to normal rotation
        return GAP_FAST
    return GAP_FAST if fast else GAP_SLOW


def blank_stats():
    return {
        "attempts": 0,
        "correct": 0,
        "fast_streak": 0,
        "avg_time": None,
        "mastered": False,
        "lapses": 0,          # lifetime, never decremented — the audit trail
        "recent_lapses": 0,   # payable penalty, worked off by spaced retention

        "timeouts": 0,
        "last_seen": None,
    }


ATTEMPT_FIELDS = [
    "ts",          # ISO-ish local timestamp, sortable
    "session",     # one id per drill/sprint run, so runs can be grouped
    "mode",        # drill | sprint
    "fact_id",     # e.g. mul:8x6 — orientation preserved, 8x6 != 6x8
    "op",          # mul | sub | div | add
    "prompt",      # "8 x 6"
    "answer",      # correct answer, for spotting near-misses later
    "typed",       # what was actually entered ("" if quit/blank)
    "correct",     # 1/0
    "outcome",     # right | wrong | timeout — timeout is not an error
    "elapsed",     # seconds, 3dp (== cutoff on a timeout)
    "threshold",   # the speed bar in force at the time
    "cutoff",      # per-card deadline in force ("" if none)
    "fast",        # 1 if correct and under threshold
    "level",       # speed level name
]


class AttemptLog:
    """Append-only record of every answer.

    Deliberately dumb: opened, appended, closed per row. A drill is a few
    hundred rows at most, so the cost is irrelevant, and nothing is ever held
    in memory to be lost if the session is killed mid-card. A logging failure
    must never take down a drill, so writes are best-effort — the training
    matters more than the telemetry.
    """

    def __init__(self, path, mode, level, enabled=True, cutoff=None):
        self.path = Path(path)
        self.mode = mode
        self.level = level
        self.enabled = enabled
        self.cutoff = cutoff
        self.session = time.strftime("%Y%m%dT%H%M%S")
        self.rows = 0
        self.warned = False
        if enabled:
            self._migrate()

    def _migrate(self):
        """Bring an older log up to the current columns.

        The log is append-only, so a schema change would otherwise strand
        every earlier row: a CSV cannot hold two headers. Rather than start a
        new file and lose the history — which is the entire point of the log —
        rewrite it once with the new columns filled in from what the old rows
        imply. Written to a temp file and swapped, so an interruption cannot
        leave a half-migrated log.
        """
        try:
            if not self.path.exists() or self.path.stat().st_size == 0:
                return
            with self.path.open(newline="") as fh:
                reader = csv.DictReader(fh)
                if reader.fieldnames == ATTEMPT_FIELDS:
                    return
                old = list(reader)
            for r in old:
                # Pre-cutoff rows: every answer was either right or wrong,
                # because there was no third outcome to be had.
                r.setdefault("outcome",
                             "right" if r.get("correct") == "1" else "wrong")
                r.setdefault("cutoff", "")
            tmp = self.path.with_name(self.path.name + ".tmp")
            with tmp.open("w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=ATTEMPT_FIELDS,
                                   extrasaction="ignore")
                w.writeheader()
                for r in old:
                    w.writerow({k: r.get(k, "") for k in ATTEMPT_FIELDS})
            os.replace(tmp, self.path)
            print(f"note: {self.path.name} upgraded to the new columns "
                  f"({len(old)} rows kept).", file=sys.stderr)
        except (OSError, csv.Error) as exc:
            print(f"warning: could not upgrade {self.path.name} "
                  f"({type(exc).__name__}); logging disabled this session so "
                  f"the existing file is not corrupted.", file=sys.stderr)
            self.enabled = False

    def append(self, fact, correct, elapsed, threshold, typed="",
               timeout=False, cutoff=None):
        """`cutoff` overrides the session default for this row — cutoffs are
        per-deck as of Day 12, so the session no longer has one number."""
        if not self.enabled:
            return
        card_cutoff = self.cutoff if cutoff is None else cutoff
        row = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "session": self.session,
            "mode": self.mode,
            "fact_id": fact.id,
            "op": fact.id.split(":", 1)[0] if ":" in fact.id else "",
            "prompt": fact.prompt,
            "answer": fact.answer,
            "typed": typed,
            "correct": int(bool(correct) and not timeout),
            "outcome": "timeout" if timeout else ("right" if correct else "wrong"),
            "elapsed": round(elapsed, 3),
            "threshold": threshold,
            "cutoff": card_cutoff if card_cutoff else "",
            "fast": int(bool(correct) and not timeout and elapsed <= threshold),
            "level": self.level,
        }
        try:
            new = not self.path.exists() or self.path.stat().st_size == 0
            with self.path.open("a", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=ATTEMPT_FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
            self.rows += 1
        except OSError as exc:
            if not self.warned:
                print(f"warning: could not write {self.path.name} "
                      f"({type(exc).__name__}); this session will not be "
                      f"logged.", file=sys.stderr)
                self.warned = True


class Progress:
    def __init__(self, path):
        self.path = Path(path)
        self.data = {}
        if self.path.exists():
            self.data = self._load()

    def _load(self):
        """Read the progress file, surviving an empty or damaged one.

        Raising here would block every drill until the file was fixed by
        hand, so anything unparseable is moved aside instead of deleted:
        the session starts fresh and the original is still on disk to
        inspect or recover.
        """
        try:
            data = json.loads(self.path.read_text())
        except (ValueError, OSError) as exc:
            return self._quarantine(f"could not be read ({type(exc).__name__})")
        if not isinstance(data, dict):
            return self._quarantine("is not a JSON object")
        return self._normalize(data)

    def _quarantine(self, reason):
        backup = self.path.with_name(self.path.name + ".corrupt")
        try:
            os.replace(self.path, backup)
            note = f"moved it to {backup.name}"
        except OSError:
            note = "could not move it aside"
        print(f"warning: {self.path.name} {reason}; {note}. Starting fresh.",
              file=sys.stderr)
        return {}

    @staticmethod
    def _normalize(data):
        """Fill in missing fields on each entry so a hand-edited file cannot
        crash the drill mid-session. Unknown keys (due, review_interval) are
        preserved; entries that are not objects are dropped."""
        clean = {}
        dropped = 0
        for fact_id, entry in data.items():
            if not isinstance(entry, dict):
                dropped += 1
                continue
            merged = blank_stats()
            merged.update(entry)
            clean[fact_id] = merged
        if dropped:
            print(f"warning: dropped {dropped} malformed entr"
                  f"{'y' if dropped == 1 else 'ies'} from progress file.",
                  file=sys.stderr)
        return clean

    def stats(self, fact_id):
        return self.data.setdefault(fact_id, blank_stats())

    def is_mastered(self, fact_id):
        s = self.data.get(fact_id)
        return bool(s and s.get("mastered"))

    def save(self):
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        os.replace(tmp, self.path)

    def record(self, fact_id, correct, elapsed, threshold, streak_target,
               timeout=False):
        """Update stats for one answer. Returns (newly_mastered, demoted).

        A `timeout` (the per-card cutoff expired) is deliberately NOT the same
        event as a wrong answer. It says "not retrieved in time", which is
        usually true of a fact that would have been answered correctly a
        second later — counting it as an error would libel facts that are
        merely slow and make the lapse column useless for finding genuinely
        miswired facts. So a timeout breaks the streak and demotes, exactly
        like a slow answer, but is tallied separately and leaves avg_time
        alone (there is no response time to average).
        """
        s = self.stats(fact_id)
        s["attempts"] += 1
        now = time.time()
        s["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
        newly_mastered = False
        demoted = False
        if timeout:
            s["timeouts"] = s.get("timeouts", 0) + 1
            s["fast_streak"] = 0
            if s["mastered"]:
                s["mastered"] = False
                demoted = True
                s["review_interval"] = REVIEW_START_DAYS
                s.pop("due", None)
            return newly_mastered, demoted
        if correct:
            s["correct"] += 1
            prev = s["avg_time"]
            s["avg_time"] = round(
                elapsed if prev is None else (1 - EMA_ALPHA) * prev + EMA_ALPHA * elapsed, 3
            )
            if elapsed <= threshold:
                if s["mastered"]:
                    # A retention check passed at (or past) its due date earns
                    # a doubled interval -- spaced retrieval. Passing early
                    # (e.g. the fact came up in a sprint) leaves the schedule
                    # alone: credit requires the spacing.
                    if now >= s.get("due", 0):
                        interval = min(
                            s.get("review_interval", REVIEW_START_DAYS) * 2,
                            REVIEW_MAX_DAYS,
                        )
                        s["review_interval"] = interval
                        s["due"] = round(now + interval * DAY_SECONDS)
                        # Recalled a day or more later: the strongest evidence
                        # available that the fact is actually wired, so it pays
                        # down one unit of the repeat-offender penalty. Nothing
                        # inside a single session can do this (see Day 9).
                        if s.get("recent_lapses", 0) > 0:
                            s["recent_lapses"] -= 1
                s["fast_streak"] += 1
                if (s["fast_streak"] >= required_streak(s, streak_target)
                        and not s["mastered"]):
                    s["mastered"] = True
                    newly_mastered = True
                    s["review_interval"] = REVIEW_START_DAYS
                    s["due"] = round(now + REVIEW_START_DAYS * DAY_SECONDS)
            else:
                s["fast_streak"] = 0
                if s["mastered"]:
                    s["mastered"] = False
                    demoted = True
                    s["review_interval"] = REVIEW_START_DAYS
                    s.pop("due", None)
        else:
            s["lapses"] += 1
            s["recent_lapses"] = s.get("recent_lapses", 0) + 1
            s["fast_streak"] = 0
            if s["mastered"]:
                s["mastered"] = False
                demoted = True
                s["review_interval"] = REVIEW_START_DAYS
                s.pop("due", None)
        return newly_mastered, demoted


# Ordering bias. Each fact's sort key is random() * bias, so a smaller bias
# pulls a fact earlier on average without ever fixing the order. Strict
# priority tiers were the old approach and they made every session open with
# the same set of already-seen cards, which starved new material and felt
# rehearsed. These are soft nudges instead.
BIAS_LAPSED = 0.4    # answered wrong at some point: usually early
BIAS_SEEN = 0.8      # seen but not yet mastered: slightly early
BIAS_NEW = 1.0       # never seen

# Commutative twins (7x9 / 9x7) are deliberately separate facts, but that
# only trains two retrievals if they are far enough apart that the second
# cannot be answered from memory of the first. Close together they train
# one retrieval plus a lookup, which is worse than useless: the lookup is
# fast, so the fact banks a fast answer and can even reach "mastered"
# without ever having been recalled.
SIBLING_GAP = 10     # minimum cards between a fact and its twin


def sibling_id(fact_id):
    """The commutative twin of a multiplication fact: mul:7x9 -> mul:9x7.
    Squares have no twin; non-multiplication facts have none either."""
    if not fact_id.startswith("mul:"):
        return None
    a, _, b = fact_id[4:].partition("x")
    if not a or not b or a == b:
        return None
    return f"mul:{b}x{a}"


def _sibling_safe_index(queue, fact, index):
    """Shift `index` later if the fact's twin sits too close to it.

    Only ever pushes the fact further back, never earlier: pulling it
    forward would shorten its own retrieval interval, which is the thing
    the gap is protecting.
    """
    twin = sibling_id(fact.id)
    if twin is None:
        return index
    for pos, other in enumerate(queue):
        if other.id == twin:
            if abs(pos - index) < SIBLING_GAP:
                return min(pos + SIBLING_GAP, len(queue))
            break
    return index


def build_queue(facts, progress, maintenance_n=8):
    """Session queue: unmastered facts in a fresh random order each session,
    biased so trouble facts tend to come earlier, plus retention checks on
    mastered facts that are due (most overdue first, up to maintenance_n).
    A mastered fact whose next check lies in the future is not shown at all:
    re-testing before the interval has elapsed adds nothing to retention."""
    learning, mastered_pool = [], []
    for f in facts:
        (mastered_pool if progress.is_mastered(f.id) else learning).append(f)

    # Facts mastered before due-dates existed have no "due" key; .get(0)
    # makes them due immediately, folding them into the schedule.
    now = time.time()
    due_pool = [f for f in mastered_pool
                if progress.data.get(f.id, {}).get("due", 0) <= now]
    due_pool.sort(key=lambda f: progress.data.get(f.id, {}).get("due", 0))
    maintenance = due_pool[:maintenance_n]

    def sort_key(f):
        s = progress.data.get(f.id)
        if s and s["lapses"] > 0:
            bias = BIAS_LAPSED
        elif s and s["attempts"] > 0:
            bias = BIAS_SEEN
        else:
            bias = BIAS_NEW
        return random.random() * bias

    learning.sort(key=sort_key)

    queue = learning
    for f in maintenance:
        queue.insert(random.randrange(len(queue) + 1), f)
    return _space_siblings(queue), len(mastered_pool)


def _space_siblings(queue):
    """Push commutative twins apart in the freshly built queue.

    The random sort happily deals 8 x 6 and 6 x 8 into neighbouring slots.
    One pass, greedy: walk the queue and defer any fact whose twin was seen
    within SIBLING_GAP, reinserting deferred facts as soon as they are far
    enough from the twin. Order is otherwise preserved, so the lapsed-fact
    bias still does its job.
    """
    out, seen_at, deferred = [], {}, []
    for fact in queue:
        i = 0
        while i < len(deferred):
            d = deferred[i]
            twin = sibling_id(d.id)
            if len(out) - seen_at.get(twin, -SIBLING_GAP) >= SIBLING_GAP:
                seen_at[d.id] = len(out)
                out.append(deferred.pop(i))
            else:
                i += 1
        twin = sibling_id(fact.id)
        if twin in seen_at and len(out) - seen_at[twin] < SIBLING_GAP:
            deferred.append(fact)
            continue
        seen_at[fact.id] = len(out)
        out.append(fact)
    for d in deferred:                     # tail: nothing left to space against
        seen_at[d.id] = len(out)
        out.append(d)
    return out


def reinsert(queue, fact, gap):
    queue.insert(min(gap, len(queue)), fact)


def schedule_next(queue, fact, correct, fast, recovery):
    """Reinsert `fact` after an answer, with spread on the normal gaps.

    Recovery gaps stay exact: the come-back-after-2-then-6 rhythm right
    after an error is the mechanism and must not drift. But the normal
    rotation gaps (GAP_SLOW/GAP_FAST) act as a minimum, not a fixed
    position: the card lands at a uniformly random spot no sooner than
    the gap. A fixed position starves everything behind it — when every
    answer is slow (normal while a deck is being learned), each card
    re-enters at position 8, the queue beyond position 8 never advances,
    and the session degenerates into the same few cards cycling.
    """
    gap = next_gap(fact.id, correct, fast, recovery)
    if fact.id in recovery and gap == RECOVERY_GAPS[0]:
        # First post-error retrieval: exactly 2 cards later. This one is
        # the mechanism; it does not drift.
        reinsert(queue, fact, gap)
    elif fact.id in recovery:
        # Later recovery steps keep the short interval but jitter it, so
        # several recovering facts cannot braid into a fixed repeating
        # pattern (miss A, miss B, miss C -> A B C A B C ...).
        reinsert(queue, fact, gap + random.randint(-1, 2))
    else:
        # The nominal gap cannot exceed what the deck can sustain: in a
        # 10-card deck a minimum of 8 leaves the random spread nowhere
        # to go, and every card lands at the back -- a fixed rotation.
        # Half the queue is the widest spacing that still leaves real
        # entropy in the insertion point.
        lo = min(gap, max(2, len(queue) // 2), len(queue))
        idx = random.randint(lo, len(queue))
        # ...and it must not land next to the fact's commutative twin,
        # which would let the twin be answered from memory of this one.
        queue.insert(_sibling_safe_index(queue, fact, idx), fact)
