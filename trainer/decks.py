"""Fact deck definitions.

To add a new deck (fractions, decimals, percentages, ...), write a generator
function that returns a list of Fact objects and register it in DECKS.
Answers are compared as exact strings after stripping whitespace, so any
prompt whose answer can be typed as text works (e.g. answer "13/8").
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Fact:
    id: str        # stable key used in the progress file
    prompt: str    # what the user sees, e.g. "7 x 9"
    answer: str    # the answer as written, e.g. "63" or "18.5" — shown in corrections
    deck: str
    entry: str = ""  # keystrokes that count as correct, when they differ from `answer`

    @property
    def typed(self) -> str:
        """What the keyboard has to produce. Defaults to `answer`.

        Split from `answer` on Day 12. The halves deck answers in .5, and on a
        MacBook the period sits a full row below the digits — so "18.5" is four
        keystrokes with hand travel where "18" is two. Under a 3.0s cutoff that
        is not a rounding error: correct 4-character answers ran a median 2.61s
        against 1.90s for 2-character ones, which means the decimal facts were
        being cut for TYPING rather than for retrieval. A cutoff exists to bound
        retrieval; anything it measures besides retrieval is a bug in the
        instrument. So halves now accept "185" for 18.5 while corrections still
        display 18.5, because the written form is what has to be learned.
        """
        return self.entry or self.answer


def multiplication_deck():
    """Times tables 1x1 through 12x12. Both orders are included on purpose:
    7x9 and 9x7 are separate retrievals worth training separately."""
    facts = []
    for a in range(1, 13):
        for b in range(1, 13):
            facts.append(Fact(f"mul:{a}x{b}", f"{a} x {b}", str(a * b), "multiplication"))
    return facts


def subtraction_deck():
    """Subtraction facts within 20: a - b where b and the answer are 1..10.
    Covers everything like 14 - 8 = 6 up to 20 - 10 = 10."""
    facts = []
    for b in range(1, 11):
        for c in range(1, 11):
            a = b + c
            facts.append(Fact(f"sub:{a}-{b}", f"{a} - {b}", str(c), "subtraction"))
    return facts


def crossing_deck():
    """2-digit − 1-digit where the subtraction crosses a ten: 41 − 8 = 33.

    Added Day 13, from Carl's report: on `412 − 83` he picks SPLIT correctly,
    starts `412 − 80`, and goes blank for a beat. His own account locates the
    blank precisely — he retrieves `11 − 8 = 3` without trouble, then hesitates
    on *"so it's 332, right?"*. The fact was never the problem. **The decade
    was.** That is Day 12's error signature exactly: units digit correct, tens
    digit uncertain.

    The log agrees that crossing is the weak layer, and by a wide margin:

        crosses a ten   55 facts, 356 attempts, lapse rate 15.4%, median 1.61s
        no crossing     45 facts, 152 attempts, lapse rate  1.3%, median 1.27s

    ...a 12x gap in lapse rate, with the ten worst facts by lapse rate all
    crossing facts (13-7 alone: 9 lapses in 15 attempts).

    **But the gap this deck fills is a different one.** `subtraction_deck` stops
    at minuend 20, and the drill sheets work in 3-digit − 2-digit. Nothing
    trains the rung between them, so `41 − 8` — the actual step inside
    `412 − 80` — gets zero reps. It was assumed to fall out of `11 − 8` for
    free. It does not, because the part that has to be automatic is not the
    difference, it is *which decade the answer lands in*, and that part appears
    nowhere in the 20-and-under deck: there is only ever one decade to land in.

    So this is deliberately NOT a memorization set. There are 405 crossing
    pairs here and no one should store them — HANDOFF s4's boundary puts this
    firmly in "calculate". What is being trained is the single derived move
    (**crossing drops the tens digit by one**), by meeting the same small fact
    in nine different decades until the decade step stops being a decision.
    That is also why the ids carry the full prompt (`cross:41-8`) rather than
    reusing `sub:11-8`: the decades are the point, so they must be tracked
    apart. Contrast `halvesdigits`, which shares ids because it is the same
    8 facts viewed through a narrower window.

    Excluded: subtrahends of 1..9 only, and only where `a % 10 < b` so the
    crossing actually happens (52 − 3 needs no crossing and is already covered
    in spirit by the 20-and-under deck). Minuends run 11..99.

    Typing cost (HANDOFF s12): every answer is 1-2 digits, no decimal point,
    so there is no entry/answer split and no keystroke tax to correct for.

    Cutoff (Day 12 rule — a new deck needs a cutoff decision on the day it is
    added): this is a learning-phase deck, so it gets the learning-phase
    number, NOT the 3.0s calibrated on near-retired facts.

        ./drill --cutoff-deck crossing 4.5

    Ratchet as usual: under ~8% out-of-time for two sessions, drop 0.5s.
    """
    facts = []
    for a in range(11, 100):
        for b in range(1, 10):
            if a % 10 < b:          # only the crossings
                facts.append(Fact(f"cross:{a}-{b}", f"{a} - {b}", str(a - b), "crossing"))
    return facts


def addition_deck():
    """Addition facts 1+1 through 12+12."""
    facts = []
    for a in range(1, 13):
        for b in range(1, 13):
            facts.append(Fact(f"add:{a}+{b}", f"{a} + {b}", str(a + b), "addition"))
    return facts


def division_deck():
    """Inverse times tables: 72 / 8 = 9, for factors 2..12."""
    facts = []
    for a in range(2, 13):
        for b in range(2, 13):
            facts.append(Fact(f"div:{a * b}/{b}", f"{a * b} / {b}", str(a), "division"))
    return facts


def halves_deck():
    """Half of every 2-digit number, 10..99.

    Added Day 11. The x25/x50/÷25/÷50 family is *built entirely out of
    halving and doubling* — x25 is two halvings, x50 is one — so a shaky half
    is not a small local error, it takes down the whole family at once. Two
    separate misses that day both traced to halving 36 as 13 (dropping the
    carry: half of 30 read as 10, not 15).

    Odd numbers are included and answer in .5 — they are unavoidable, because
    the second halving in x25 lands on them constantly (38 -> 19 -> 9.5).
    Those are exactly the cases where the carry gets dropped, so leaving them
    out would omit the part that actually breaks.

    Starts at 2 (Day 12, was 10). The original reasoning — "halves of single
    digits are not the problem, 9 free cards only dilute the queue" — was an
    assumption, and Carl reported it was wrong: the odd ones are not free, they
    are 1.5 / 2.5 / 3.5 / 4.5, and the .5 form is exactly what does not come
    automatically. They are also load-bearing, because the second halving in
    the x25 chain lands on them constantly: 6 x 25 -> 3 -> 1.5 -> 150. Half of
    a single digit is where a x25 on a small number bottoms out, so leaving
    them out cut the chain one step short of the end.

    1 is still excluded: half of 1 = 0.5 would be entered "05", a leading-zero
    form that occurs nowhere else in the deck, and it does not arise in
    practice.

    Entry is digits-only (Day 12): type "185" for 18.5, no period. Two facts a
    decade apart now share an entry — half of 3 and half of 30 are both "15" —
    which is harmless, because an answer is only ever compared against the
    expected entry of the card on screen, and the prompt disambiguates. Facts
    are keyed by id (half:3 vs half:30), never by answer text. See Fact.typed.
    """
    facts = []
    for n in range(2, 100):
        if n % 2 == 0:
            answer = entry = str(n // 2)
        else:
            answer = f"{n / 2:g}"            # "18.5" — what a correction shows
            entry = answer.replace(".", "")  # "185"  — what you type
        facts.append(Fact(f"half:{n}", f"half of {n}", answer, "halves", entry))
    return facts


def halves_digits_deck():
    """Just the single-digit halves — the 8 atoms the rest of the deck is
    built on. A diagnostic slice, not a separate deck.

    Added Day 12 because the full deck cannot answer "am I solid on these?".
    Measured over 200 shuffles of the 98-card queue: the single digits land at
    median position ~51, and only ~4 of the 8 appear in the first 50 cards, so
    a 2-minute session sees half of them once each. That is enough exposure to
    reinforce a broken atom and not nearly enough to find or fix one.

    **Same fact ids as halves_deck** (`half:7`, not `halvesdigits:7`), so
    progress, EMAs and the attempt log are shared — this is a different view
    of the same 8 facts, never a second copy of them. Drilling here and then
    drilling `halves` continues one history.

    Massed-practice warning: 8 facts in a 2-minute session is ~6 reps each,
    which is exactly the cramming pattern that produced fake mastery on Day 9.
    Use it to MEASURE, with --streak raised so nothing retires on the strength
    of a cram, then go back to the full deck to actually train them.
    """
    return [f for f in halves_deck() if int(f.id.split(":")[1]) < 10]


def doubles_deck():
    """Double of every 2-digit number, 10..99 — the ÷25 / ÷50 direction.

    Kept as its own deck rather than folded into halves: doubling was not
    what failed on Day 11 (the ÷50 misses were rule-choice errors, not
    arithmetic), so this is available without being switched on by default.
    """
    facts = []
    for n in range(10, 100):
        facts.append(Fact(f"double:{n}", f"double {n}", str(n * 2), "doubles"))
    return facts


def weakmul_deck():
    """The multiplication facts the log says are NOT retrieved. Added Day 14.

    HANDOFF s2/s6 claimed the tables were "mostly automatic already — only 4
    non-instant facts", on the strength of a self-audit run on Day 5. Carl said
    flatly on Day 14 that he does not have the table cold. He was right and the
    handoff was wrong: **18 of 65 unique pairs are unmastered**, several of them
    not slow but *unreliable* (7x12: 61% correct over 31 attempts; 11x11: 67%;
    3x8: 72%; 8x12: 75%). Day 10 had already flagged "Day 5 audit is stale,
    re-audit 6x and 7x rows" and it was never done - fourth instance of the
    written-down-and-unused pattern.

    This deck shares `mul:` ids with `multiplication` rather than minting new
    ones, per the Day 13 rule: it is the same facts through a narrower window
    (like `halvesdigits`), not a different move (like `crossing`).

    Two clusters, both chosen from the wrong-answer log, not by guesswork:

    **1. The x12 row is reconstructed, not retrieved - and lands on neighbours.**
    Every wrong answer on a x12 fact is an adjacent entry in the same row, or a
    dropped give-back step:

        5x12 -> 72   (= 6x12, one row up)     6x12 -> 60  (= 5x12, one row down)
        7x12 -> 72   (= 6x12, one row down)   12x5 -> 50  (= 10x5, +2x step dropped)
        8x12 -> 48   (= 4x12, halved)         12x7 -> 86  (84 +/- 2)

    Nobody who *retrieves* 7x12 answers 72. He is counting along the row
    (60, 72, 84...) and stopping one step early or late. Same family as the
    Day 12 anchor error: the method runs, the selection slips. So the repair is
    not "more reps of 12" - it is replacing row-counting with 10x + 2x, which is
    self-checking (84 = 70 + 14, and 72 cannot be 70 + anything x 2), and then
    drilling that until it fuses into a single retrieval.

    **2. 3x8 and 4x8 are cross-wired.** Reciprocally, which is the tell:

        3x8 -> 32 (five times)    4x8 -> 24    8x4 -> 48

    Each is answered with its neighbour's value. Blocked practice on either one
    alone will strengthen whichever is currently winning; the pair has to be
    INTERLEAVED so the discrimination is what gets trained. 6x8 = 48 is in the
    deck as the third member of the confusion set, not as filler.

    NOT included: the x9 row, which the same audit shows is equally broken
    (7 unmastered facts). That is deliberate - Day 15 is the x9/x11 give-back
    rule and would double up. Revisit after Day 15 lands.

    Cutoff: start 4.5s, ratchet 4.5 -> 3.5 -> 2.5 -> 2.0 at <8% out-of-time for
    two sessions. Generous at first ON PURPOSE: he cannot retrieve these yet, so
    a tight cutoff would just punish the reconstruction he has to pass through
    first. The ratchet is what converts reconstruction into recall - the end
    state is 2.0s, the foundation bar, because these are atoms and atoms have to
    be free.
    """
    facts = []
    seen = set()

    def add(a, b):
        fid = f"mul:{a}x{b}"
        if fid in seen:
            return
        seen.add(fid)
        facts.append(Fact(fid, f"{a} x {b}", str(a * b), "weakmul"))

    # Cluster 1 - the whole x12 row, both orders (order matters: 7x12 and 12x7
    # are separate retrievals and the log has him missing BOTH, differently).
    for a in range(2, 13):
        add(a, 12)
        add(12, a)

    # Cluster 2 - the 24/32/48 confusion set, both orders, interleaved by the
    # scheduler rather than blocked.
    for a in (3, 4, 6):
        add(a, 8)
        add(8, a)

    return facts


# ---------------------------------------------------------------------------
# Subtraction atoms — the `./drill sub` mode. Added 29 Nov.
#
# Carl's report: `11 - 4` is not automatic ("it's 7, but it takes me a
# while"), and on `110 - 43` he goes 110 -> 70 (subtract the 40), stalls, then
# 70 -> 67 (take the 3) and stalls again. Each stall is one atom:
#
#     teens       11 - 4 = 7      the crossing fact itself
#     tenscross  110 - 40 = 70    the same fact one place up (11 - 4, in tens)
#     rounddown   70 - 3 = 67     take a digit off a round ten
#     crossing    72 - 5 = 67     take a digit off any number, decade drops
#
# `110 - 43` is exactly tenscross then rounddown. `112 - 45` is tenscross
# then crossing. Nothing else is needed to do any zetamac subtraction.
#
# The zetamac log says this is where the time goes. Subtraction problems by
# shape, median seconds over 893 logged problems:
#
#     no units crossing, no hundred     2.29s
#     units crossing                    4.08s
#     no units crossing, from >=100     4.37s
#     units crossing AND from >=100     5.18s
#
# and in the trainer, teen-crossing facts run 82% at 1.54s against 99% at
# 0.99s for non-crossing ones within 20.
#
# Id policy (Day 13 rule): same fact through a narrower window -> share the
# id; a genuinely different move -> its own id. So teens reuse `sub:` (it is
# literally a slice of the subtraction deck) and rounddown reuses `cross:`
# (70 - 3 is already in the crossing deck, just buried among 405 cards).
# tenscross is a new move — the hundred is the point — so it gets `tens:`.
# ---------------------------------------------------------------------------

def teens_deck():
    """11..18 minus a single digit, crossing only: 11 - 4, 13 - 7, 16 - 9.
    The 36 facts every crossing subtraction bottoms out on. Shares `sub:`
    ids with the subtraction deck, so the history carries over."""
    facts = []
    for a in range(11, 19):
        for b in range(2, 10):
            if a % 10 < b:
                facts.append(Fact(f"sub:{a}-{b}", f"{a} - {b}", str(a - b), "teens"))
    return facts


def rounddown_deck():
    """A round ten minus a digit: 70 - 3 = 67, 100 - 6 = 94.
    The "take the 3 off" step after `110 - 40 = 70`. 20..90 share `cross:`
    ids with the crossing deck; 100 - d is new (crossing stops at 99)."""
    facts = []
    for a in range(20, 101, 10):
        for b in range(1, 10):
            facts.append(Fact(f"cross:{a}-{b}", f"{a} - {b}", str(a - b), "rounddown"))
    return facts


def tenscross_deck():
    """Round tens across the hundred: 110 - 40 = 70, 130 - 70 = 60.
    It is the teens fact with a zero on everything, and the zero is the trap:
    the answer has to land below 100 without stopping to think about it.
    36 facts, mirroring `teens` one-for-one."""
    facts = []
    for a in range(11, 19):
        for b in range(2, 10):
            if a % 10 < b:
                facts.append(Fact(f"tens:{a}0-{b}0", f"{a}0 - {b}0",
                                  str((a - b) * 10), "tenscross"))
    return facts


# Order is the build order of `110 - 43`: the fact, the fact in tens, the
# round take-away, then the general decade step.
SUB_LAYERS = ["teens", "tenscross", "rounddown", "crossing"]

# Learning-phase cutoffs for the new decks (Day 12 rule: a new deck needs a
# cutoff decision the day it is added). teens is the bare fact, so it gets
# the global number; the other two are learning decks and start at crossing's
# 4.5. Used only when settings.json has no --cutoff-deck override.
DEFAULT_DECK_CUTOFFS = {"tenscross": 4.5, "rounddown": 4.5}


DECKS = {
    "multiplication": multiplication_deck,
    "subtraction": subtraction_deck,
    "crossing": crossing_deck,           # 41 - 8: the decade step, added Day 13
    "weakmul": weakmul_deck,             # x12 row + 24/32/48 swap, shared ids, Day 14
    "addition": addition_deck,
    "division": division_deck,
    "halves": halves_deck,
    "halvesdigits": halves_digits_deck,  # diagnostic slice of halves, shared ids
    "doubles": doubles_deck,
    "teens": teens_deck,                 # 11 - 4, shared sub: ids, 29 Nov
    "tenscross": tenscross_deck,         # 110 - 40, tens: ids, 29 Nov
    "rounddown": rounddown_deck,         # 70 - 3, shared cross: ids, 29 Nov
}

DEFAULT_DECKS = ["multiplication", "subtraction"]


def get_facts(deck_names):
    facts = []
    for name in deck_names:
        facts.extend(DECKS[name]())
    return facts
