import json
import sys
import textwrap

import pytest

from vittics_builder.company import Company
from vittics_builder.engines import BUILTIN_ENGINES, parse_block, protocol
from vittics_builder.llm import MockProvider

FAKE = textwrap.dedent('''
    import json, os, sys
    prompt = sys.stdin.read()
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "prompt": prompt, "cwd": os.getcwd(),
                              "api_key": bool(os.environ.get("ANTHROPIC_API_KEY"))}) + "\\n")
    reply = open(os.environ["FAKE_REPLY"]).read()
    print(json.dumps({"type": "result", "is_error": False, "result": reply, "total_cost_usd": 0.42, "num_turns": 3,
                      "usage": {"input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 50}}))
''')


@pytest.fixture
def cli(tmp_path, monkeypatch):
    fake = tmp_path / "fake_cli.py"
    fake.write_text(FAKE)
    log, reply = tmp_path / "log.jsonl", tmp_path / "reply.txt"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_REPLY", str(reply))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-should-not-reach-the-cli")
    co = Company(tmp_path / "co", provider=MockProvider(), create=True)
    co.s.engines["fake"] = {**BUILTIN_ENGINES["claude-code"], "command": [sys.executable, str(fake), "--system", "{system}"]}

    def say(text):
        reply.write_text(text)

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return co, say, calls


def on_cli(co, name, model="cli:fake/sonnet"):
    co.db.run("UPDATE agents SET model=? WHERE name=?", model, name)
    return co.org.agent(name)


def test_protocol_lists_only_allowed_actions():
    text = protocol(["read_file", "submit_review", "comment_ticket"])
    assert '"review"' in text and '"comments"' in text and '"plan"' not in text


def test_parse_block_takes_the_last_block():
    text, data, problem = parse_block('Done.\n```vittics-builder\n{"review": {"score": 1}}\n```\nmore\n```vittics-builder\n{"review": {"score": 90}}\n```')
    assert data == {"review": {"score": 90}} and problem is None and text.startswith("Done.")
    assert parse_block("```vittics-builder\n{bad json}\n```")[2].startswith("the vittics-builder block is not valid JSON")


