#!/usr/bin/env python3
"""Build playbook.pdf — every technique, ordered by the sequence to master them in.

Ordering principle: dependency order. Nothing appears before the things it is
built out of. This is deliberately NOT the training order in day-plan.md — see
the note in section 0 of the document.

Every worked example in this file is checked by verify_playbook.py before the
PDF is written, so a typo in a rule cannot reach the page.
"""

import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Frame, KeepTogether, PageTemplate,
    Paragraph, Table, TableStyle,
)

INK = colors.HexColor("#1a1a1a")
MUTED = colors.HexColor("#6b6b6b")
RULE = colors.HexColor("#d4d4d4")
BAND = colors.HexColor("#f2f0ec")
FLAG = colors.HexColor("#9a3412")

ss = getSampleStyleSheet()


def style(name, **kw):
    kw.setdefault("fontName", "Helvetica")
    kw.setdefault("textColor", INK)
    return ParagraphStyle(name, parent=ss["Normal"], **kw)


TITLE = style("t", fontName="Helvetica-Bold", fontSize=22, leading=26, spaceAfter=2)
SUB = style("s", fontSize=10.5, leading=14, textColor=MUTED, spaceAfter=16)
STAGE = style("st", fontName="Helvetica-Bold", fontSize=14, leading=17,
              spaceBefore=16, spaceAfter=1)
STAGEWHY = style("sw", fontSize=9.5, leading=13, textColor=MUTED, spaceAfter=9)
H = style("h", fontName="Helvetica-Bold", fontSize=11, leading=14,
          spaceBefore=10, spaceAfter=3)
BODY = style("b", fontSize=10, leading=14.5, spaceAfter=6, alignment=TA_LEFT)
CODE = style("c", fontName="Courier", fontSize=9.5, leading=13.5,
             leftIndent=10, spaceBefore=3, spaceAfter=7)
NOTE = style("n", fontSize=9.5, leading=13, textColor=FLAG,
             leftIndent=10, spaceBefore=2, spaceAfter=8)
CELL = style("cell", fontSize=9, leading=12)
CELLB = style("cellb", fontName="Helvetica-Bold", fontSize=9, leading=12)


def para(t, s=BODY):
    return Paragraph(t, s)


def code(lines):
    return Paragraph("<br/>".join(lines).replace(" ", "&nbsp;"), CODE)


CODE_SPAN = re.compile(r"`([^`]+)`")


def mono(text):
    """`backticks` -> Courier, inline.

    Was whole-cell before, which only worked when the cell was nothing but
    code; a mixed cell like "`46 x 50` halved twice" kept its backticks on the
    page. Inline substitution handles both.
    """
    return CODE_SPAN.sub(
        lambda m: f"<font face='Courier' size='8.5'>"
                  f"{m.group(1).replace(' ', '&nbsp;')}</font>", text)


def lookup(rows, widths, header=True):
    data = []
    for i, r in enumerate(rows):
        st = CELLB if (header and i == 0) else CELL
        data.append([Paragraph(mono(c), st) for c in r])
    t = Table(data, colWidths=widths, hAlign="LEFT")
    st = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE),
    ]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), BAND),
               ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED)]
    t.setStyle(TableStyle(st))
    return t


def stage(n, title, why):
    """A stage heading that cannot be orphaned.

    CondPageBreak pushes to a new page when under ~2in remains, so a heading is
    never the last thing on a page with its content overleaf."""
    return [CondPageBreak(2.0 * inch),
            KeepTogether([Paragraph(f"Stage {n} &nbsp;&middot;&nbsp; {title}", STAGE),
                          Paragraph(why, STAGEWHY)])]


def decorate(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(0.9 * inch, 0.55 * inch, "Mental Math Playbook")
    canvas.drawRightString(LETTER[0] - 0.9 * inch, 0.55 * inch, str(doc.page))
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.4)
    canvas.line(0.9 * inch, 0.75 * inch, LETTER[0] - 0.9 * inch, 0.75 * inch)
    canvas.restoreState()


