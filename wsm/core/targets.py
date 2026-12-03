"""Resolving a desktop *target* — what a user types or stores — to a desktop index.

Targets are text: a 1-based number (``"2"``), a desktop name (``"Code"``, case-insensitive, or an
unambiguous prefix such as ``"bro"`` for ``"Browser"``), or one of ``next``, ``prev``/``previous``
and ``last`` (the desktop you were on before). Indexes returned are 0-based.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["TargetError", "resolve", "display_name", "step_index", "RELATIVE_TARGETS"]

RELATIVE_TARGETS: tuple[str, ...] = ("next", "prev", "last")


class TargetError(LookupError):
    """The target names no desktop; ``str(err)`` is a user-facing sentence."""


def display_name(index: int, name: str | None) -> str:
    """The name shown for desktop *index* (0-based): its own name, or ``"Desktop N"`` like Windows."""
    clean = (name or "").strip()
    return clean or f"Desktop {index + 1}"


def step_index(current: int, count: int, step: int, wrap: bool) -> int:
    """Index *step* desktops away from *current* (wrapping around the ends when *wrap*)."""
    if count <= 0:
        raise TargetError("There are no desktops")
    target = current + step
    if wrap:
        return target % count
    return max(0, min(count - 1, target))


def resolve(
    target: str | int,
    names: Sequence[str],
    current: int,
    *,
    previous: int | None = None,
    wrap: bool = True,
) -> int:
    """0-based index for *target* among desktops named *names* (``""`` = unnamed).

    Raises :class:`TargetError` when nothing (or more than one desktop) matches.
    """
    count = len(names)
    if count == 0:
        raise TargetError("There are no desktops")
    if isinstance(target, int) and not isinstance(target, bool):
        text = str(target)
    else:
        text = str(target).strip()
    if not text:
        raise TargetError("No desktop given")
    low = text.lower()
    if low == "next":
        return step_index(current, count, 1, wrap)
    if low in ("prev", "previous"):
        return step_index(current, count, -1, wrap)
    if low in ("last", "back"):
        if previous is None or not 0 <= previous < count:
            raise TargetError("There is no previous desktop yet")
        return previous
    if low.lstrip("#").isdigit():
        number = int(low.lstrip("#"))
        if 1 <= number <= count:
            return number - 1
        raise TargetError(f"There is no desktop {number} (you have {count})")
    shown = [display_name(i, n) for i, n in enumerate(names)]
    exact = [i for i, n in enumerate(shown) if n.lower() == low]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise TargetError(f"More than one desktop is called “{text}”; use its number")
    prefix = [i for i, n in enumerate(shown) if n.lower().startswith(low)]
    if len(prefix) == 1:
        return prefix[0]
    if len(prefix) > 1:
        options = ", ".join(shown[i] for i in prefix)
        raise TargetError(f"“{text}” could be {options}")
    raise TargetError(f"No desktop is called “{text}”")
