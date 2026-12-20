"""A concrete test-only deliverable for commercial approval workflow tests."""
import json
import pytest


@pytest.fixture
def commercial_builder(co, monkeypatch):
    original = co.runtime.run

    def run(agent, instructions, ws, **kw):
        result = original(agent, instructions, ws, **kw)
        if result.plan:
            p = co.pipeline.project(kw["project_id"])
            ws.write_file("README.md", "# " + p["name"] + "\nRun python -m http.server")
            ws.write_file("product.json", json.dumps({
                "name": p["name"], "setup": "Python", "run": "python -m http.server",
                "serve": {"command": "python -m http.server $PORT --bind 127.0.0.1"},
                "requirements": [{"id": "entry", "description": p["brief"], "risk": "medium",
                                  "required_checks": ["entry"]}],
                "checks": [{"id": "entry", "requirement": "Save and read an entry",
                            "command": "python -m unittest discover -s tests"}]}))
        if kw.get("meta", {}).get("task_key") == "core" and not kw["meta"].get("author"):
            ws.write_file("src/core.py", "def save(entries, text):\n    entries.append(text)\n")
            ws.write_file("tests/test_core.py", "import unittest\nfrom src.core import save\n"
                          "class Entries(unittest.TestCase):\n    def test_save(self):\n"
                          "        items = []\n        save(items, 'Monday')\n"
                          "        self.assertEqual(items, ['Monday'])\n")
        return result

    monkeypatch.setattr(co.runtime, "run", run)
