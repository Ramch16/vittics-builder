import json
import os
import plistlib
import subprocess
from pathlib import Path

import pytest

from vittics_builder import game_editors as editors


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    path.chmod(0o755)
    return path


def bundle(path, name, version):
    binary = executable(path / "Contents/MacOS" / name)
    (path / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
    return binary


def test_macos_godot_bundle_pins_and_major_boundaries(tmp_path, monkeypatch):
    app = tmp_path / "My Editors/Godot.app"
    binary = bundle(app, "Godot", "4.5.1")
    monkeypatch.setattr(editors.subprocess, "run", lambda *a, **kw: pytest.fail("Unnecessary probe"))
    found = editors.discover("godot", "macos", ("4.3", "4.5"), str(app))
    assert found["ok"] and found["version"] == "4.5.1" and Path(found["path"]) == binary.resolve()
    for need in ("4.6", "3.5", "5.0"):
        result = editors.discover("godot", "macos", (need,), str(binary))
        assert result["installed"] and not result["ok"] and result["state"] == "incompatible"
    binary.unlink()
    assert not editors.discover("godot", "macos", configured=str(app))["installed"]


def test_godot_cli_probe_and_failure(tmp_path, monkeypatch):
    binary = executable(tmp_path / ("godot4.exe" if os.name == "nt" else "godot4"))
    monkeypatch.setenv("PATH", str(tmp_path))
    def probe(argv, **kwargs):
        assert argv == [str(binary.resolve()), "--version"]
        assert kwargs["timeout"] <= 5
        return subprocess.CompletedProcess(argv, 0, "4.10.stable.official.98e32c\n")
    monkeypatch.setattr(editors.subprocess, "run", probe)
    assert editors.discover("godot", "linux", ("4.9",))["version"] == "4.10"
    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 5)
    monkeypatch.setattr(editors.subprocess, "run", timeout)
    assert editors.discover("godot", "linux", configured=str(binary))["state"] == "not_ready"


def test_launchers_and_invalid_paths_do_not_count_as_editors(tmp_path, monkeypatch):
    monkeypatch.setattr(editors.subprocess, "run", lambda *a, **kw: pytest.fail("Unexpected execution"))
    hub = bundle(tmp_path / "Unity Hub.app", "Unity Hub", "3.9.0")
    launcher = bundle(tmp_path / "Epic Games Launcher.app", "EpicGamesLauncher", "18.2")
    for tool, path in (("unity", hub), ("unreal", launcher), ("godot", executable(tmp_path / "other"))):
        for setting in (str(path), str(path.parents[2]), "relative/editor", "broken\x00setting"):
            assert editors.discover(tool, "macos", configured=setting)["state"] == "missing"


def test_unity_full_version_matches_even_with_newer_install(tmp_path, monkeypatch):
    base = tmp_path / "Unity/Hub/Editor"
    apps = [base / version / "Unity.app" for version in ("6000.0.1f1", "6000.0.1f2", "6000.0.10f1")]
    for app in apps:
        bundle(app, "Unity", app.parent.name.split("f")[0])
    monkeypatch.setattr(editors, "_locations", lambda *args: apps)
    monkeypatch.setattr(editors.subprocess, "run", lambda *a, **kw: pytest.fail("Launched Unity"))
    assert editors.discover("unity", "macos")["version"] == "6000.0.10f1"
    assert editors.discover("unity", "macos", ("6000.0.1f1",))["version"] == "6000.0.1f1"
    assert editors.discover("unity", "macos", ("6000.0.1f1",), str(apps[1]))["state"] == "incompatible"
    invalid = tmp_path / "Unity.app"
    bundle(invalid, "Unity", "unknown")
    assert editors.discover("unity", "macos", configured=str(invalid))["state"] == "not_ready"


@pytest.mark.parametrize(("system", "binary"), [("windows", "Unity.exe"), ("linux", "Unity")])
def test_unity_hub_install_directories(tmp_path, monkeypatch, system, binary):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(editors.shutil, "which", lambda name: None)
    executable(tmp_path / "Unity/Hub/Editor/2022.3.15f1/Editor" / binary)
    assert editors.discover("unity", system, ("2022.3.15f1",))["ok"]


def test_unreal_reads_build_version_without_opening_editor(tmp_path, monkeypatch):
    root = tmp_path / "Epic Games/UE_5.4/Engine"
    app = root / "Binaries/Mac/UnrealEditor.app"
    bundle(app, "UnrealEditor", "1.0")
    info = root / "Build/Build.version"
    info.parent.mkdir()
    info.write_text(json.dumps({"MajorVersion": 5, "MinorVersion": 4, "PatchVersion": 3}))
    monkeypatch.setattr(editors.subprocess, "run", lambda *a, **kw: pytest.fail("Launched Unreal"))
    found = editors.discover("unreal", "macos", ("5.4",), str(app))
    assert found["ok"] and found["version"] == "5.4.3"
    assert editors.discover("unreal", "macos", ("5.5",), str(app))["state"] == "incompatible"
    custom = editors.discover("unreal", "macos", ("{CUSTOM-GUID}",), str(app))
    assert not custom["ok"] and "manual verification" in custom["detail"]
