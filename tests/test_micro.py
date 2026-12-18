import json
import pytest

from vittics_builder import micro
from vittics_builder.agent import RunResult
from vittics_builder.limits import TokenBudgetReached, check_tokens
from vittics_builder.validation import read_contract

BRIEF = "A local single-page timer in vanilla HTML and JS. No external dependencies."


@pytest.mark.parametrize(
    "suffix",
    [
        " with login",
        " with healthcare data",
        " with remote storage",
        " using stripe",
        " with a shared database",
        " with API keys",
    ],
)
def test_conservative_eligibility(suffix):
    assert micro.eligible(BRIEF)
    assert not micro.eligible(BRIEF + suffix)


def test_framing_rejects_partial_or_unexpected_files():
    output = "".join("@@ " + name + "\nhello\n" for name in micro.FILES)
    assert set(micro.unpack(output)) == set(micro.FILES)
    for broken in (output.replace("app.js", "../other"), output + "@@ run.sh\nno", output.split("@@ app.js")[0]):
        with pytest.raises(ValueError):
            micro.unpack(broken)


def setup_project(co):
    co.db.run("UPDATE agents SET model='cli:codex'")
    p = co.pipeline.create_project("Timer", BRIEF, size="auto")
    co.pipeline.autopilot.set(p["id"], "final", co.s.ceo_name)
    assert co.pipeline.advance(p["id"], max_cycles=2)["stage"] == "build"
    return p, co.pipeline.workspace(p)


def test_planning_and_gates(co):
    p, ws = setup_project(co)
    assert co.pipeline._micro(p["id"])
    assert not co.db.all("SELECT * FROM runs")
    assert len(co.pipeline._ready_tasks(p["id"])) == 1
    assert read_contract(ws)["requirements"]
    assert [x["kind"] for x in co.db.all("SELECT kind FROM approvals WHERE status='approved' ORDER BY id")] == [
        "prd",
        "architecture",
    ]
    assert not micro.low_risk(ws, ["product.json"])


def test_budget_blocks_new_call(co):
    from vittics_builder.costs import record_usage

    p, ws = setup_project(co)
    agent = co.org.pick(role="frontend_engineer")
    record_usage(co.db, co.s, agent, p["id"], 100, 60, "test")
    for key in ["agent", "project"]:
        co.s.raw["token_budgets"] = {key: 160}
        with pytest.raises(TokenBudgetReached):
            check_tokens(co.db, co.s, p["id"], agent, {})
    assert not co.db.all("SELECT * FROM runs")


def test_offline_build_keeps_human_gate(co, monkeypatch):
    p, ws = setup_project(co)
    calls = []

    def run(agent, instructions, workspace, **kw):
        mode = kw["meta"]["micro"]
        calls.append(mode)
        if mode == "build":
            assert not kw["only_tools"]
            files = [
                '<link href="styles.css"><script src="app.js"></script>',
                "body{}",
                "module.exports=1",
                "require('node:test')('test',()=>require('node:assert').equal(require('./app.js'),1))",
            ]
            return RunResult(
                completed=True, text="".join(f"@@ {n}\n{body}\n" for n, body in zip(micro.FILES, files))
            )
        assert kw["only_tools"] == {"submit_review"}
        if mode == "review":
            return RunResult(completed=True, review=dict(score=90, verdict="approve", notes="reviewed"))
        return RunResult(
            completed=True,
            review=dict(
                score=85,
                verdict="request_changes",
                notes="Speech missing",
                blocker_type="verification",
                acceptance=[dict(criterion="speech", status="unverified", evidence="No speaker")],
            ),
        )

    monkeypatch.setattr(co.runtime, "run", run)
    assert co.pipeline.advance(p["id"])["stage"] == "release_blocked"
    assert calls == ["build", "review", "qa"]
    assert json.loads(ws.read_file("docs/VERIFICATION.json"))["passed"]


def test_scoped_routing(co, monkeypatch):
    agent = co.org.pick(role="frontend_engineer")
    co.s.raw["routing"] = {"rules": {"micro_build": ["expensive", "cheap"]}}
    co.s.prices = {"expensive": dict(input=10, output=12), "cheap": dict(input=1, output=2)}
    monkeypatch.setattr(co.router, "available", lambda model: True)
    assert co.router.select(agent, "builder", {"micro": "build"})[0] == "cheap"
    assert co.router.select(agent, "builder", {})[0] == agent["model"]


