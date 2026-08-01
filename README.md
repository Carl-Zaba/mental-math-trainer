# Mental Math Fact Trainer

Terminal flashcard trainer for building fast retrieval of basic math facts,
with response-time-based spaced repetition. No dependencies — just Python 3.

**Answers submit the instant you type the last digit. No Enter key.**

## Quick start

```bash
drill
```

That is it. An alias in `~/.zshrc` points `drill` at this folder, so it
works from any directory. The full path still works if you need it:

```bash
"/Users/carl/Desktop/Mental Math Training/drill"
```

**Your level is remembered.** Pass `--level` once and every later bare
`drill` keeps using it, so there is nothing to retype. Check which one is
active in the header line the drill prints, or in `settings.json`.

## Commands

```bash
drill                                   # 2-minute session, default level
drill --minutes 5                       # longer session
drill --level automatic                 # Zetamac 50+ threshold
drill --decks multiplication subtraction division
drill --threshold 0.9                   # explicit seconds
drill --minutes 0 --cards 50            # cap by cards instead of time
drill sprint                            # 120s Zetamac-style scored run
drill stats                             # mastery + trouble facts
drill levels                            # show the speed ladder
drill reset                             # wipe progress
```

Sessions are capped at **2 minutes** by default. Use `--minutes` to change
it, or `--minutes 0 --cards N` to go back to a card count. Whichever cap
is hit first ends the session, and the clock is only checked between
cards — you are never cut off mid-problem.

Decks: `multiplication`, `subtraction`, `addition`, `division`, or `all`.
Default decks are multiplication + subtraction.

## Typing model

- Type digits; the answer commits automatically at full length.
- Backspace fixes an **earlier** digit. It cannot fix the last one — that
  keystroke commits the answer. This is deliberate: a wrong answer of the
  right length ("62" for 63) must register as wrong, or the learning list
  never sees your actual errors.
- Esc or Ctrl+C quits. Arrow keys are ignored.
- Keystrokes typed *before* a prompt appears are discarded, so mashing keys
  between cards cannot fake a fast time.
- `--enter` forces old-style line input if you ever need it.

## Speed ladder

| Level | Threshold | Meaning |
|---|---|---|
| `foundation` | 2.0s | first pass — accurate and deliberate |
| `fluent` | 1.2s | recalled, not computed (**default**) |
| `automatic` | 0.8s | Zetamac 50+ territory |
| `elite` | 0.6s | Optiver 80-in-8 territory |

These are wall-clock times from prompt to last keystroke, so each includes
reading the problem (~0.2s) and typing (~0.15s/digit). Pure recall is
roughly the threshold minus 0.4s. See `levels.py` for the derivation.

## How the scheduling works

- **Order is reshuffled every session.** Facts you have struggled with tend
  to come earlier, but only as a probabilistic nudge — no two sessions open
  the same way, and quitting early does not make the next session replay the
  same cards.
- **`7 x 9` and `9 x 7` are separate facts** with separate progress, as are
  `14 - 8` and `14 - 6`. Mastering one does not retire the other. That is
  why multiplication is 144 facts rather than 78: commutativity is a fact
  about arithmetic, not about recall speed, and the two directions really do
  come back at different speeds until both are drilled.
- **Fast + correct** (under threshold) builds a streak. After `--streak`
  fast answers in a row (default 3), the fact is **mastered** and retired
  from the learning list.
- **Wrong** puts the fact into a short recovery sequence: it comes back
  after 2 cards, then 6, then rejoins the normal 15 rotation. A correct
  retrieval soon after an error is what keeps the wrong association from
  setting — a printed correction cannot do that, because by the time it is
  on screen the next prompt already has your attention. Missing it again
  restarts the sequence.
- A wrong answer also holds the next prompt for 0.7s so the correction
  actually registers. Disable with `--error-pause 0`. Pause time is
  excluded from the session clock.
- **Per-card feedback is off by default** (`--feedback errors`): correct
  answers get no commentary — the drill is just prompt after prompt, like
  the real test — and results wait for the end-of-session summary
  (including your missed and slowest facts). Only a miss interrupts, with
  its correction. `--feedback none` silences even that (corrections then
  appear only in the summary, and the error pause is skipped);
  `--feedback full` restores the old per-card readout.
