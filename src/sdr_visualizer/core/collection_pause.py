"""Pause Python's cyclic garbage collector during one offline build."""

from __future__ import annotations

import gc
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def cyclic_collection_paused() -> Iterator[None]:
    """Skip cycle searches while a build allocates records that it keeps.

    A build makes many containers and almost no reference cycles, so each search
    walks the whole model and frees nothing. Reference counting still frees
    memory as usual. The state that the caller had is restored on every exit.
    """
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_enabled:
            gc.enable()
