#!/usr/bin/env python3
"""Check every arithmetic claim in the playbook, and re-check them in the built PDF.

Two passes, because they catch different failures:
  1. the rules, evaluated from first principles (does x50 really halve once?)
  2. the extracted PDF text, scanned for any complete equation (did a typo
     survive into the page?)
"""

import re
import subprocess
import sys


def rules():
    """Each rule, executed as the document describes it."""
    checks = []
    add = checks.append

    # Stage 1 - subtraction
    add(("split      149-93", 149 - 93, (149 - 90) - 3))
    add(("round up   149-96", 149 - 96, (149 - 100) + 4))

    # Stage 2 - zero shifters
    add(("x5         68x5", 68 * 5, (68 // 2) * 10))
    add(("/5         340/5", 340 // 5, (340 * 2) // 100 * 10 + (340 * 2) % 100 // 10))
    add(("/4         152/4", 152 // 4, 152 // 2 // 2))

    # Stage 3 - give-back, general and special
    for a, b in [(6, 73), (7, 78), (9, 62), (12, 68), (8, 76), (14, 9), (13, 9), (62, 11)]:
        small, big = (a, b) if a < b else (b, a)
        if small in (9, 11):                       # round the small factor to 10
            step = 10 - small                      # +1 for 9, -1 for 11
            via = big * 10 - step * big
        elif big % 10 <= 5:                        # split
            via = small * (big // 10 * 10) + small * (big % 10)
        else:                                      # round the 2-digit one up
            up = 10 - big % 10
            via = small * (big + up) - up * small
        add((f"give-back  {a}x{b}", a * b, via))

    # Stage 4 - the 100 family
    add(("x50        46x50", 46 * 50, (46 // 2) * 100))
    add(("x25        36x25", 36 * 25, (36 // 2 // 2) * 100))
    add(("/50        1400/50", 1400 // 50, 1400 * 2 // 100))
    add(("/25        900/25", 900 // 25, 900 * 2 * 2 // 100))

    # Stage 5 - double and halve
    add(("D&H        14x35", 14 * 35, (14 // 2) * (35 * 2)))

    # Stage 6 - anchor and mop up
    for tot, div in [(609, 7), (432, 6), (536, 8), (693, 9)]:
        anchor = (tot // div) // 10 * 10
        left = tot - anchor * div
        assert left < div * 10 and left % div == 0, (tot, div, left)
        add((f"anchor     {tot}/{div}", tot // div, anchor + left // div))

    # the two Day 12 division misses, and why the leftover check catches them
    assert 60 * 8 > 424, "424/8 anchored at 60 must overshoot"
    assert (360 - 80 * 4) >= 4 * 10, "360/4 anchored at 80 must leave too much"

    bad = [c for c in checks if c[1] != c[2]]
    for name, right, via in checks:
        print(f"  {'ok ' if right == via else 'BAD'} {name:22s} = {right:<6d} via rule {via}")
    return bad


def pdf_equations(path):
    """Every equation CHAIN in the rendered PDF, re-evaluated.

    Chains matter: the document writes `6 x 73 = 420 + 18 = 438`, where every
    segment must agree. Checking `a op b = c` pairwise would read "6 x 73 = 420"
    out of that and report a false failure, so segments are evaluated whole.
    """
    txt = subprocess.run(["pdftotext", "-layout", path, "-"],
                         capture_output=True, text=True, check=True).stdout
    flat = (txt.replace("−", "-").replace("–", "-").replace("×", "*")
               .replace("÷", "/").replace("x ", "* ").replace(" x", " *"))
    # a chain is 2+ arithmetic segments joined by '='
    chain = re.compile(r"\d[\d\s+\-*/()]*(?:=\s*\d[\d\s+\-*/()]*)+")
    n, bad = 0, []
    for m in chain.finditer(flat):
        segs = [s.strip() for s in m.group(0).split("=")]
        segs = [s for s in segs if s and re.fullmatch(r"[\d\s+\-*/()]+", s)]
        # The first segment must actually compute something. Without this, a
        # comma-broken line like "... = 49, then + 4 = 53" yields the fragment
        # "4 = 53", which is not a claim the document makes.
        if len(segs) < 2 or not re.search(r"[+\-*/]", segs[0]):
            continue
        try:
            vals = [eval(s.replace("/", "//")) for s in segs]  # noqa: S307
        except (SyntaxError, ZeroDivisionError, TypeError):
            continue
        n += 1
        if len(set(vals)) != 1:
            bad.append((m.group(0).strip(), vals))
    return n, bad, txt


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "playbook.pdf"
    print("pass 1 - rules executed as described:")
    bad = rules()
    print(f"\npass 2 - equations extracted from {path}:")
    n, bad2, txt = pdf_equations(path)
    print(f"  {n} complete equations found, {len(bad2)} wrong: {bad2}")
    missing = [s for s in ("Stage 0", "Stage 1", "Stage 2", "Stage 3",
                           "Stage 4", "Stage 5", "Stage 6",
                           "Quick decision table", "free error checks",
                           "actually happened") if s not in txt]
    print(f"  sections present: {'all' if not missing else 'MISSING ' + str(missing)}")
    box = txt.count("�") + txt.count("■")
    print(f"  missing-glyph boxes: {box}")
    ok = not bad and not bad2 and not missing and box == 0
    print("\nPASS" if ok else "\nFAIL")
    sys.exit(0 if ok else 1)
