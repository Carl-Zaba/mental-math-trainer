# Mental Math Fact Trainer

Terminal flashcard trainer for building fast retrieval of basic math facts,
with response-time-based spaced repetition. No dependencies — just Python 3.

**Answers submit the instant you type the last digit. No Enter key.**

<p align="center">
  <img src="docs/demo.gif" width="760" alt="A 12-card drill: problems answered as they appear, one miss corrected by retyping the equation, then the session summary">
</p>

## Quick start

```bash
./drill
```

To run it from any directory, add an alias:

```bash
echo "alias drill='\"$PWD/drill\"'" >> ~/.zshrc && source ~/.zshrc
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
drill sub                               # subtraction atoms: 11-4, 110-40, 70-3, 72-5
drill sub teens tenscross               # just those layers
drill add                               # addition only
drill mult                              # multiplication only
drill div                               # division only
drill weak                              # zetamac rules, only the types you miss most
drill weak S4 S2                        # just those types (A1-D4, see the training guide)
drill weak --show                       # which types it picked and why
drill weak D3 --by 6                    # one divisor only: x / 6 with 2-digit answers
drill focus                             # auto: costliest types (lost/run), one type per 60s block
drill focus --show                      # the current ranking, no run
drill focus sub                         # open the picker on your costliest sub type (or S4)
                                        # before each block: ←/→ flip types, Enter start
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

The sheet music note trainer that used to live here is now its own
project: https://github.com/Carl-Zaba/sheet-music-trainer

## Files

| File | Role |
|---|---|
| `trainer.py` | CLI and drill/sprint loops |
| `keyio.py` | raw keyboard input, auto-submit |
| `decks.py` | fact generators |
| `scheduler.py` | timing, mastery, queue order |
| `levels.py` | speed thresholds and their derivation |
| `progress.json` | your saved progress |