def test_budget_includes_previous_task_calls(co):
    from vittics_builder.costs import record_usage

    p, ws = setup_project(co)
    agent = co.org.pick(role="frontend_engineer")
    task = co.pipeline._ready_tasks(p["id"])[0]
    rid = co.runtime.runs.start(agent, p["id"], task["id"], "build", "make it")
    record_usage(co.db, co.s, agent, p["id"], 120, 10, "build", run_id=rid)
    co.runtime.runs.finish(rid, "done", "ok")
    co.s.raw["token_budgets"] = {"task": 125}
    with pytest.raises(TokenBudgetReached):
        check_tokens(co.db, co.s, p["id"], agent, {"ticket_id": task["id"]})
    check_tokens(co.db, co.s, p["id"], agent, {"ticket_id": 999})


def test_review_policy_never_reduces_sensitive_work(co):
    p, ws = setup_project(co)
    for name in micro.FILES:
        ws.write_file(name, "ordinary")
    assert micro.low_risk(ws, micro.FILES)
    ws.write_file("app.js", 'fetch("/private")')
    assert not micro.low_risk(ws, micro.FILES)


def test_invalid_requirement_blocked_before_architecture_approval(co, monkeypatch):
    from vittics_builder.pipeline import PipelineError

    original = micro.scaffold

    def broken(ws, p):
        task = original(ws, p)
        data = read_contract(ws)
        data["requirements"][0]["required_checks"] = []
        ws.write_file("product.json", json.dumps(data))
        return task

    monkeypatch.setattr(micro, "scaffold", broken)
    with pytest.raises(PipelineError, match="needs known executable checks"):
        setup_project(co)
    assert not co.db.all("SELECT id FROM approvals WHERE kind='architecture'")


def test_dependency_priority(co):
    p = co.pipeline.create_project("Parallel", "A standard build")

    def add(title):
        return co.tickets.create(p["id"], title, title, "Lucky", status="todo", role="frontend_engineer")

    first, second, third = map(add, ["Standalone", "Shared", "Dependent"])
    co.db.run("UPDATE tasks SET depends_on=? WHERE id=?", json.dumps([second["key"]]), third["id"])
    assert co.pipeline._claim_batch(p["id"])[0]["id"] == second["id"]


def test_duplicate_suggestions_preserve_scope(co):
    p = co.pipeline.create_project("Dedup", "A tiny tool")

    def file(title, description):
        return co.tickets._create(
            p["id"], title, description, "Tester", "task", "medium", "backlog", "frontend_engineer", "agent"
        )

    first = file("Build UI", "Form")
    assert file("build ui", " Form ")["id"] == first["id"]
    assert file("Build UI", "Dashboard")["id"] != first["id"]


def test_visual_guidance_does_not_leak(co):
    assert "Visual composition" in co.skills.for_kind("builder", context="polished landing page")
    assert "Visual composition" not in co.skills.for_kind("builder", context="SQL migration")


def test_missing_speech_never_auto_approved(co, monkeypatch):
    p, ws = setup_project(co)
    for name in micro.FILES:
        ws.write_file(name, "ordinary")
    result = RunResult(
        completed=True,
        review=dict(
            score=90,
            verdict="approve",
            notes="No issues",
            acceptance=[dict(criterion=c, status="passed", evidence="Mock") for c in micro.requirements(BRIEF)],
        ),
    )
    monkeypatch.setattr(co.runtime, "run", lambda *a, **kw: result)
    qa = co.org.pick(kind="qa")
    report = dict(checks=[], errors=[], recorded=True)
    verdict = co.pipeline._micro_qa(p, ws, qa, 1, report).review
    assert verdict["verdict"] == "request_changes" and verdict["blocker_type"] == "verification"
    assert verdict["acceptance"][-1]["status"] == "unverified"


def test_additional_math_checks_scoped_to_four_function_apps():
    assert micro.arithmetic("Calculator with percent (divide by 100), decimal, keyboard, sign, clear")
    assert not micro.arithmetic("Mortgage calculator with percent (divide by 100), decimal, keyboard, sign, clear")


def test_bad_budget_config_fails_early(tmp_path):
    from vittics_builder.config import load_settings

    (tmp_path / "org.yaml").write_text("token_budgets: {agent: -10}")
    with pytest.raises(ValueError, match="token_budgets"):
        load_settings(tmp_path)