- **Single-problem display.** Each answered card is erased before the next
  prompt draws, so every problem appears in the same screen position (no
  eye travel) and nothing stays visible to look answers up from. This
  matters for correctness, not just feel: a missed fact returns 2 cards
  later, and with scrolling history its printed correction would still be
  on screen — "recall" by reading. Same for commutative pairs (`9 x 7`
  arriving while `7 x 9 = 63` is visible). `--scroll` restores the old
  accumulating history.
- **Slow but correct** resets the streak and resurfaces ~8 cards later;
  **fast** resurfaces ~15 later.
- **Mastered facts come back on an expanding schedule** (spaced retrieval):
  first retention check ~1 day after mastery, then 2, 4, 8… days, capped at
  60, doubling each time a check is passed at (or past) its due date. Up to
  8 due checks are mixed into each drill, most overdue first; a mastered
  fact that is not yet due is not shown at all. Answer a check slow or
  wrong and the fact is demoted to the learning list and the schedule
  restarts at 1 day. Passing a fact early (e.g. it came up in a sprint)
  leaves its schedule unchanged — credit requires the spacing.
- Mastery persists in `progress.json`.

## Suggested progression

Several short sessions a day beat one long one. Speed training degrades
fast with fatigue — the thing you are drilling is exactly the thing that
gets worse when you are tired — and spacing the reps out is what moves
facts into long-term retrieval. Three 2-minute sessions is better practice
than one 6-minute session.

1. `drill --level foundation` until multiplication + subtraction are all
   mastered and accuracy is ~100%.
2. `drill --level fluent` — mastered facts get demoted as soon as they
   come back slow in maintenance checks, so the bar ratchets up on its own.
3. Add `--decks multiplication subtraction division addition`.
4. `drill --level automatic`. When most facts hold at 0.8s, your Zetamac
   ceiling is set by multi-digit technique, not fact retrieval.
5. `--level elite` before an Optiver-style test.
6. `drill sprint` weekly to track your Zetamac-equivalent score.

## Adding new decks (fractions, decimals, percentages…)

In `decks.py`, write a generator returning `Fact` objects and register it in
the `DECKS` dict. Answers are compared as exact strings and auto-submit uses
the answer's length, so anything typeable works — e.g.
`Fact("frac:7/8+3/4", "7/8 + 3/4", "13/8", "fractions")`. The scheduler and
CLI pick up new decks automatically.

## Note reading trainer (sheet music)

Same engine, different facts: `notedrill` drills naming notes on the
treble and bass staff — the "times tables" of sight reading. The staff is
drawn in the terminal (each line and space is one row, the note is a `●`)
and the answer is a single keypress, a–g, submitting instantly.

```bash
notedrill                               # 2-minute session, treble + bass + middle
notedrill treble                        # one clef at a time
notedrill grand                         # every card on the grand staff
notedrill treble bass grand             # bare words combine freely
notedrill trouble                       # your worst notes, from your own stats
notedrill ledger                        # both ledger decks (also: triads, all)
notedrill sprint bass                   # 60s scored run, one clef
notedrill stats                         # mastery + trouble notes
notedrill --level automatic             # tighten the speed bar
```

`trouble` is not a fixed deck: it is rebuilt from your progress file
each run, taking the 8 worst unmastered notes (`--trouble-n` to change
the count) ranked by average time weighted by miss rate, so a note that
is slow *and* error-prone outranks one that is merely slow. Notes with
fewer than 6 attempts are excluded — with less than that an average is
noise, and a barely-seen note looks the same as a hard one. Combine it
with anything (`notedrill core trouble`).

Deck names, `grand`, and shortcuts (`ledger`, `triads`, `all`) work as
plain words — no `--decks` needed. After a session's summary, **Enter
starts the next session immediately**; any other key stops. Same for
back-to-back sprints.

