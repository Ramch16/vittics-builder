"""Static hints for native game projects. Never import a project or evaluate its commands."""
from __future__ import annotations

import json
import os
import re
import shlex
import stat
from collections import deque
from pathlib import Path


_IGNORED = {
    "node_modules", "vendor", "venv", "__pycache__", "build", "builds", "dist", "target",
    "library", "logs", "temp", "obj", "binaries", "deriveddatacache", "intermediate", "saved",
}
_MAX_DEPTH = 4
_MAX_DIRS = 256
_MAX_ENTRIES = 8192
_MAX_MARKERS = 64
_MAX_BYTES = 128 * 1024


def _version(tool: str, path: Path) -> str:
    """A malformed or oversized marker still identifies its editor."""
    try:
        if path.stat(follow_symlinks=False).st_size > _MAX_BYTES:
            return ""
        with path.open("rb") as stream:
            text = stream.read(_MAX_BYTES).decode("utf-8-sig")
        if tool == "unreal":
            data = json.loads(text)
            value = data.get("EngineAssociation") if isinstance(data, dict) else None
            if isinstance(value, str) and value.isprintable() and len(value) <= 128:
                return value.strip()
            return ""
        if tool == "unity":
            match = re.search(r"(?m)^[ \t]*m_EditorVersion:[ \t]*([\w.+-]{1,64})\s*$", text)
        else:
            match = re.search(
                r'(?m)^[ \t]*config/features\s*=\s*PackedStringArray\(\s*"(\d{1,3}\.\d{1,3})"', text)
        return match[1] if match else ""
    except (OSError, ValueError, RecursionError):
        return ""


def _regular(path: Path, kind=stat.S_ISREG) -> bool:
    """Skip symbolic links, Windows directory junctions and special files."""
    try:
        info = path.stat(follow_symlinks=False)
        return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def markers(root: Path) -> list[tuple[str, str, str]]:
    """Return editor, workspace-relative marker and declared version, shallow projects first."""
    found = []
    queue = deque([(root, 0)])
    remaining = _MAX_ENTRIES
    for _ in range(_MAX_DIRS):
        if not queue or not remaining or len(found) >= _MAX_MARKERS:
            break
        folder, depth = queue.popleft()
        try:
            if not _regular(folder, stat.S_ISDIR):
                continue
            # Probe known locations before large asset directories exhaust the scan budget.
            godot = folder / "project.godot"
            if _regular(godot):
                found.append(("godot", godot.relative_to(root).as_posix(), _version("godot", godot)))
            settings = folder / "ProjectSettings"
            unity = settings / "ProjectVersion.txt"
            if _regular(settings, stat.S_ISDIR) and _regular(unity):
                found.append(("unity", unity.relative_to(root).as_posix(), _version("unity", unity)))
            with os.scandir(folder) as entries:
                for entry in entries:
                    remaining -= 1
                    name = entry.name.lower()
                    if name.endswith(".uproject") and _regular(Path(entry.path)):
                        path = Path(entry.path)
                        found.append(("unreal", path.relative_to(root).as_posix(), _version("unreal", path)))
                    elif (depth < _MAX_DEPTH and not name.startswith(".") and name not in _IGNORED
                          and entry.is_dir(follow_symlinks=False)):
                        queue.append((Path(entry.path), depth + 1))
                    if not remaining or len(found) >= _MAX_MARKERS:
                        break
        except OSError:
            continue
    return sorted(found[:_MAX_MARKERS], key=lambda item: (item[1].count("/"), item[1]))


_EDITORS = {
    "godot": "godot", "godot4": "godot", "godot3": "godot",
    "unity": "unity", "unityhub": "unity", "unity hub": "unity",
    "unrealeditor": "unreal", "unrealeditor-cmd": "unreal", "ue5": "unreal",
    "ue4editor": "unreal", "ue4editor-cmd": "unreal", "runuat": "unreal",
}
_VARIABLE = re.compile(r"(?:\$(?:env:)?(VITTICS_\w+)|\$\{(VITTICS_\w+)\}|%(VITTICS_\w+)%)", re.I)
_SEPARATORS = ";&|()\n"


def command_tools(command: str) -> list[tuple[str, str]]:
    """Inspect command positions, including quoted paths and named editor variables."""
    # Preserve Windows path separators while allowing escaped spaces in shell paths.
    lexer = shlex.shlex(re.sub(r"\\(?=[\w.-])", "/", command), posix=True,
                        punctuation_chars=_SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    found = []
    first = True
    try:
        for word in lexer:
            if word and all(ch in _SEPARATORS for ch in word):
                first = True
                continue
            if not first:
                continue
            if (word.lower() in {"env", "sudo", "exec", "time", "call", "command"}
                    or word.startswith("-") or re.match(r"^\w+=", word)):
                continue
            first = False
            name = word.replace("\\", "/").rsplit("/", 1)[-1]
            variable = _VARIABLE.fullmatch(word)
            if variable:
                name = next(group for group in variable.groups() if group).upper()
                tool = name.removeprefix("VITTICS_").lower()
                if tool not in ("godot", "unity", "unreal"):
                    continue
            else:
                tool = _EDITORS.get(re.sub(r"\.(exe|cmd|bat|sh)$", "", name.lower()))
            if tool and (tool, name) not in found:
                found.append((tool, name))
    except ValueError:
        pass  # An incomplete command can be edited without breaking the Machine page.
    return found
