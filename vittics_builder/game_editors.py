"""Local game editor discovery. Project versions constrain selection, never executable paths."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
from pathlib import Path
from xml.parsers.expat import ExpatError

_NAMES = {"godot": ("Godot", "godot", "godot4"), "unity": ("Unity", "unity"),
          "unreal": ("UnrealEditor", "UnrealEditor-Cmd", "UE4Editor")}
_NUMBER = r"\d{1,5}\.\d{1,4}(?:\.\d{1,5})?"
_UNITY = _NUMBER + r"(?:[abfp]\d{1,4}(?:c\d{1,4})?)?"


def _locations(tool: str, system: str):
    """Check common editor install locations without searching the user's entire drive."""
    home = Path.home()
    if system == "macos":
        for apps in (Path("/Applications"), home / "Applications"):
            if tool == "godot":
                yield from apps.glob("Godot*.app")
            elif tool == "unity":
                yield from apps.glob("Unity/Hub/Editor/*/Unity.app")
                yield apps / "Unity/Unity.app"
                yield apps / "Unity.app"
        if tool == "unreal":
            yield from Path("/Users/Shared/Epic Games").glob("UE_*/Engine/Binaries/Mac/UnrealEditor.app")
    elif system == "windows":
        apps = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        if tool == "unity":
            yield from apps.glob("Unity/Hub/Editor/*/Editor/Unity.exe")
            yield apps / "Unity/Editor/Unity.exe"
        elif tool == "unreal":
            yield from apps.glob("Epic Games/UE_*/Engine/Binaries/Win64/UnrealEditor.exe")
    elif system == "linux":
        if tool == "unity":
            yield from home.glob("Unity/Hub/Editor/*/Editor/Unity")
        elif tool == "unreal":
            for base in (home, Path("/opt")):
                yield from base.glob("UnrealEngine*/Engine/Binaries/Linux/UnrealEditor")
    for name in _NAMES[tool]:
        path = shutil.which(name)
        if path and Path(path).is_absolute():
            yield Path(path)


def _bundle_versions(exe: Path) -> list[str]:
    if exe.parent.name != "MacOS" or exe.parent.parent.name != "Contents":
        return []
    try:
        with (exe.parent.parent / "Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        if isinstance(info, dict):
            return [str(info.get(k, "")) for k in ("CFBundleShortVersionString", "CFBundleVersion")]
    except (OSError, ValueError, plistlib.InvalidFileException, ExpatError):
        pass
    return []


def _version(tool: str, exe: Path) -> str:
    versions = _bundle_versions(exe)
    if tool == "unity":
        # Hub installs use a full version folder even when macOS drops the f1 suffix.
        parent = exe.parents[3] if exe.parent.name == "MacOS" and len(exe.parents) >= 4 else exe.parent.parent
        if parent.parent.name == "Editor":
            versions.append(parent.name)
        valid = [v for v in versions if re.fullmatch(_UNITY, v)]
        return next((v for v in valid if re.search("[abfp]", v)), valid[0] if valid else "")
    if tool == "unreal":
        # Build.version is authoritative. The macOS bundle can have a different build number.
        for directory in exe.parents:
            if directory.name == "Binaries" and directory.parent.name == "Engine":
                try:
                    data = json.loads((directory.parent / "Build/Build.version").read_text(encoding="utf-8-sig"))
                    parts = (data["MajorVersion"], data["MinorVersion"], data.get("PatchVersion", 0))
                    if all(type(n) is int and 0 <= n <= 65535 for n in parts):
                        return ".".join(map(str, parts))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                break
        return next((v for v in versions if re.fullmatch(_NUMBER, v)), "")
    for text in versions:
        if match := re.match(rf"({_NUMBER})(?:$|[.-][a-z])", text):
            return match[1]
    # Only the Godot CLI needs a probe. Never open the Unity or Unreal editor on a scan.
    try:
        run = subprocess.run([str(exe), "--version"], capture_output=True, timeout=5,
                             stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
        match = re.match(rf"(?:Godot Engine v?)?({_NUMBER})(?:$|[.\s-])", run.stdout.strip())
        return match[1] if run.returncode == 0 and match else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _compatible(tool: str, installed: str, required: str) -> bool:
    if tool == "unity":
        return installed == required
    if not re.fullmatch(_NUMBER, required):
        return False  # e.g. an Unreal source build GUID is not a version
    actual = tuple(map(int, installed.split(".")[:2]))
    wanted = tuple(map(int, required.split(".")[:2]))
    if tool == "godot":
        return actual[0] == wanted[0] and actual[1] >= wanted[1]
    return actual == wanted


def discover(tool: str, system: str, required: tuple[str, ...] = (), configured: str = "") -> dict:
    """Use an explicit machine setting exclusively or find the newest compatible editor."""
    result = dict(path="", version="", installed=False, ok=False, state="missing", detail="")
    if configured:
        try:
            target = Path(configured).expanduser()
            if not target.is_absolute() or "\x00" in str(target):
                raise ValueError
        except (TypeError, ValueError, RuntimeError):
            return dict(result, detail="Use an absolute editor executable or application bundle path.")
        candidates = (target,)
        result["detail"] = "Check the configured editor path and executable permissions."
    else:
        candidates = _locations(tool, system)
    seen = set()
    best = None
    for path in candidates:
        if path.suffix.lower() == ".app":
            path = path / "Contents/MacOS" / _NAMES[tool][0]
        try:
            exe = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if exe in seen or not exe.is_file() or not os.access(exe, os.X_OK):
            continue
        seen.add(exe)
        name = exe.name.removesuffix(".exe")
        if name not in _NAMES[tool] and not (tool == "godot" and re.fullmatch(r"Godot_v[\d.]+[-.][\w.-]+", name, re.I)):
            continue
        version = _version(tool, exe)
        ok = bool(version) and all(_compatible(tool, version, need) for need in required)
        rank = (ok, tuple(int(n) for n in re.findall(r"\d+", version)))
        if best is not None and rank <= best:
            continue
        best = rank
        state = "ready" if ok else "incompatible" if version else "not_ready"
        detail = ""
        if not version:
            detail = "Editor found, but its version could not be verified."
        elif not ok:
            detail = f"Found {version}. Project requires {', '.join(required)}."
            if tool == "unreal" and any(not re.fullmatch(_NUMBER, need) for need in required):
                detail += " A custom Unreal association needs manual verification."
        result.update(path=str(exe), version=version, installed=True, ok=ok, state=state, detail=detail)
    return result
