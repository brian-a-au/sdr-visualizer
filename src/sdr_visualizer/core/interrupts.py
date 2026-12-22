"""Turn termination signals into an interruption, and never lose a child to one."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading


def interrupt(signum, frame):
    raise KeyboardInterrupt


@contextlib.contextmanager
def interrupt_on_termination():
    """Route SIGTERM/SIGHUP to KeyboardInterrupt so child and file cleanup always runs."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {}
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
            signal.signal(number, interrupt)
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


class HeldInterrupts:
    """Interruptions that wait until :meth:`release`."""

    def __init__(self):
        self._handlers = {}
        self._pending = []

    def _record(self, signum, frame):
        self._pending.append((self._handlers[signum], signum, frame))

    def _hold(self):
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            handler = None if number is None else signal.getsignal(number)
            if callable(handler):
                self._handlers[number] = handler
                signal.signal(number, self._record)

    def release(self):
        """Restore the handlers, then run the first one that had to wait."""
        for number, handler in list(self._handlers.items()):
            signal.signal(number, handler)
        self._handlers.clear()
        if self._pending:
            handler, signum, frame = self._pending[0]
            self._pending.clear()
            handler(signum, frame)


@contextlib.contextmanager
def hold_interrupts():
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
def finish_first():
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


def run_child(command, *, timeout, **options):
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
                error.stdout, error.stderr = process.communicate()
            raise
        except BaseException:
            process.kill()
            raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
