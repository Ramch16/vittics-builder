import json
from vittics_builder.execution import foundation_error
from vittics_builder.tools import Workspace


def test_streakline_preflight(tmp_path):
    ws = Workspace(tmp_path)
    ws.write_file("product.json", '{"setup":"npm ci"}')
    ws.write_file("package.json", '{"dependencies":{"react":"latest"}}')
    assert "requires a lockfile" in foundation_error(ws)
    ws.write_file("package-lock.json", '{"packages":{"":{}}}')
    assert "missing react" in foundation_error(ws)
    ws.write_file("package-lock.json", '{"packages":{"":{"dependencies":{"react":"18.3.1"}},"node_modules/react":{"version":"18.3.1"}}}')
    assert not foundation_error(ws)


def test_waterfall_does_not_hire(co):
    p = co.pipeline.create_project("Queue", "Library")
    for i in range(10):
        t = co.tickets.create(p["id"], str(i), "Build", "Lucky", status="todo", role="frontend_engineer")
        co.db.run("UPDATE tasks SET key=?, depends_on=? WHERE id=?", str(i),
                  json.dumps([str(i-1)] if i else []), t["id"])
    assert len(co.pipeline._ready_tasks(p["id"])) == 1
    for auto in (True, False):
        co.s.raw["swarms"] = {"auto_staff": auto}
        count = len(co.org.staff())
        co.pipeline._check_staffing(p["id"])
        assert len(co.org.staff()) == count
        assert not co.db.one("SELECT 1 FROM approvals WHERE kind='hire'")


def test_commercial_demo_never_signs_off(co):
    p = co.pipeline.create_project("Habit Tracker", "A commercial web app for daily habits", size="small")
    co.pipeline.autopilot.set(p["id"], "final", "CEO")
    assert co.pipeline.advance(p["id"])["stage"] == "release_blocked"
    assert not co.db.one("SELECT 1 FROM approvals WHERE kind='signoff'")

def test_foundation_repairs_before_review(co, monkeypatch):
    from vittics_builder.agent import RunResult
    p = co.pipeline.create_project("Shell", "A web app")
    ws = co.pipeline.workspace(p)
    task = co.tickets.create(p["id"], "Shell", "Build shell", "Lucky", status="todo", role="frontend_engineer")
    co.db.run("UPDATE tasks SET key='foundation' WHERE id=?", task["id"])
    ws.write_file("product.json", json.dumps(dict(name="Shell", setup="npm ci", run="npm run dev",
        checks=[dict(id="install", requirement="Build", command="npm ci && npm run build"),
                dict(id="future", requirement="Other", command="npm test")])))
    calls = []

    def run(agent, ask, ws, **kw):
        if kw["meta"].get("author"):
            calls.append("review")
            return RunResult(completed=True, review=dict(score=95, verdict="approve", notes="OK"))
        calls.append("build")
        ws.write_file("package.json", '{"dependencies":{"vite":"latest"}}')
        if calls.count("build") == 2:
            assert "requires a lockfile" in ask
            ws.write_file("package-lock.json", '{"packages":{"node_modules/vite":{}}}')
        if calls.count("build") == 3:
            assert "vite/client" in ask
            ws.write_file("src/vite-env.d.ts", '/// <reference types="vite/client" />')
        return RunResult(completed=True, text="candidate")

    def checks(p, ws, record, ids):
        assert ids == ["install"] and not record
        ok = ws.resolve("src/vite-env.d.ts").exists()
        return dict(passed=ok, errors=[], checks=[dict(id="install", passed=ok, command="npm ci && npm run build",
                    requirement="Build", output="ok" if ok else "error TS2882")])

    monkeypatch.setattr(co.runtime, "run", run)
    monkeypatch.setattr(co.pipeline, "_host_checks", checks)
    co.s.review_checks = True
    assert co.pipeline._run_task(p, task, ws)
    assert calls[:4] == ["build", "build", "build", "review"]


