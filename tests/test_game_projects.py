import json

import pytest

from vittics_builder import game_projects as games


def marker(root, name, text=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_projects_include_nested_versions_and_custom_associations(tmp_path):
    marker(tmp_path, "desktop/game/project.godot",
           '[application]\nconfig/features=PackedStringArray("4.4", "GL Compatibility")\n')
    marker(tmp_path, "ProjectSettings/ProjectVersion.txt",
           "\ufeffm_EditorVersion: 6000.0.23f1\nm_EditorVersionWithRevision: 6000.0.23f1 (abc)\n")
    marker(tmp_path, "other/Test.uproject", json.dumps({"EngineAssociation": "{custom-guid}"}))
    marker(tmp_path, "Main.uproject", json.dumps({"EngineAssociation": "5.5"}))
    assert sorted(games.markers(tmp_path)) == [
        ("godot", "desktop/game/project.godot", "4.4"),
        ("unity", "ProjectSettings/ProjectVersion.txt", "6000.0.23f1"),
        ("unreal", "Main.uproject", "5.5"),
        ("unreal", "other/Test.uproject", "{custom-guid}"),
    ]


def test_oversized_or_invalid_markers_still_identify_editor(tmp_path):
    marker(tmp_path, "project.godot", 'config/features=PackedStringArray("4.3")\n' + "x" * games._MAX_BYTES)
    marker(tmp_path, "ProjectSettings/ProjectVersion.txt", "m_EditorVersionWithRevision: 2022.1.0f1")
    marker(tmp_path, "Bad.uproject", "{invalid}")
    assert sorted(games.markers(tmp_path)) == [
        ("godot", "project.godot", ""), ("unity", "ProjectSettings/ProjectVersion.txt", ""),
        ("unreal", "Bad.uproject", ""),
    ]


def test_marker_scan_limits_depth_and_ignores_dependencies(tmp_path, monkeypatch):
    for directory in ("node_modules", "Library", ".cache", "Intermediate", "Saved", "build", "a/b/c/d/e"):
        marker(tmp_path, f"{directory}/project.godot")
    assert games.markers(tmp_path) == []
    for index in range(10):
        marker(tmp_path, f"{index}.uproject")
    monkeypatch.setattr(games, "_MAX_ENTRIES", 3)
    assert len(games.markers(tmp_path)) <= 3


def test_does_not_follow_linked_markers_or_directories(tmp_path):
    outside = tmp_path / "outside"
    root = tmp_path / "work"
    root.mkdir()
    path = marker(outside, "ProjectVersion.txt", "m_EditorVersion: 6000.1.0f1")
    marker(outside, "Other.uproject")
    try:
        (root / "project.godot").symlink_to(path)
        (root / "ProjectSettings").symlink_to(outside, target_is_directory=True)
        (root / "linked.uproject").symlink_to(path)
    except OSError:
        pytest.skip("This account cannot create symlinks.")
    assert games.markers(root) == []


@pytest.mark.parametrize(("command", "expected"), [
    ('cd game && "/Applications/Unity/Hub/Editor/6000.0.1f1/Unity.app/Contents/MacOS/Unity" -batchmode',
     [("unity", "Unity")]),
    (r'& "C:\Program Files\Epic Games\UE_5.5\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" -run=Cook',
     [("unreal", "UnrealEditor-Cmd.exe")]),
    (r'call C:\Tools\RunUAT.bat BuildCookRun', [("unreal", "RunUAT.bat")]),
    (r'/Users/Shared/Epic\ Games/UE_5.5/Engine/Build/BatchFiles/RunUAT.sh', [("unreal", "RunUAT.sh")]),
    ('env X=1 godot4 --headless | tee output\nunityhub || UnrealEditor',
     [("godot", "godot4"), ("unity", "unityhub"), ("unreal", "UnrealEditor")]),
    ('"$VITTICS_GODOT" --headless && "${VITTICS_UNITY}" -quit || "%VITTICS_UNREAL%" -version',
     [("godot", "VITTICS_GODOT"), ("unity", "VITTICS_UNITY"), ("unreal", "VITTICS_UNREAL")]),
    ('& $env:VITTICS_UNITY -nographics', [("unity", "VITTICS_UNITY")]),
    ('echo "Unity && godot" | tee godot; python -m unreal; npm run unity; echo "$VITTICS_UNREAL"', []),
    ('# do not run godot', []),
    ('"unfinished', []),
])
def test_command_tools(command, expected):
    assert games.command_tools(command) == expected
