import pytest

from vittics_builder.review_policy import review_level


@pytest.mark.parametrize('paths,expected', [
    (['docs/guide.md', 'README.md'], 'light'),
    (['docs/example.py'], 'standard'),
    (['docs/demo.html'], 'standard'),
    (['docs/guide.md', 'src/app.py'], 'standard'),
    (['requirements.txt'], 'standard'),
    (['docs/authentication.md'], 'thorough'),
    (['db/migrations/001.sql'], 'thorough'),
    (['.github/workflows/test.yml'], 'thorough'),
    (['product.json'], 'thorough'),
    ([], 'standard'),
])
def test_conservative_paths(paths, expected):
    assert review_level({}, paths)[0] == expected


def test_task_risk_and_rework_cannot_lower_review():
    assert review_level({'title': 'Fix permission bypass'}, ['docs/guide.md'])[0] == 'thorough'
    assert review_level({'attempts': 1}, ['docs/guide.md'])[0] == 'standard'


def test_adaptive_small_projects_keep_sensitive_review(co):
    co.s.review_mode = 'adaptive'
    p = co.pipeline.create_project('Small', 'A small change', size='small')
    roles = co.pipeline._checkers(p['id'], task={}, paths=['src/auth.py'])
    assert {r['id'] for r in roles} == {'code_reviewer', 'security_engineer', 'qa_engineer'}
    assert len(co.pipeline._checkers(p['id'], paths=['docs/guide.md'])) == 1
    assert len(co.pipeline._checkers(p['id'], paths=['app.py'])) == 2


def test_sensitive_paths_survive_interrupted_review(co, monkeypatch):
    import json
    from vittics_builder.agent import RunResult
    from vittics_builder.engines import EngineUnavailable

    co.s.review_mode = 'adaptive'
    p = co.pipeline.create_project('Resume', 'A library', size='small')
    task = co.tickets.create(p['id'], 'Core', 'Build core', 'Lucky', status='todo', role='backend_engineer')
    ws = co.pipeline.workspace(p)
    original = co.runtime.run
    reviewers = []
    builds = []
    def run(agent, instructions, workspace, **kw):
        if (kw.get('meta') or {}).get('author'):
            reviewers.append(agent['role'])
            if len(reviewers) == 1:
                raise EngineUnavailable('At capacity')
            return original(agent, instructions, workspace, **kw)
        builds.append(agent['id'])
        workspace.write_file('src/auth.py', '# sensitive change\n')
        workspace.commit('Builder may create its own commits')
        return RunResult(completed=True, text='Implemented')
    monkeypatch.setattr(co.runtime, 'run', run)
    with pytest.raises(EngineUnavailable):
        co.pipeline._run_task(p, task, ws)
    saved = co.db.one('SELECT result FROM tasks WHERE id=?', task['id'])
    assert 'src/auth.py' in json.loads(saved['result'])['review_paths']
    assert co.pipeline._run_task(p, task, ws)
    assert len(builds) == 1
    assert 'security_engineer' in reviewers


def test_new_company_defaults_to_adaptive_review(co):
    assert co.s.review_mode == 'adaptive'
    p = co.pipeline.create_project('Default policy', 'A library', size='small')
    assert len(co.pipeline._checkers(p['id'], paths=['docs/guide.md'])) == 1
    assert len(co.pipeline._checkers(p['id'], paths=['src/app.py'])) == 2


@pytest.mark.parametrize("changed", [False, True])
def test_retry_only_interrupted_reviewer(co, monkeypatch, changed):
    from vittics_builder.engines import EngineUnavailable
    p = co.pipeline.create_project('Retry', 'A library')
    task = co.tickets.create(p['id'], 'Core', 'Build core', 'Lucky', status='todo', role='backend_engineer')
    ws = co.pipeline.workspace(p)
    original = co.runtime.run
    calls = []

    def run(agent, *args, **kwargs):
        calls.append(agent['id'])
        if len(calls) == 3:
            raise EngineUnavailable('At capacity')
        return original(agent, *args, **kwargs)

    monkeypatch.setattr(co.runtime, 'run', run)
    with pytest.raises(EngineUnavailable):
        co.pipeline._run_task(p, task, ws)
    if changed:
        from vittics_builder.tickets import note
        note(co.db, task['id'], co.s.cto_name, 'Check redirects', kind='comment')
    assert co.pipeline._run_task(p, task, ws)
    assert calls[3:] == (calls[1:3] if changed else [calls[2]])


def test_qa_author_gets_independent_reviewer(co, monkeypatch):
    from vittics_builder.agent import RunResult
    p = co.pipeline.create_project('Verify', 'Library')
    task = co.tickets.create(p['id'], 'Test', 'Test core', 'Lucky', status='todo', role='qa_engineer')
    original = co.runtime.run
    reviewers = []

    def run(agent, instructions, ws, **kw):
        if not kw['meta'].get('author'):
            assert agent['role'] == 'qa_engineer'
            ws.write_file('tests/core.py', '# test')
            return RunResult(completed=True, text='Added tests')
        reviewers.append(agent['role'])
        if agent['role'] == 'test_automation_engineer':
            assert 'write_file' not in kw['only_tools']
        return original(agent, instructions, ws, **kw)

    monkeypatch.setattr(co.runtime, 'run', run)
    assert co.pipeline._run_task(p, task, co.pipeline.workspace(p))
    assert 'test_automation_engineer' in reviewers
    assert 'qa_engineer' not in reviewers


def test_audit_evidence_gap_does_not_create_repair(co, monkeypatch):
    from vittics_builder.agent import RunResult
    p = co.pipeline.create_project('Audit', 'Library')

    def run(agent, instructions, ws, **kw):
        ws.write_file(f"docs/audits/{agent['role']}.md", 'Need device access')
        return RunResult(completed=True, review=dict(score=70, verdict='request_changes',
            notes='Need device access', blocker_type='verification',
            acceptance=[dict(criterion='Device test', status='unverified', evidence='Need device access')]))

    monkeypatch.setattr(co.runtime, 'run', run)
    assert co.pipeline._audit(p, co.pipeline.workspace(p)) == []
    assert 'Need device access' in co.pipeline._audit_gaps[p['id']][0]
