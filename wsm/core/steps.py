"""Macro and workspace steps as plain dicts: the catalogue, validation and one-line descriptions.

A step is ``{"type": <type>, ...fields}``. The catalogue (:data:`STEP_TYPES`) drives the editor
(which fields to show), :func:`validate_step` the save button, :func:`describe_step` the lists,
and ``services.macros.ActionExecutor`` runs them. Workspaces use the "open something" subset
(:data:`WORKSPACE_STEP_TYPES`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from wsm.core import hotkeys

__all__ = [
    "Field",
    "StepType",
    "STEP_TYPES",
    "STEP_ORDER",
    "WORKSPACE_STEP_TYPES",
    "MAX_WAIT_MS",
    "new_step",
    "validate_step",
    "describe_step",
    "clean_step",
    "normalize_url",
]

MAX_WAIT_MS = 60_000


@dataclass(frozen=True)
class Field:
    """One editable field of a step. ``kind``: text · path · folder · url · keys · desktop ·
    scene · workspace · ms · bool."""

    key: str
    label: str
    kind: str = "text"
    placeholder: str = ""
    required: bool = True
    default: Any = ""


@dataclass(frozen=True)
class StepType:
    """A kind of step: its id, menu label, icon and fields."""

    id: str
    label: str
    icon: str
    fields: tuple[Field, ...]


STEP_TYPES: dict[str, StepType] = {
    t.id: t
    for t in (
        StepType(
            "launch",
            "Launch an app",
            "app",
            (
                Field("path", "Program", "path", "C:\\Program Files\\App\\app.exe or notepad"),
                Field("args", "Arguments", "text", "Optional", required=False),
            ),
        ),
        StepType("url", "Open a website", "globe", (Field("url", "Address", "url", "https://example.com"),)),
        StepType("folder", "Open a folder", "folder", (Field("path", "Folder", "folder", "C:\\Users\\you\\Projects"),)),
        StepType(
            "command",
            "Run a command",
            "terminal",
            (
                Field("command", "Command", "text", "git pull"),
                Field("cwd", "Run in folder", "folder", "Optional", required=False),
                Field("show_window", "Show a console window", "bool", required=False, default=False),
            ),
        ),
        StepType("keys", "Press a shortcut", "keyboard", (Field("keys", "Keys", "keys", "Ctrl+Shift+T"),)),
        StepType("text", "Type text", "type", (Field("text", "Text", "text", "Text to type into the active window"),)),
        StepType("switch", "Switch desktop", "desktops", (Field("target", "Desktop", "desktop", "2, a name, next, prev or last"),)),
        StepType(
            "move_window",
            "Move the active window",
            "move",
            (
                Field("target", "To desktop", "desktop", "2, a name, next or prev"),
                Field("follow", "Go with it", "bool", required=False, default=True),
            ),
        ),
        StepType("obs_scene", "Switch OBS scene", "broadcast", (Field("scene", "Scene", "scene", "Starting soon"),)),
        StepType("workspace", "Launch a workspace", "layers", (Field("name", "Workspace", "workspace", "Coding"),)),
        StepType("wait", "Wait", "clock", (Field("ms", "Milliseconds", "ms", "500", default=500),)),
    )
}

#: Order of the "Add step" menu.
STEP_ORDER: tuple[str, ...] = tuple(STEP_TYPES)

#: What a workspace can open on a desktop.
WORKSPACE_STEP_TYPES: tuple[str, ...] = ("launch", "url", "folder", "command")


def new_step(kind: str) -> dict[str, Any]:
    """A fresh step of *kind* with its default field values."""
    st = STEP_TYPES[kind]
    step: dict[str, Any] = {"type": kind}
    for f in st.fields:
        step[f.key] = f.default
    return step


def normalize_url(text: str) -> str:
    """``"github.com"`` → ``"https://github.com"``; other schemes are kept."""
    t = text.strip()
    if t and "://" not in t and not t.lower().startswith(("mailto:", "ms-settings:")):
        t = "https://" + t
    return t


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def validate_step(step: Any) -> list[str]:
    """User-facing problems with *step* (empty list = OK)."""
    if not isinstance(step, dict):
        return ["Not a step"]
    kind = step.get("type")
    st = STEP_TYPES.get(kind) if isinstance(kind, str) else None
    if st is None:
        return [f"Unknown step type {kind!r}"]
    problems: list[str] = []
    for f in st.fields:
        v = step.get(f.key, f.default)
        if f.kind == "bool":
            if not isinstance(v, bool):
                problems.append(f"{f.label}: expected on or off")
            continue
        if f.kind == "ms":
            if type(v) is not int or not 0 <= v <= MAX_WAIT_MS:
                problems.append(f"{f.label}: 0–{MAX_WAIT_MS} ms")
            continue
        if _blank(v):
            if f.required:
                problems.append(f"{f.label} is empty")
            continue
        if not isinstance(v, str):
            problems.append(f"{f.label}: expected text")
            continue
        if f.kind == "keys":
            try:
                hotkeys.parse(v)
            except hotkeys.HotkeyError as err:
                problems.append(f"{f.label}: {err}")
        elif f.kind == "url":
            parsed = urlparse(normalize_url(v))
            if not parsed.scheme or (parsed.scheme in ("http", "https") and not parsed.netloc):
                problems.append(f"{f.label}: not a web address")
    return problems


def clean_step(step: dict[str, Any]) -> dict[str, Any]:
    """Only the known fields of *step*, strings stripped, URLs normalized."""
    st = STEP_TYPES[step["type"]]
    out: dict[str, Any] = {"type": st.id}
    for f in st.fields:
        v = step.get(f.key, f.default)
        if isinstance(v, str):
            v = v.strip()
            if f.kind == "url":
                v = normalize_url(v)
            elif f.kind == "keys" and v:
                v = hotkeys.normalize(v)
        out[f.key] = v
    return out


def _short(text: str, limit: int = 48) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _basename(path: str) -> str:
    p = path.strip().strip('"').rstrip("\\/")
    for sep in ("\\", "/"):
        if sep in p:
            p = p.rsplit(sep, 1)[1]
    return p or path


_RELATIVE = {"next": "the next desktop", "prev": "the previous desktop", "previous": "the previous desktop", "last": "the last desktop"}


def _desktop_phrase(verb: str, target: object) -> str:
    """"Switch to desktop 2" / "Switch to the last desktop"."""
    text = str(target).strip()
    rel = _RELATIVE.get(text.lower())
    return f"{verb} {rel}" if rel else f"{verb} desktop {text}"


def describe_step(step: dict[str, Any]) -> str:
    """One line for lists: ``"Open github.com"``, ``"Press Ctrl+Shift+T"``, ``"Wait 0.5 s"``."""
    kind = step.get("type")
    if kind == "launch":
        name = _basename(str(step.get("path", "")))
        args = str(step.get("args") or "").strip()
        return _short(f"Launch {name}" + (f" {args}" if args else ""))
    if kind == "url":
        parsed = urlparse(normalize_url(str(step.get("url", ""))))
        host = parsed.netloc or str(step.get("url", ""))
        if host.startswith("www."):
            host = host[4:]
        return _short(f"Open {host}{parsed.path if parsed.path not in ('', '/') else ''}")
    if kind == "folder":
        return _short(f"Open folder {_basename(str(step.get('path', '')))}")
    if kind == "command":
        return _short(f"Run {step.get('command', '')}")
    if kind == "keys":
        return f"Press {step.get('keys', '')}"
    if kind == "text":
        return _short(f"Type “{step.get('text', '')}”")
    if kind == "switch":
        return _short(_desktop_phrase("Switch to", step.get("target", "")))
    if kind == "move_window":
        follow = " and follow" if step.get("follow", True) else ""
        return _short(_desktop_phrase("Move window to", step.get("target", "")) + follow)
    if kind == "obs_scene":
        return _short(f"OBS scene “{step.get('scene', '')}”")
    if kind == "workspace":
        return _short(f"Launch workspace {step.get('name', '')}")
    if kind == "wait":
        ms = step.get("ms", 0)
        secs = (ms or 0) / 1000
        return f"Wait {secs:g} s"
    return str(kind)
