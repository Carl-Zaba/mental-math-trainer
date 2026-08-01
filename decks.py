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
    answer: str    # expected keyboard entry, e.g. "63"
    deck: str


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


DECKS = {
    "multiplication": multiplication_deck,
    "subtraction": subtraction_deck,
    "addition": addition_deck,
    "division": division_deck,
}

DEFAULT_DECKS = ["multiplication", "subtraction"]


def get_facts(deck_names):
    facts = []
    for name in deck_names:
        facts.extend(DECKS[name]())
    return facts