def test_review_through_a_cli_on_the_subscription(cli):
    co, say, calls = cli
    reviewer = on_cli(co, "Pavan")
    p = co.pipeline.create_project("Greeter", "A tiny library.")
    say('Looks good.\n```vittics-builder\n{"review": {"score": 91, "verdict": "approve", "notes": "Clear and tested."}}\n```')
    res = co.runtime.run(reviewer, "Check the work.", co.pipeline.workspace(p), project_id=p["id"])
    assert res.completed and res.review == {"score": 91.0, "verdict": "approve", "notes": "Clear and tested."}
    assert res.text == "Looks good." and res.turns == 3
    [call] = calls()
    assert call["api_key"] is False                                # the CLI bills its own login, not the API key
    assert call["cwd"].endswith("001-greeter")
    argv = call["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert "--disallowedTools" in argv and "Edit" in argv[argv.index("--disallowedTools"):]   # reviewers only read
    assert "Bash" in argv[argv.index("--allowedTools"):argv.index("--disallowedTools")]       # but may run tests
    used = co.db.one("SELECT * FROM usage WHERE agent_id=?", reviewer["id"])
    assert used["cost"] == 0 and used["model"] == "cli:fake/sonnet" and used["input_tokens"] == 1250
    assert "via fake" in used["purpose"]


def test_builders_may_edit_and_run_and_file_tickets_and_memories(cli):
    co, say, calls = cli
    builder = on_cli(co, "Hari")
    p = co.pipeline.create_project("Greeter", "A tiny library.")
    say('Built it.\n```vittics-builder\n' + json.dumps({
        "create_tickets": [{"title": "Add input validation", "description": "Reject empty names.", "type": "bug",
                            "priority": "high", "role": "backend_engineer"}],
        "remember": [{"text": "All greetings use British spelling.", "scope": "company"}],
        "review": {"score": 99, "verdict": "approve", "notes": "self-approval is not allowed"}}) + '\n```')
    res = co.runtime.run(builder, "Build it.", co.pipeline.workspace(p), project_id=p["id"])
    argv = calls()[0]["argv"]
    allowed = argv[argv.index("--allowedTools"):]
    assert {"Edit", "Write", "Bash"} <= set(allowed) and "--disallowedTools" not in argv
    assert any(t["title"] == "Add input validation" for t in co.tickets.search(p["id"]))
    assert co.memory.list()[0]["text"] == "All greetings use British spelling."
    assert res.review is None and "review is not allowed" in res.text      # builders cannot review their own work
    assert "The project's tickets right now" in calls()[0]["prompt"]


def test_chat_without_a_project_reads_nothing(cli):
    co, say, calls = cli
    on_cli(co, "Ram")
    say("Hello Niki, all good.")
    reply = co.chat.send("Ram", "ceo", "How are things?", wait=True)["messages"][-1]["body"]
    assert reply == "Hello Niki, all good."
    argv = calls()[0]["argv"]
    assert "Edit" in argv[argv.index("--disallowedTools"):] and "Bash" in argv[argv.index("--disallowedTools"):]


def test_engine_problems_are_reported_not_raised(cli, tmp_path):
    co, say, calls = cli
    on_cli(co, "Pavan", "cli:nonexistent")
    res = co.runtime.run(co.org.agent("Pavan"), "Check.", None)
    assert not res.completed and "Unknown engine" in res.text
    co.s.engines["gone"] = {**BUILTIN_ENGINES["claude-code"], "command": ["no-such-cli-here", "-p"]}
    on_cli(co, "Pavan", "cli:gone")
    res = co.runtime.run(co.org.agent("Pavan"), "Check.", None)
    assert not res.completed and "not installed" in res.text
    on_cli(co, "Pavan", "cli:fake")
    say("Done.\n```vittics-builder\n{not json}\n```")
    res = co.runtime.run(co.org.agent("Pavan"), "Check.", None)
    assert "could not use part of the reply" in res.text and res.review is None


def test_shared_memory_reaches_later_agents(co):
    p = co.pipeline.create_project("Greeter", "A tiny library.")
    co.memory.remember("The API uses JWT tokens in cookies, never local storage.", "Sony", p["id"])
    co.memory.remember("Niki wants British spelling in every user-facing text.", "Ram", None, scope="company")
    co.memory.remember("Deploys go to the staging server first.", "Sushank", p["id"])
    top = co.memory.recall(p["id"], "Add a login form that stores the JWT tokens")[0]
    assert "JWT" in top["text"]
    other = co.pipeline.create_project("Wiki", "An internal wiki.")
    assert [m["text"] for m in co.memory.recall(other["id"], "anything")] == \
        ["Niki wants British spelling in every user-facing text."]       # company-wide only
    assert co.memory.remember("The API uses JWT tokens in cookies, never local storage.", "Hari", p["id"]) == "Already remembered."
    seen = []
    original = co.runtime.provider.complete
    def spy(**kw):
        seen.append(kw["system"])
        return original(**kw)
    co.runtime.provider.complete = spy
    co.runtime.run(co.org.agent("Hari"), "Build the JWT login", co.pipeline.workspace(p), project_id=p["id"])
    assert "What the team has learned" in seen[0] and "JWT tokens in cookies" in seen[0]


def test_a_usage_limit_pauses_work_without_blaming_anyone(cli, tmp_path):
    co, say, calls = cli
    limited = tmp_path / "limited_cli.py"                 # answers like Claude Code at its session limit
    limited.write_text("import json, sys\nsys.stdin.read()\nprint(json.dumps({'type': 'result', 'is_error': True, "
                       "'result': \"You've hit your session limit - resets 10:10pm\"}))\n")
    co.s.engines["limited"] = {**BUILTIN_ENGINES["claude-code"], "command": [sys.executable, str(limited)]}
    for name in ("Hari", "Pavan", "Badri"):
        on_cli(co, name, "cli:limited")
    p = co.pipeline.create_project("Greeter", "A tiny library.")
    co.db.run("UPDATE projects SET stage='build' WHERE id=?", p["id"])
    co.tickets.create(p["id"], "Core engine", "Build it.", "Lucky", status="todo", role="backend_engineer")
    with pytest.raises(Exception, match="paused.*session limit"):
        co.pipeline.advance(p["id"])
    t = next(t for t in co.tickets.search(p["id"]) if t["title"] == "Core engine")
    assert t["status"] == "todo" and t["attempts"] == 0                     # no rework counted
    assert not co.pipeline.inbox("cto")                                     # no escalation
    assert not co.db.one("SELECT 1 FROM reviews")                           # no scores
    assert co.db.one("SELECT 1 FROM events WHERE kind='paused' AND message LIKE '%Nothing was counted%'")
    assert not co.db.one("SELECT 1 FROM events WHERE kind='error'")
    assert co.runs.recent(co.org.agent("Hari")["id"])[0]["status"] == "failed"


@pytest.mark.parametrize('message', ['Selected model is at capacity. Please try a different model.',
                                     'Service temporarily unavailable'])
def test_capacity_error_is_unavailable_even_after_partial_stdout(tmp_path, message):
    from vittics_builder.engines import run_cli, EngineUnavailable
    script = tmp_path / 'capacity.py'
    script.write_text('import sys\nprint("Partial response")\nprint(' + repr(message) + ', file=sys.stderr)\nsys.exit(1)\n')
    engine = {'command': [sys.executable, str(script)], 'output': 'text', 'prompt': 'stdin'}
    with pytest.raises(EngineUnavailable):
        run_cli(engine, system='', prompt='review', cwd=str(tmp_path), model='', write=False, run=False, timeout=10)


ENV_DUMP = "import json, os; print(json.dumps(dict(os.environ)))"
SECRETS = {"VITTICS_CEO_TOKEN": "fake-ceo", "VITTICS_CTO_TOKEN": "fake-cto", "OPENAI_API_KEY": "fake-openai",
           "AWS_SECRET_ACCESS_KEY": "fake-aws", "ANTHROPIC_API_KEY": "fake-anthropic", "GH_TOKEN": "fake-gh"}


def _env_seen_by(engine, monkeypatch):
    from vittics_builder.engines import run_cli
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("VITTICS_HARMLESS_SETTING", "kept")
    engine = {**engine, "command": [sys.executable, "-c", ENV_DUMP], "level_args": {}, "model_args": [],
              "output": "text", "usage_pattern": None}
    out = run_cli(engine, system="s", prompt="p", cwd=None, model="", write=True, run=True, timeout=60)
    return json.loads(out["text"])


def test_cli_engines_do_not_inherit_the_dashboard_tokens_or_other_keys(monkeypatch):
    """SEC-02: a builder on a CLI engine can run shell commands, so the CLI must not hold our secrets."""
    seen = _env_seen_by(BUILTIN_ENGINES["claude-code"], monkeypatch)
    assert not set(SECRETS) & set(seen)
    assert seen["VITTICS_HARMLESS_SETTING"] == "kept"           # ordinary settings still pass
    assert seen["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"  # the engine's own env still applies
    assert "PATH" in seen


def test_each_cli_keeps_only_the_login_it_signs_in_with(monkeypatch):
    seen = _env_seen_by(BUILTIN_ENGINES["codex"], monkeypatch)
    assert seen["OPENAI_API_KEY"] == "fake-openai"
    assert not {"VITTICS_CEO_TOKEN", "VITTICS_CTO_TOKEN", "AWS_SECRET_ACCESS_KEY", "GH_TOKEN"} & set(seen)


def test_env_keep_patterns_never_return_the_api_key_to_a_subscription_engine():
    from vittics_builder.engines import engine_env
    env = engine_env({"subscription": True, "env_keep": ["*_API_KEY"]},
                     {"ANTHROPIC_API_KEY": "a", "OPENAI_API_KEY": "o", "VITTICS_CEO_TOKEN": "t", "HOME": "/h"})
    assert env == {"OPENAI_API_KEY": "o", "HOME": "/h"}


def test_invalid_cli_review_gets_one_read_only_repair(cli, monkeypatch):
    co, _, _ = cli
    reviewer = on_cli(co, 'Pavan')
    p = co.pipeline.create_project('Review repair', 'A library')
    replies = [
        {'review': {'score': 93, 'verdict': 'approve', 'notes': 'Ticket passes; release checks deferred.',
                    'acceptance': [{'criterion': 'Unrelated release check', 'status': 'unverified', 'evidence': 'Owned by release QA'}]}},
        {'review': {'score': 93, 'verdict': 'approve', 'notes': 'Ticket passes; release checks remain with QA.',
                    'acceptance': [{'criterion': 'Ticket behavior', 'status': 'passed', 'evidence': '13 unit tests and build passed'}]}}
    ]
    calls = []
    def run(engine, **kwargs):
        calls.append(kwargs)
        return {'text': '```vittics-builder\n' + json.dumps(replies.pop(0)) + '\n```',
                'cost': 0, 'input_tokens': 10, 'output_tokens': 10, 'turns': 1, 'is_error': False}
    monkeypatch.setattr('vittics_builder.agent.run_cli', run)
    res = co.runtime.run(reviewer, 'Review this ticket.', co.pipeline.workspace(p), project_id=p['id'], meta={'author': 'Hari'})
    assert res.review['verdict'] == 'approve' and res.turns == 2
    assert len(calls) == 2
    assert calls[1]['write'] is False and calls[1]['run'] is False
    assert 'Cannot approve with failed or unverified' in calls[1]['prompt']
    assert 'Never invent evidence' in calls[1]['prompt']
    assert '"create_tickets"' not in calls[1]['system']


def test_release_review_retry_does_not_bypass_unverified_criteria(cli, monkeypatch):
    co, _, _ = cli
    reviewer = on_cli(co, 'Badri')
    calls = []
    def run(engine, **kwargs):
        calls.append(kwargs)
        data = {'review': {'score': 90, 'verdict': 'approve', 'acceptance': [
            {'criterion': 'Manual keyboard test', 'status': 'unverified', 'evidence': 'Not performed'}]}}
        return {'text': '```vittics-builder\n' + json.dumps(data) + '\n```',
                'cost': 0, 'input_tokens': 10, 'output_tokens': 10, 'turns': 1, 'is_error': False}
    monkeypatch.setattr('vittics_builder.agent.run_cli', run)
    res = co.runtime.run(reviewer, 'Release review.', None, meta={'purpose': 'integration'})
    assert res.review is None and len(calls) == 2
    assert 'every PRD acceptance criterion' in calls[1]['prompt']
    assert 'Review remains incomplete after one retry' in res.text


def test_missing_cli_review_requires_explicit_structured_verdict(cli, monkeypatch):
    co, _, _ = cli
    reviewer = on_cli(co, 'Pavan')
    replies = ['Approved, 93/100.', '```vittics-builder\n{"review":{"score":70,"verdict":"request_changes","notes":"Missing evidence"}}\n```']
    def run(engine, **kwargs):
        return {'text': replies.pop(0), 'cost': 0, 'input_tokens': 10, 'output_tokens': 10,
                'turns': 1, 'is_error': False}
    monkeypatch.setattr('vittics_builder.agent.run_cli', run)
    res = co.runtime.run(reviewer, 'Review.', None, meta={'author': 'Hari'})
    assert res.review['verdict'] == 'request_changes'
    assert not replies


def test_an_expired_login_pauses_work_with_the_fix_instead_of_blaming_the_agent(tmp_path):
    import sys
    import pytest
    from vittics_builder.engines import BUILTIN_ENGINES, run_cli, EngineUnavailable
    script = tmp_path / "claude.py"
    script.write_text('import json, sys\nprint(json.dumps({"is_error": True, "result": '
                      '"Failed to authenticate: OAuth session expired and could not be refreshed", "usage": {}}))\nsys.exit(1)\n')
    engine = {"command": [sys.executable, str(script)], "output": "claude-json", "prompt": "stdin",
              "sign_in": BUILTIN_ENGINES["claude-code"]["sign_in"]}
    with pytest.raises(EngineUnavailable, match="claude auth login") as stop:
        run_cli(engine, system="", prompt="review", cwd=str(tmp_path), model="", write=False, run=False, timeout=10)
    assert "OAuth session expired" in str(stop.value) and "then resume" in str(stop.value)
    engine.pop("sign_in")                                       # an engine with no hint still says to sign in again
    with pytest.raises(EngineUnavailable, match="Sign in again"):
        run_cli(engine, system="", prompt="review", cwd=str(tmp_path), model="", write=False, run=False, timeout=10)


def test_a_normal_failure_mentioning_authentication_is_still_the_agents_own(tmp_path):
    import sys
    from vittics_builder.engines import run_cli
    script = tmp_path / "agent.py"
    script.write_text('import json, sys\nprint(json.dumps({"is_error": True, "result": '
                      '"Stopped: reached the turn limit while building the login page", "usage": {}}))\nsys.exit(1)\n')
    engine = {"command": [sys.executable, str(script)], "output": "claude-json", "prompt": "stdin"}
    out = run_cli(engine, system="", prompt="build", cwd=str(tmp_path), model="", write=True, run=True, timeout=10)
    assert out["is_error"] and "turn limit" in out["text"]


def test_assigned_cli_prompt_omits_closed_history(cli):
    co, say, calls = cli
    builder = on_cli(co, "Hari")
    p = co.pipeline.create_project("Greeter", "A tiny library.")
    task = co.tickets.create(p['id'], 'Open assignment', 'Core', 'Lucky', status='todo', role='backend_engineer')
    closed = co.tickets.create(p['id'], 'Closed history', 'Older work', 'Lucky', status='todo', role='backend_engineer')
    co.db.run("UPDATE tasks SET status='done' WHERE id=?", closed['id'])
    say('Implemented')
    co.runtime.run(builder, 'Build it.', co.pipeline.workspace(p), project_id=p['id'], meta={'ticket_id': task['id']})
    prompt = calls()[0]['prompt']
    assert 'Open assignment' in prompt and 'Closed history' not in prompt
