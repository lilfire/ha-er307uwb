"""Guided body-part measuring session. Pure Python, no Home Assistant imports.

The session walks through an ordered list of body parts. Each finished
measurement from the tape is stored on the current part and the session moves
on. Waking the tape after a period of inactivity starts a fresh session; waking
it again shortly after (the tape sleeps ~18 s after last use) continues.
"""

from __future__ import annotations

from collections.abc import Callable
import time

STATE_IDLE = "idle"
STATE_ACTIVE = "active"
STATE_DONE = "done"


class MeasureSession:
    def __init__(
        self,
        parts: list[str],
        timeout_s: float,
        clock: Callable[[], float] = time.monotonic,
        done_hold_s: float = 8.0,
    ) -> None:
        if not parts:
            raise ValueError("at least one body part is required")
        self.parts = list(parts)
        self.timeout_s = timeout_s
        self._clock = clock
        self.state = STATE_IDLE
        self.index = 0
        self.measured: dict[str, float] = {}
        self._last_activity: float | None = None
        self.done_hold_s = done_hold_s
        self._finished_at: float | None = None

    # ----------------------------------------------------------------- queries
    @property
    def current_part(self) -> str | None:
        return self.parts[self.index] if self.state == STATE_ACTIVE else None

    @property
    def progress(self) -> int:
        return len(self.measured)

    def remaining(self) -> float | None:
        """Seconds until the session times out, or None when idle."""
        if self.state == STATE_IDLE or self._last_activity is None:
            return None
        return max(0.0, self.timeout_s - (self._clock() - self._last_activity))

    def _timed_out(self) -> bool:
        return (
            self._last_activity is None
            or self._clock() - self._last_activity > self.timeout_s
        )

    # ----------------------------------------------------------------- actions
    def touch(self) -> None:
        """Register activity (tape awake, readings arriving)."""
        self._last_activity = self._clock()

    def restart(self) -> None:
        self.state = STATE_ACTIVE
        self.index = 0
        self.measured = {}
        self.touch()

    def on_tape_awake(self) -> bool:
        """Tape connected. Returns True if the session state changed."""
        changed = False
        if self.state == STATE_IDLE or self._timed_out():
            self.restart()
            changed = True
        self.touch()
        return changed

    def on_measurement(self, length_cm: float) -> str | None:
        """Store a finished measurement on the current part and advance.

        Returns the part the value was stored on, or None when ignored
        (session already done and not timed out).
        """
        if self.state == STATE_IDLE or (self.state == STATE_DONE and self._timed_out()):
            self.restart()
        if self.state != STATE_ACTIVE:
            self.touch()
            return None
        part = self.parts[self.index]
        self.measured[part] = length_cm
        self._advance()
        self.touch()
        return part

    def skip(self) -> None:
        if self.state == STATE_ACTIVE:
            self._advance()
            self.touch()

    def on_skip_confirm(self) -> None:
        """Confirm pressed with the tape retracted: skip the current part.

        Starts a session first if none is running (same rules as a measurement).
        """
        if self.state == STATE_IDLE or (self.state == STATE_DONE and self._timed_out()):
            self.restart()
        self.skip()
        self.touch()

    def select(self, part: str) -> None:
        if part not in self.parts:
            raise ValueError(f"unknown part {part}")
        self.state = STATE_ACTIVE
        self.index = self.parts.index(part)
        self.touch()

    def tick(self) -> bool:
        """Periodic check. Returns True if the session went idle.

        A finished session is shown for done_hold_s, then goes idle so the next
        Confirm starts a new round. An active session goes idle after timeout_s
        without activity.
        """
        if self.state == STATE_DONE and self._finished_at is not None and (
            self._clock() - self._finished_at >= self.done_hold_s
        ):
            self.state = STATE_IDLE
            return True
        if self.state != STATE_IDLE and self._timed_out():
            self.state = STATE_IDLE
            return True
        return False

    def _advance(self) -> None:
        self.index += 1
        if self.index >= len(self.parts):
            self.index = len(self.parts) - 1
            self.state = STATE_DONE
            self._finished_at = self._clock()
