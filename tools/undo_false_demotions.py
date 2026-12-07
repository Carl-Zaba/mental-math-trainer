#!/usr/bin/env python3
"""
Undo the 6 false demotions from the 17 Aug audit.

The audit's --apply demoted 13 facts. Six of them were not arithmetic misses,
they were adjacent-key typos on the numpad:

    2 x 8  -> 26   (1.66s)     3 x 6  -> 28   (3.57s)
    3 - 2  -> 5    (0.26s)     3 x 5  -> 25   (1.03s)
    12 - 8 -> 8    (2.86s)     12 - 5 -> 8    (1.36s)

Left demoted on purpose:
    6 x 6 -> 42, 8 x 6 -> 42        genuine misses
    10 x 2  timeout                  blank, unclassifiable - a week of extra
                                     reps on 10 x 2 costs nothing
    16-8, 6x5, 9x8, 17-9             right but slow twice: a legitimate
                                     repeat-slow demotion, by design

Restores each fact's exact pre-audit state from progress.json.bak-audit.
Run from anywhere:  python3 undo_false_demotions.py
Add --dry-run to see what it would do without writing.
"""
import json
import shutil
import sys
from pathlib import Path

def find_trainer():
    """Walk up from this file (and from the cwd) looking for trainer/progress.json."""
    starts = [Path(__file__).resolve().parent, Path.cwd().resolve()]
    for start in starts:
        for d in [start, *start.parents]:
            for cand in (d / "trainer", d):
                if (cand / "progress.json").is_file():
                    return cand
    sys.exit("Could not find trainer/progress.json. Run this from the "
             "project folder, or pass the path:\n"
             "  python3 undo_false_demotions.py /path/to/trainer")


TRAINER = (Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("-")
           else find_trainer())
LIVE = TRAINER / "progress.json"
BACKUP = TRAINER / "progress.json.bak-audit"

FALSE_DEMOTIONS = [
    "mul:2x8", "mul:3x6", "sub:3-2", "mul:3x5", "sub:12-8", "sub:12-5",
]

dry = "--dry-run" in sys.argv


def facts(blob):
    return blob["facts"] if "facts" in blob else blob


def main():
    for p in (LIVE, BACKUP):
        if not p.exists():
            sys.exit(f"not found: {p}\nRun this from the project root.")

    live_blob = json.loads(LIVE.read_text())
    back_blob = json.loads(BACKUP.read_text())
    live, back = facts(live_blob), facts(back_blob)

    restored, skipped = [], []
    for fid in FALSE_DEMOTIONS:
        if fid not in back:
            skipped.append((fid, "absent from backup"))
            continue
        if back[fid].get("mastered") is not True:
            skipped.append((fid, "was not mastered pre-audit - nothing to undo"))
            continue
        if live.get(fid, {}).get("mastered") is True:
            skipped.append((fid, "already mastered - already undone?"))
            continue
        live[fid] = json.loads(json.dumps(back[fid]))  # exact pre-audit state
        restored.append(fid)

    for fid in restored:
        print(f"  restore  {fid:<10} -> mastered, pre-audit interval")
    for fid, why in skipped:
        print(f"  skip     {fid:<10} ({why})")

    if not restored:
        print("\nNothing to do.")
        return

    if dry:
        print(f"\n--dry-run: {len(restored)} would be restored, nothing written.")
        return

    safety = LIVE.with_suffix(".json.bak-undo")
    shutil.copy2(LIVE, safety)
    LIVE.write_text(json.dumps(live_blob, indent=2))

    total = sum(1 for v in live.values()
                if isinstance(v, dict) and v.get("mastered"))
    print(f"\nRestored {len(restored)}. Mastered count now {total}.")
    print(f"Previous state saved to {safety.name} if you want to reverse this.")


if __name__ == "__main__":
    main()
