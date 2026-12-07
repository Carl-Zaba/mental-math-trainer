"""Character-at-a-time keyboard input with auto-submit.

Zetamac-style: the answer submits the instant you type the last character.
No Enter key, so keystroke count is the only input overhead.

Auto-submit fires when the typed buffer reaches the length of the expected
answer. That works for any fixed-length answer string, so future decks with
answers like "13/8" or "0.25" need no changes here. Because we know the
expected length, a wrong answer of the right length ("62" for 63) is caught
immediately rather than hanging until you type more.

Falls back to line-based input() when stdin is not a TTY (piped input,
CI, some IDE consoles), so the program still works everywhere.
"""

import os
import select
import sys
import time

try:
    import termios
    import tty
    HAVE_TERMIOS = True
except ImportError:  # Windows
    HAVE_TERMIOS = False

# Characters that may appear in an answer. Extend if a future deck needs
# more (e.g. a space for mixed numbers).
ANSWER_CHARS = set("0123456789./-")
DIGITS = set("0123456789")


def chars_for(expected):
    """The key set to accept for a given expected answer.

    Digits only when the answer is all digits, so a stray "." or "-" cannot
    consume a slot in the auto-submit length and submit a wrong answer early.
    This matters for the halves deck, where entry is digits-only ("185" for
    18.5) but the fingers still reach for the period out of habit — an inert
    key costs nothing, a counted one ends the card.
    """
    return DIGITS if all(c in DIGITS for c in expected) else ANSWER_CHARS


# Keys accepted when typing back a whole equation ("4 x 8 = 32") rather than
# just its answer. Deliberately loose: "x" and "*" both mean multiply, spaces
# are optional, and the caller normalises before comparing. A retype that
# rejects "4x8=32" for missing spaces would have you debugging punctuation
# instead of drilling. No "×" or "÷" — raw input is read a byte at a time, so
# a multi-byte character could never arrive intact anyway; the caller maps
# them when they turn up in a prompt string.
PHRASE_CHARS = DIGITS | set(" .+-*/=xX")

BACKSPACE = ("\x7f", "\x08")
ENTER = ("\r", "\n")
ESCAPE = "\x1b"
CTRL_C = "\x03"
CTRL_D = "\x04"

QUIT = object()     # sentinel returned when the user wants out
TIMEOUT = object()  # sentinel returned when the per-card cutoff expires


def raw_available():
    return HAVE_TERMIOS and sys.stdin.isatty()


class _Cbreak:
    """Put the terminal in cbreak mode: no line buffering, no echo, but
    Ctrl+C still raises KeyboardInterrupt and \\n still works on output."""

    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        tty.setcbreak(self.fd)
        return self

    def __exit__(self, *exc):
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        return False


def _peek_pending(fd, timeout=0.02):
    """True if more input is already waiting (an escape sequence, not a
    deliberate Esc press)."""
    r, _, _ = select.select([fd], [], [], timeout)
    return bool(r)


def _drain_escape(fd):
    """Consume the remainder of a terminal escape sequence."""
    while _peek_pending(fd, 0.005):
        try:
            if os.read(fd, 1) == b"":
                return
        except OSError:
            return


def read_answer(prompt, expected, raw=True, allowed=None, cutoff=None):
    """Display `prompt`, collect an answer, return (typed, elapsed_seconds).

    Returns (QUIT, 0.0) if the user asked to quit, or (TIMEOUT, cutoff) if
    `cutoff` seconds pass without a complete answer. The clock starts the
    moment the prompt is on screen and stops on the final keystroke.

    `cutoff` is a hard per-card deadline in seconds (None disables it). It is
    measured from the prompt appearing, not from the first keystroke, and a
    partly-typed answer does not buy extra time: the point of a cutoff is to
    bound *retrieval*, and a half-entered answer means retrieval already
    failed. Only available in raw mode — line mode has to block on input().

    `allowed` restricts which keys count as answer input; defaults to
    ANSWER_CHARS (digits and friends). Decks whose answers are letters —
    e.g. note names A-G — pass their own set.

    `expected` may be None, which turns auto-submit OFF: input ends on Enter.
    Needed by the phrase retype, where several spellings of the same equation
    are all acceptable ("4x8=32", "4 x 8 = 32") and so no single length can
    be the signal to submit. Nothing is lost there — a retype is a copy task
    off the session clock, so keystroke economy does not matter, and Enter
    buys free use of backspace to fix a typo mid-string.
    """
    if raw and raw_available():
        return _read_raw(prompt, expected, allowed or ANSWER_CHARS, cutoff)
    return _read_line(prompt)