Decks: `core` (middle C position, F3–G4 — the 10 notes around both
thumbs on middle C; the recommended starting deck, small enough that
each note repeats often per session), `treble` (E4–F5, 9 notes),
`bass` (G2–A3, 9 notes),
`middle` (the gap between the staves: D4 and middle C under treble, B3
and middle C over bass — in the default mix because that zone is where
the hands meet and it anchors bass reading to the middle-C landmark),
`treble-ledger` (middle C, D below; G, A above),
`bass-ledger` (E, F below; B, middle C above),
`treble-triads` / `bass-triads` (root-position triads — three stacked
notes, answer typed bottom-to-top, e.g. `ceg`; submits on the third key),
and the far-ledger decks (`extended` shortcut): `treble-high` (B5–G6),
`treble-low` (B3–D3), `bass-high` (D4–B4), `bass-low` (D2–F1) — out to
the fourth ledger line each way, which is where printed music stops and
8va/8vb markings take over. The staff drawing grows to fit whichever
decks are in the session and every intermediate ledger line is drawn,
as in engraved music.

`--grand` draws every card on the grand staff (both staves, like real
piano music), so part of the task becomes judging which staff the note
is on. Works with any deck and needs a terminal ~30 rows tall. Progress
is per-note, not per-display-mode, so it carries over.

Everything else works like the math drill — same streak/mastery/demotion
engine, same recovery gaps after a miss, same fixed-position single-card
display — with two deliberate differences:

- **Tighter speed ladder** (answers are one keystroke, so nearly all the
  time is recognition): foundation 1.5s, fluent 1.0s (default),
  automatic 0.7s, elite 0.5s.
- **Misses are expensive.** A clean note retires after 3 fast answers in
  a row, but a note you have *ever* missed needs 10 in a row
  (`--lapse-streak`). One mistake means the association is shaky, and
  three quick answers right after seeing the correction prove little.

A miss flashes the correction with the note's position ("✗ E — treble
line 1"). Progress lives in its own `notes-progress.json`; your saved
level in `notes-settings.json` — the two trainers never touch each
other's stats.

### MIDI keyboard input

`--midi` answers by playing the note on a USB MIDI keyboard instead of
typing its letter — notation → key is the actual sight-reading mapping,
and it tests octave accuracy, which typing can't:

```bash
notedrill midi                          # list ports + echo-test the keyboard
notedrill treble --midi                 # play the answers
notedrill triads --midi                 # play whole chords, any order
notedrill --midi --any-octave           # letter-only matching (small keyboards)
notedrill stats --midi                  # the MIDI progress pool
```

Exact pitch is required by default (E4 on the card = the E above middle
C). `--any-octave` relaxes that for keyboards too small to span a deck.
Better for small keyboards: declare the span once with `--range C3:C5`
and exact-pitch sessions only deal cards you can physically reach (the
setting is remembered; `--range off` clears it). To drill the notes
outside the span, octave-shift the keyboard and pass the shifted range
for that session (e.g. shift down ⇒ `--range C2:C4` picks up the low
bass notes).
Chords need every pitch right but accept any order. MIDI progress lives
in its own pool (`notes-midi-progress.json`) because notation→key and
notation→letter are different skills. Wrong-octave and black-key presses
count as misses. Needs `mido` + `python-rtmidi`
(`python3 -m pip install --user --break-system-packages mido python-rtmidi`);
typed mode works without them.

Suggested progression: `--decks treble` at foundation until mastered,
add `bass`, then the ledger decks, then ratchet the level. Mnemonics
(treble lines Every Good Boy Does Fine / spaces FACE; bass lines Good
Boys Do Fine Always / spaces All Cows Eat Grass) are fine to lean on at
foundation speed — at 0.8s they are too slow, which is the point: the
threshold forces direct recognition, same as with math facts.

## Files

| File | Role |
|---|---|
| `trainer.py` | CLI and drill/sprint loops (math) |
| `notes.py` | CLI and drill/sprint loops (sheet music) |
| `keyio.py` | raw keyboard input, auto-submit |
| `decks.py` | math fact generators |
| `staffdecks.py` | note facts + terminal staff rendering |
| `scheduler.py` | timing, mastery, queue order (shared) |
| `levels.py` | speed thresholds and their derivation (shared) |
| `progress.json` | saved math progress |
| `notes-progress.json` | saved note progress |