def build(path):
    doc = BaseDocTemplate(path, pagesize=LETTER,
                          leftMargin=0.9 * inch, rightMargin=0.9 * inch,
                          topMargin=0.85 * inch, bottomMargin=0.9 * inch,
                          title="Mental Math Playbook",
                          author="Mental Math Training")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=decorate)])
    doc.build(story())


def story():
    S = []
    W = LETTER[0] - 1.8 * inch

    S.append(para("The Playbook", TITLE))
    S.append(para("Every technique, in the order to master them &mdash; "
                  "current through Day 12", SUB))

    # ---------------------------------------------------------------- 0
    S.append(para("How to read this", H))
    S.append(para(
        "The order here is <b>dependency order</b>: nothing appears before the things it is "
        "built out of. It is deliberately not the same as the day-by-day order in "
        "<font face='Courier' size='9'>day-plan.md</font>, which sequences by what is most "
        "urgent for the score. Division is Stage 6 here because it needs everything else "
        "solid first &mdash; and it is also the biggest thing costing you points right now. "
        "Both are true. Train in day-plan order; judge whether a technique is <i>ready</i> "
        "in this order."))
    S.append(para(
        "Each stage says what the rule is, when to reach for it, and where you actually "
        "stand on it as of Day 12."))

    S.append(para("The one principle that decides everything else", H))
    S.append(para(
        "<b>Count the numbers you have to HOLD, not the steps you have to do.</b>"))
    S.append(para(
        "<font face='Courier' size='9'>36 &times; 25 -&gt; 18 -&gt; 9 -&gt; 900</font> is "
        "three motions, but there is exactly one number in your head the whole way. Compare "
        "<font face='Courier' size='9'>36 &times; 20 + 36 &times; 5</font>: fewer steps, but "
        "you must hold 720 while working out 180. <b>That holding is where the freeze "
        "lives.</b> A longer chain with nothing stored beats a short one with a number "
        "parked in memory."))
    S.append(para(
        "One refinement, from Day 9: holding a number is only dangerous while you "
        "<i>think</i>. <font face='Courier' size='9'>560 &minus; 14</font> parks 560, and "
        "that is fine, because 2 &times; 7 is a reflex rather than a computation."))


    # ---------------------------------------------------------------- Stage 0
    S += stage(0, "The atoms",
               "Recall, never computed. Everything downstream is built out of these, so a "
               "shaky atom does not cause a local slip &mdash; it takes down a whole family "
               "at once. Day 11 proved it: one bad halving of 36 produced three wrong "
               "answers in different problems.")
    S.append(lookup([
        ["atom", "what it is", "where you stand (Day 12)"],
        ["Add / subtract facts to 18", "e.g. 15 &minus; 7, 8 + 6",
         "91 of 100 mastered. The tail is the across-ten ones: 15&minus;7, 11&minus;4."],
        ["The 12 &times; 12 table", "both orientations &mdash; 7&times;9 and 9&times;7 are "
         "stored and retrieved separately",
         "103 of 144. The &times;12 row is slow. 12&times;7 is <i>miswired</i> to 86, not "
         "merely slow &mdash; it needs saying aloud, not more reps."],
        ["Halves and doubles, 2&ndash;99", "half of 74, double 38",
         "Single digits cleared today (99%, 0 timeouts) but on massed practice, so treat as "
         "provisional. Two-digit halves still have no clean measurement."],
    ], [1.55 * inch, 2.1 * inch, W - 3.65 * inch]))
    S.append(para(
        "<b>The boundary:</b> finite and recurring &rarr; memorize. Infinite and composite "
        "&rarr; calculate. The memorize bucket is only about 200 atoms. Everything else "
        "&mdash; 9&times;73, 152&minus;67, 609&divide;7 &mdash; is calculation built on "
        "them. Fast calculation is the <i>product</i> of automated atoms, not a rival to it.",
        BODY))

    # ---------------------------------------------------------------- Stage 1
    S += stage(1, "Running the operation",
               "No choice to make here. This is not a shortcut, it is how the operation gets "
               "done at all.")

    S.append(para("1.1 &nbsp; Add left to right", H))
    S.append(para("No mental stack, no carry. There is no decision."))

    S.append(para("1.2 &nbsp; Subtract: split, or round up and give back", H))
    S.append(para(
        "<b>Never round the subtracted number DOWN.</b> That is the whole reason the repair "
        "direction used to be confusing. If you never round down, the repair is always an "
        "addition, and there is no direction left to remember."))
    S.append(lookup([
        ["ones digit of the number being subtracted", "move"],
        ["0 &ndash; 5", "<b>Split.</b> Subtract the tens, then the ones. Only ever subtract. "
                        "No repair at all."],
        ["6 &ndash; 9", "<b>Round up</b> to the next ten, subtract, then <b>add</b> the "
                        "difference back."],
    ], [2.3 * inch, W - 2.3 * inch]))
    S.append(code(["149 - 93     split:     149 - 90 = 59,   then - 3 = 56",
                   "149 - 96     round up:  149 - 100 = 49,  then + 4 = 53"]))
    S.append(para(
        "<b>Live bug (Day 12).</b> 149 &minus; 96 came out 63. That is split's first step "
        "(149 &minus; 90 = 59) followed by round-up's repair (+4) &mdash; the two methods "
        "spliced. Pick the move before you start, name it, then run it to the end.", NOTE))

    # ---------------------------------------------------------------- Stage 2
    S += stage(2, "The zero-shifters",
               "One move each, built straight on the halves and doubles from Stage 0. "
               "Learn these before anything with a give-back in it, because they involve no "
               "repair step to get backwards.")
    S.append(lookup([
        ["rule", "move", "example"],
        ["&times; 5", "halve, then add a zero <i>(halve first &mdash; never halve a big "
                      "number)</i>", "`68 x 5 -> 34 -> 340`"],
        ["&divide; 5", "double, then drop a zero", "`340 / 5 -> 680 -> 68`"],
        ["&divide; 4", "halve twice", "`152 / 4 -> 76 -> 38`"],
    ], [0.7 * inch, 2.7 * inch, W - 3.4 * inch]))


    # ---------------------------------------------------------------- Stage 3
    S += stage(3, "The give-back rule",
               "The general engine, and the most valuable single rule in the set. Learn it "
               "as one rule; the famous special cases fall out of it. Learning them "
               "separately is exactly what caused the x9 bug that is still live.")
    S.append(para(
        "Same shape as subtraction, picked off the ones digit of the 2-digit number:"))
    S.append(lookup([
        ["ones digit", "move"],
        ["0 &ndash; 5", "<b>Split.</b> Tens, then ones. "
                        "<font face='Courier' size='8.5'>6 x 73 = 420 + 18 = 438</font>"],
        ["6 &ndash; 9", "<b>Round up</b> to the next ten, then give back. "
                        "<font face='Courier' size='8.5'>7 x 78 -&gt; 560 - 14 = 546</font>"],
    ], [1.0 * inch, W - 1.0 * inch]))

    S.append(para("How much do you give back?", H))
    S.append(para("<b>(how far you rounded) &times; (the other number)</b>"))
    S.append(code([
        " 9 x 62    rounded 9 up by 1     ->  620 - (1 x 62)  =  620 - 62  =  558",
        " 7 x 78    rounded 78 up by 2    ->  560 - (2 x 7)   =  560 - 14  =  546",
        "12 x 68    rounded 68 up by 2    ->  840 - (2 x 12)  =  840 - 24  =  816",
        " 8 x 76    rounded 76 up by 4    ->  640 - (4 x 8)   =  640 - 32  =  608",
    ]))

    S.append(para("Which direction do you give it back?", H))
    S.append(para(
        "<b>Never stored.</b> One sentence covers subtraction and multiplication both: "
        "<i>I took too much, so I give it back.</i> Derive it each time from &ldquo;too big "
        "or too small?&rdquo; &mdash; half a second, and it cannot come out backwards."))
    S.append(lookup([
        ["you rounded up in&hellip;", "your answer is&hellip;", "so give back by&hellip;"],
        ["subtraction", "too <b>small</b>", "<b>adding</b>"],
        ["multiplication", "too <b>big</b>", "<b>subtracting</b>"],
    ], [1.7 * inch, 1.7 * inch, W - 3.4 * inch]))

    S.append(para("Which number do you round?", H))
    S.append(para(
        "The 2-digit one, up to a ten &mdash; <i>unless</i> the small factor is 9 or 11, in "
        "which case round that to 10 instead. Which gives you the special cases free:"))
    S.append(lookup([
        ["special case", "what it really is", "example"],
        ["&times; 9", "round the 9 up to 10, give back one of the other number",
         "`62 x 9 -> 620 - 62 = 558`"],
        ["&times; 11", "round the 11 down to 10, add one of the other number",
         "`62 x 11 -> 620 + 62 = 682`"],
    ], [1.0 * inch, 2.7 * inch, W - 3.7 * inch]))
    S.append(para(
        "<b>Live bug (Day 12).</b> 14 &times; 9 and 13 &times; 9 both missed &mdash; the "
        "only two-digit &times; 9 cores in the set, 2 for 2 wrong. This is the Day 8 "
        "&ldquo;adjust by the 9 instead of the big number&rdquo; bug resurfacing inside a "
        "bigger problem. The general rule above is the cure: 14 &times; 9 is 140 &minus; "
        "(1 &times; 14) = 126. Carry the general version and the special-case bug cannot "
        "come back.", NOTE))


    # ---------------------------------------------------------------- Stage 4
    S += stage(4, "The 100 family",
               "Chained halving and doubling. Needs Stage 0 halves genuinely solid, because "
               "the whole family is built out of them and nothing else.")
    S.append(para(
        "<b>25 is a quarter of 100. 50 is a half of 100.</b> That is the entire family. "
        "Multiplying shrinks the number (halve); dividing grows it (double). The <i>count</i> "
        "is just how far 25 or 50 is from 100 &mdash; one step for 50, two for 25."))
    S.append(lookup([
        ["rule", "move", "example"],
        ["&times; 50", "halve <b>once</b>, add two zeros", "`46 x 50 -> 23 -> 2300`"],
        ["&times; 25", "halve <b>twice</b>, add two zeros", "`36 x 25 -> 18 -> 9 -> 900`"],
        ["&divide; 50", "double <b>once</b>, drop two zeros", "`1400 / 50 -> 2800 -> 28`"],
        ["&divide; 25", "double <b>twice</b>, drop two zeros",
         "`900 / 25 -> 1800 -> 3600 -> 36`"],
    ], [0.8 * inch, 2.4 * inch, W - 3.2 * inch]))
    S.append(para(
        "<b>Say the count out loud before you move: &ldquo;fifty &mdash; one halve.&rdquo;</b> "
        "The step count is the persistent error in this family, in both directions: 46 "
        "&times; 50 halved twice (Day 9), 450 &divide; 50 doubled twice (Day 11). Note that "
        "&divide;25 scored 4/4 while &divide;50 scored 2/4 &mdash; the <i>simpler</i> rule is "
        "the broken one, because &divide;50 is where you have to remember to stop at one "
        "step.", NOTE))

    # ---------------------------------------------------------------- Stage 5
    S += stage(5, "Restructuring",
               "Changes the problem into an easier one rather than computing it. Needs the "
               "table and the halving atoms, so it sits after both.")
    S.append(para("5.1 &nbsp; Double-and-halve", H))
    S.append(para(
        "Doubling one factor and halving the other never changes the product. Halve the "
        "even one, double the one ending in 5 &mdash; fives double into tens, and tens are "
        "free. Repeat until one side is trivial."))
    S.append(code(["14 x 35   ->   7 x 70   =  490"]))
    S.append(para(
        "<b>When to reach for it:</b> one factor is even and the other ends in 5. That is "
        "the whole trigger."))
    S.append(para(
        "<b>This rule has NO zero rule.</b> The zeros come off the number in front of you: "
        "&times;30 has one zero, so the answer has one. That is what makes it different from "
        "Stage 4, which genuinely does say &ldquo;add two zeros&rdquo; &mdash; and that rule "
        "bleeds across. 12 &times; 30 is 360, not 3600. Read the zero, do not recall it.",
        NOTE))

    # ---------------------------------------------------------------- Stage 6
    S += stage(6, "The universal fallback",
               "Works on every division, which is why it comes last: it is what you use when "
               "no shortcut fits, and it carries the most load. Currently one of the two "
               "biggest costs on the clock.")
    S.append(para("6.1 &nbsp; Division is never division. It is &ldquo;&times; what?&rdquo;", H))
    S.append(para(
        "You never divide. You subtract once and read off two multiplication facts."))
    S.append(lookup([
        ["step", "what you do"],
        ["1. Anchor", "&ldquo;How many 70s fit?&rdquo; That digit is the front of the answer."],
        ["2. Subtract", "Take the anchor off. What is left is always under 70."],
        ["3. Mop up", "The leftover is a 7&times; fact. Read it off."],
        ["4. Add", "Put the two pieces together."],
    ], [1.0 * inch, W - 1.0 * inch]))
    S.append(code([
        "609 / 7     how many 70s in 609?  8   ->  8 x 70 = 560",
        "            609 - 560 = 49",
        "            49 / 7 = 7",
        "            80 + 7 = 87",
    ]))
    S.append(para(
        "Step 1 gives you <b>80</b>, not 8 &mdash; &ldquo;eight 70s&rdquo; means eighty 7s. "
        "<b>Say it as &ldquo;eighty, remainder 49&rdquo;</b> and the place value cannot slip. "
        "It generalises to every divisor:"))
    S.append(code([
        "432 / 6     7 x 60 = 420,  leftover 12,  12/6 = 2   ->  70 + 2 = 72",
        "536 / 8     6 x 80 = 480,  leftover 56,  56/8 = 7   ->  60 + 7 = 67",
        "693 / 9     7 x 90 = 630,  leftover 63,  63/9 = 7   ->  70 + 7 = 77",
    ]))
    S.append(para(
        "<b>Live bug (Day 12).</b> Both division misses were the anchor off by one ten, in "
        "opposite directions &mdash; 424 &divide; 8 came out 63 (should be 53) and 360 "
        "&divide; 4 came out 80 (should be 90). The units digit was right both times, which "
        "means the method ran fine and only the anchor slipped. Both were catchable for free "
        "by the leftover check overleaf.", NOTE))


    # ---------------------------------------------------------------- lookup
    S.append(CondPageBreak(2.0 * inch))
    S.append(KeepTogether([para("Quick decision table", STAGE),
                           para("What you see, and what you reach for.", STAGEWHY)]))

    S.append(para("Subtraction", H))
    S.append(lookup([
        ["what you see", "move"],
        ["ones digit 0&ndash;5", "split &mdash; tens then ones, only ever subtracting"],
        ["ones digit 6&ndash;9", "round up, subtract, then add the difference back"],
    ], [1.6 * inch, W - 1.6 * inch]))

    S.append(para("Multiplication &mdash; check in this order", H))
    S.append(lookup([
        ["what you see", "move"],
        ["it is in the 12&times;12 table", "<b>recall it.</b> If you are computing it, that "
                                           "is a fact to drill, not a method to apply"],
        ["&times; 5", "halve, add a zero"],
        ["&times; 9 or &times; 11", "round to 10, give back one of the other number"],
        ["&times; 25 or &times; 50", "halve twice / halve once, add two zeros"],
        ["even &times; something ending in 5", "double-and-halve"],
        ["anything else", "give-back rule: split if ones 0&ndash;5, round up if 6&ndash;9"],
    ], [2.3 * inch, W - 2.3 * inch]))

    S.append(para("Division", H))
    S.append(lookup([
        ["what you see", "move"],
        ["&divide; 4", "halve twice"],
        ["&divide; 5", "double, drop a zero"],
        ["&divide; 25 or &divide; 50", "double twice / double once, drop two zeros"],
        ["anything else", "anchor and mop up"],
    ], [2.3 * inch, W - 2.3 * inch]))

    # ---------------------------------------------------------------- checks
    S.append(CondPageBreak(2.0 * inch))
    S.append(para("The free error checks", STAGE))
    S.append(para(
        "None of these cost time. They fall out of work you already did &mdash; which "
        "matters, because &ldquo;compute once, commit, move&rdquo; is still the rule and "
        "re-checking a clean answer invites the freeze. These are not re-checks; they are "
        "the numbers telling you something on the way past.", STAGEWHY))
    S.append(lookup([
        ["where", "the check"],
        ["Division", "The leftover must be <b>under (divisor &times; 10)</b> and <b>a "
                     "multiple of the divisor</b>. If it is not, the anchor was wrong "
                     "&mdash; step it, do not restart."],
        ["Subtraction", "The repair is <b>always an addition</b>. Subtracting twice means "
                        "you split, and there is no repair. Adding at the end means you "
                        "rounded up. Anything else is a blend."],
        ["Give-back", "You give back <b>(how far you rounded) &times; (the other "
                      "number)</b> &mdash; never the amount you rounded by on its own."],
        ["25 / 50 family", "Say the step count before you move. &ldquo;Fifty &mdash; one "
                           "halve.&rdquo;"],
        ["Double-and-halve", "Zeros come off the number, not from a rule. &times;30 is one "
                             "zero."],
    ], [1.25 * inch, W - 1.25 * inch]))
    S.append(code([
        "424 / 8  anchored at 60  ->  60 x 8 = 480, which overshoots 424.  Impossible.",
        "360 / 4  anchored at 80  ->  leftover 40, but it must be under 40.  One short.",
    ]))


    # ---------------------------------------------------------------- errors
    S.append(CondPageBreak(2.0 * inch))
    S.append(para("Errors that have actually happened", STAGE))
    S.append(para(
        "Yours, not textbook ones. A pattern that has fired once tends to fire again.",
        STAGEWHY))
    S.append(lookup([
        ["day", "error", "what it really was"],
        ["9", "`46 x 50` halved twice", "step count &mdash; &times;50 halves once"],
        ["11", "half of 36 -&gt; 13", "half of 30 read as 10, not 15. The carry dropped."],
        ["11", "`1400 / 50 -> 7`", "direction &mdash; dividing <b>doubles</b>"],
        ["11", "`450 / 50 -> 18`", "step count &mdash; doubled twice, used &divide;25's count"],
        ["11", "`12 x 7 -> 86`, three times in one session",
         "a stored wrong answer, not slowness. Needs re-encoding aloud."],
        ["12", "`149 - 96 -> 63`", "split's step spliced onto round-up's repair"],
        ["12", "`424 / 8 -> 63`", "anchor overshot by one ten"],
        ["12", "`360 / 4 -> 80`", "anchor one ten short"],
        ["12", "`12 x 30 -> 3600`", "&times;25's &ldquo;two zeros&rdquo; bleeding into "
                                    "double-and-halve"],
        ["12", "`14 x 9` and `13 x 9`", "two-digit &times; 9 &mdash; the Day 8 give-back bug, "
                                     "resurfaced"],
    ], [0.55 * inch, 1.85 * inch, W - 2.4 * inch]))
    S.append(para(
        "<b>The shape of almost all of them:</b> the method ran correctly and something "
        "<i>about</i> the method &mdash; a step count, a direction, a zero, which ten you "
        "are in &mdash; went wrong. Very few are arithmetic. That is why naming the move out "
        "loud before you start keeps working, and why the fix is almost never &ldquo;go "
        "slower.&rdquo;"))

    return S


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "playbook.pdf"
    build(out)
    print(f"wrote {out}")
