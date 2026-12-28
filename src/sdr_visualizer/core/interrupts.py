"""Turn termination signals into an interruption, and never lose a child to one."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
from collections.abc import Callable, Iterator, Sequence
from types import FrameType
from typing import TypedDict, Unpack

Handler = Callable[[int, FrameType | None], object]


def interrupt(signum: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


@contextlib.contextmanager
def interrupt_on_termination() -> Iterator[None]:
    """Route SIGTERM/SIGHUP to KeyboardInterrupt so child and file cleanup always runs."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous: dict[signal.Signals, Handler | int] = {}
    try:
        for name in ("SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            handler = signal.getsignal(number)
            if handler is signal.SIG_IGN:
                # Respect an inherited ignore, such as SIGHUP under nohup.
                continue
            previous[number] = signal.SIG_DFL if handler is None else handler
            signal.signal(number, interrupt)  # noqa: TID251
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)  # noqa: TID251


class HeldInterrupts:
    """Interruptions that wait until :meth:`release`."""

    def __init__(self) -> None:
        self._handlers: dict[int, Handler] = {}
        self._pending: list[tuple[Handler, int, FrameType | None]] = []

    def _record(self, signum: int, frame: FrameType | None) -> None:
        self._pending.append((self._handlers[signum], signum, frame))

    def _hold(self) -> None:
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            handler = signal.getsignal(number)
            if callable(handler):
                self._handlers[number] = handler
                signal.signal(number, self._record)  # noqa: TID251

    def release(self) -> None:
        """Restore the handlers, then run the first one that had to wait."""
        for number, handler in list(self._handlers.items()):
            signal.signal(number, handler)  # noqa: TID251
        self._handlers.clear()
        if self._pending:
            handler, signum, frame = self._pending[0]
            self._pending.clear()
            handler(signum, frame)


@contextlib.contextmanager
def hold_interrupts() -> Iterator[HeldInterrupts]:
    """Delay interruptions while a child process starts.

    ``Popen`` waits for the child to start before it returns. An interruption in
    that time leaves a running child that no caller knows. Call ``release`` where
    the cleanup code for the child is in place; the end of the block also does it.
    """
    held = HeldInterrupts()
    if threading.current_thread() is not threading.main_thread():
        yield held
        return
    try:
        held._hold()
        yield held
    finally:
        held.release()


@contextlib.contextmanager
def finish_first() -> Iterator[None]:
    """Let a short file write finish before a termination signal takes effect.

    A signal without a Python handler ends the process at once, which would leave
    a temporary file next to the output. The system holds a blocked signal and
    delivers it, with its normal effect, at the end of the block.
    """
    mask = getattr(signal, "pthread_sigmask", None)
    if mask is None:
        yield
        return
    previous = mask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM, signal.SIGHUP})
    try:
        yield
    finally:
        mask(signal.SIG_SETMASK, previous)


class ChildOptions(TypedDict, total=False):
    text: bool
    encoding: str
    errors: str


def run_child(
    command: Sequence[str], *, timeout: float | None, **options: Unpack[ChildOptions]
) -> subprocess.CompletedProcess[str]:
    """Run a child as ``subprocess.run(check=True, capture_output=True)`` does.

    An interruption at any time stops the child.
    """
    with (
        hold_interrupts() as held,
        subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options
        ) as process,
    ):
        try:
            held.release()
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            process.kill()
            if os.name == "nt":
                # Windows gives the output of a stopped child only on a second read.
                output, errors = process.communicate()
                error.output, error.stderr = output, errors  # type: ignore[assignment]
            raise
        except BaseException:
            process.kill()
            raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