def _read_raw(prompt, expected, allowed=ANSWER_CHARS, cutoff=None):
    target_len = len(expected) if expected is not None else None
    buf = ""
    with _Cbreak() as term:
        fd = term.fd
        # Discard anything typed before this prompt appeared. Without this,
        # a stray keystroke mashed during the previous card's feedback would
        # be read as an instant answer here, recording a fake ~0.00s time and
        # potentially retiring a fact the user never actually recalled.
        # Note: we read via os.read on the raw fd rather than sys.stdin,
        # because tcflush only clears the kernel's tty buffer -- Python's
        # buffered stdin would hand back stale bytes it had already slurped.
        termios.tcflush(fd, termios.TCIFLUSH)
        sys.stdout.write(prompt)
        sys.stdout.flush()
        start = time.perf_counter()
        while True:
            if cutoff is not None:
                # Wait only as long as the card has left. select() returning
                # empty means the deadline arrived with no keystroke pending,
                # so the card is over -- os.read is never called and cannot
                # block past the cutoff.
                left = cutoff - (time.perf_counter() - start)
                if left <= 0 or not _peek_pending(fd, left):
                    sys.stdout.write("\n")
                    sys.stdout.flush()
                    return TIMEOUT, cutoff
            try:
                data = os.read(fd, 1)
            except OSError:
                data = b""
            if data == b"":
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT, 0.0
            ch = data.decode("latin-1")
            if ch == ESCAPE:
                # Arrow keys and friends arrive as "\x1b[A". Swallow the rest
                # of such a sequence so they do not read as a quit request;
                # a lone Esc really does mean quit.
                if _peek_pending(fd):
                    _drain_escape(fd)
                    continue
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT, 0.0
            if ch in (CTRL_C, CTRL_D):
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT, 0.0
            if ch in BACKSPACE:
                if buf:
                    buf = buf[:-1]
                    # erase one character from the display
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            if ch in ENTER:
                if buf:
                    elapsed = time.perf_counter() - start
                    sys.stdout.write("\n")
                    sys.stdout.flush()
                    return buf, elapsed
                continue
            if ch not in allowed:
                continue
            buf += ch
            sys.stdout.write(ch)
            sys.stdout.flush()
            if target_len is not None and len(buf) >= target_len:
                elapsed = time.perf_counter() - start
                sys.stdout.write("\n")
                sys.stdout.flush()
                return buf, elapsed


def read_key(prompt=""):
    """Wait for a single keypress and return it (e.g. "\\r" for Enter).

    Returns QUIT on Esc, Ctrl+C, or Ctrl+D. Used for between-session
    prompts like "Enter for another round". Falls back to line input when
    raw mode is unavailable: an empty line reads as Enter.
    """
    if not raw_available():
        try:
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            return QUIT
        return line.strip()[:1] or "\r"
    sys.stdout.write(prompt)
    sys.stdout.flush()
    with _Cbreak() as term:
        fd = term.fd
        termios.tcflush(fd, termios.TCIFLUSH)
        try:
            data = os.read(fd, 1)
        except OSError:
            data = b""
        sys.stdout.write("\n")
        sys.stdout.flush()
        if data == b"":
            return QUIT
        ch = data.decode("latin-1")
        if ch == ESCAPE:
            if _peek_pending(fd):
                _drain_escape(fd)  # arrow key etc.: swallow, treat as Esc
            return QUIT
        if ch in (CTRL_C, CTRL_D):
            return QUIT
        return ch


def read_enter(prompt=""):
    """Wait for Enter, silently ignoring every other key.

    Returns "\r" on Enter, QUIT on Esc, Ctrl+C, or Ctrl+D. For prompts where
    leftover typing (digits still coming after a timed run) must not count.
    """
    if not raw_available():
        return read_key(prompt)
    sys.stdout.write(prompt)
    sys.stdout.flush()
    with _Cbreak() as term:
        fd = term.fd
        termios.tcflush(fd, termios.TCIFLUSH)
        while True:
            try:
                data = os.read(fd, 1)
            except OSError:
                data = b""
            if data == b"":
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT
            ch = data.decode("latin-1")
            if ch == ESCAPE:
                if _peek_pending(fd):
                    _drain_escape(fd)  # arrow key etc.: ignore it
                    continue
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT
            if ch in (CTRL_C, CTRL_D):
                sys.stdout.write("\n")
                sys.stdout.flush()
                return QUIT
            if ch in ("\r", "\n"):
                sys.stdout.write("\n")
                sys.stdout.flush()
                return "\r"


def _read_line(prompt):
    """Fallback: read a whole line, Enter required."""
    start = time.perf_counter()
    while True:
        try:
            raw = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return QUIT, 0.0
        if raw.lower() in ("q", "quit", "exit"):
            return QUIT, 0.0
        if raw == "":
            continue
        return raw, time.perf_counter() - start


def pick(render, n, start=0, hint=""):
    """Flip through n options with the arrow keys, Enter to choose.

    `render(i)` returns the one-line text for option i; the line is redrawn
    in place on every flip. Left/Up go back, Right/Down go forward, both
    wrapping. Returns the chosen index, or QUIT on Esc, Ctrl+C or Ctrl+D.
    Every other key is ignored, so stray digits left over from a timed run
    can't start anything. Without a real terminal: shows the default and
    takes Enter."""
    i = start % n
    if not raw_available():
        try:
            input(f"{render(i)}  {hint}")
        except (EOFError, KeyboardInterrupt):
            print()
            return QUIT
        return i
    if hint:
        sys.stdout.write(hint + "\n")
    with _Cbreak() as term:
        fd = term.fd
        termios.tcflush(fd, termios.TCIFLUSH)
        while True:
            sys.stdout.write("\r\033[2K" + render(i))
            sys.stdout.flush()
            try:
                data = os.read(fd, 1)
            except OSError:
                data = b""
            ch = data.decode("latin-1") if data else CTRL_D
            if ch in ENTER:
                sys.stdout.write("\n")
                return i
            if ch in (CTRL_C, CTRL_D):
                sys.stdout.write("\n")
                return QUIT
            if ch == ESCAPE:
                if not _peek_pending(fd):
                    sys.stdout.write("\n")
                    return QUIT            # a real Esc press
                seq = b""
                while _peek_pending(fd, 0.005) and len(seq) < 8:
                    seq += os.read(fd, 1)
                key = seq[-1:]             # ESC [ C  or  ESC O C
                if key in (b"C", b"B"):
                    i = (i + 1) % n
                elif key in (b"D", b"A"):
                    i = (i - 1) % n
