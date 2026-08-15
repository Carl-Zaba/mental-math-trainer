"""Speed thresholds.

These are wall-clock times from the prompt appearing to the last keystroke,
so each one includes reading the problem (~0.2s) and typing the answer
(~0.15s per digit with no Enter key). Pure recall is roughly the threshold
minus 0.4s.

The numbers come from working backwards through the time budgets:

  Zetamac 50+  : 120s / 50 = 2.4s per problem. Subtract ~0.5s to read and
                 type, leaving ~1.9s of thinking for a problem like 7 x 43,
                 which decomposes into two multiplication facts plus an
                 addition. Each atomic fact therefore has to come back in
                 ~0.5s of pure recall -> ~0.9s wall clock. Hence 0.8s as
                 the gate for "this fact will not slow you down".

  Optiver 80/8 : 480s / 80 = 6s per question, but the questions are
                 multi-step and involve decimals, fractions and
                 percentages, so a single atomic fact has to be free
                 rather than merely fast -> 0.6s.
"""

LEVELS = {
    "foundation": 2.0,   # accurate and deliberate; nothing is being guessed
    "fluent":     1.2,   # recalled, not computed
    "automatic":  0.8,   # Zetamac 50+ territory
    "elite":      0.6,   # Optiver 80-in-8 territory
}

DEFAULT_LEVEL = "fluent"

ORDER = ["foundation", "fluent", "automatic", "elite"]


def describe():
    return "  " + "\n  ".join(
        f"{name:<11} {LEVELS[name]:.1f}s   {note}"
        for name, note in [
            ("foundation", "first pass - accurate and deliberate"),
            ("fluent", "recalled, not computed"),
            ("automatic", "Zetamac 50+ territory"),
            ("elite", "Optiver 80-in-8 territory"),
        ]
    )
