"""Desktop webviews do not implement native JS prompt/confirm dialogs."""
import importlib.util
from pathlib import Path
import shutil
import socket
import threading
import time

import pytest
import uvicorn
from vittics_builder.server import create_app


def browser_available():
    if not importlib.util.find_spec("playwright"):
        return False
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        return Path(p.chromium.executable_path).exists() or bool(shutil.which("chromium") or shutil.which("chromium-browser"))


@pytest.mark.skipif(not browser_available(), reason="Optional Playwright/Chromium not installed")
def test_buttons_work_without_native_dialogs(co, monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    monkeypatch.setattr(co.ai, 'has_key', lambda: False)
    project = co.pipeline.create_project('Dialog tests', 'UI regression checks', idea=True)
    co.pipeline.pause(project['id'], 'Niki')
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0)); listener.listen()
    url = f'http://127.0.0.1:{listener.getsockname()[1]}'
    server = uvicorn.Server(uvicorn.Config(create_app(co, {'ceo': 'test-ceo', 'cto': 'test-cto'}), log_level='error'))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.01)
        assert server.started
        with sync_playwright() as p:
            executable = None if Path(p.chromium.executable_path).exists() else shutil.which("chromium") or shutil.which("chromium-browser")
            browser = p.chromium.launch(executable_path=executable, headless=True)
            try:
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.add_init_script("window.confirm = window.prompt = window.alert = () => { throw new Error('native dialog used'); };")
                page.goto(url)
                page.locator('#signin-btn').click()
                expect(page.locator('#signin-error')).to_contain_text('Enter')
                page.locator('#token').fill('test-ceo'); page.locator('#signin-btn').click()
                expect(page.locator('#jump')).to_be_visible()
                theme = page.locator('html').get_attribute('data-theme')
                page.locator('#theme').click()
                expect(page.locator('html')).to_have_attribute('data-theme', 'light' if theme == 'dark' else 'dark')
                page.locator('#theme').click()
                page.keyboard.press('Control+k')
                expect(page.locator('#find-text')).to_be_focused()
                page.locator('#find-text').fill('Costs')
                page.keyboard.press('Enter')
                expect(page.locator('#costs')).to_be_visible()
                page.set_viewport_size({'width': 390, 'height': 844})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.locator('#menu').click()
                expect(page.locator('#menu')).to_have_attribute('aria-expanded', 'true')
                page.keyboard.press('Escape')
                expect(page.locator('#menu')).to_be_focused()
                page.locator('#menu').click()
                page.locator('#sidebar .nav[data-go="home"]').click(timeout=3000)
                expect(page.locator('#menu')).to_have_attribute('aria-expanded', 'false')
                page.set_viewport_size({'width': 1280, 'height': 900})
                page.get_by_role('button', name='Machine', exact=True).click()
                page.locator('[data-ai-use="api"]').click()
                expect(page.locator('#action-dlg')).to_be_visible()
                page.locator('#action-cancel').click()
                expect(page.locator('#action-dlg')).not_to_be_visible()
                assert co.ai.saved() is None
                page.locator('[data-ai-use="api"]').click()
                page.locator('#action-ok').click()
                expect(page.locator('#error')).to_contain_text('key')
                page.locator('#machine-pair').click()
                page.locator('#action-input').fill('test-worker')
                page.locator('#action-ok').click()
                expect(page.locator('#machine-pairing')).to_contain_text('test-worker')
                # A mismatch is a setup issue, even when a working editor is present.
                editor = {"installed": True, "state": "incompatible", "ok": False, "version": "2022.3.1f1",
                          "path": "/Applications/Unity Hub/Editor/Unity", "detail": "Editor version mismatch"}
                monkeypatch.setattr('vittics_builder.game_editors.discover', lambda *args: dict(editor))
                co.pipeline.workspace(project).write_file('ProjectSettings/ProjectVersion.txt',
                                                          'm_EditorVersion: 6000.0.27f1\n')
                page.goto(url + f'/#/project/{project["id"]}')
                page.locator('#project-view .project-tools summary').click()
                page.locator('#project-view .project-tools').get_by_text('Check project setup').click()
                expect(page.locator('#machine-project')).to_have_value(str(project['id']))
                editor_check = page.locator('#machine .editor-check')
                for text in ('Incompatible', editor['path'], '6000.0.27f1', '2022.3.1f1', 'Use Unity Hub'):
                    expect(editor_check).to_contain_text(text)
                expect(editor_check.locator('[data-install]')).to_have_count(0)
                editor.update(state='ready', ok=True, version='6000.0.27f1', detail='')
                page.locator('#machine-refresh').click()
                expect(editor_check.locator('.chip')).to_have_text('Ready')
                page.goto(url + f'/#/project/{project["id"]}')
                ceo_switch = page.get_by_role('switch', name='CEO manual approvals')
                cto_switch = page.get_by_role('switch', name='CTO manual approvals')
                expect(ceo_switch).to_have_attribute('aria-checked', 'true')
                expect(cto_switch).to_be_disabled()
                ceo_switch.click()
                expect(ceo_switch).to_have_attribute('aria-checked', 'false')
                page.reload()
                expect(ceo_switch).to_have_attribute('aria-checked', 'false')
                ceo_switch.click()
                expect(ceo_switch).to_have_attribute('aria-checked', 'true')
                page.locator('[data-budget]').click()
                page.locator('#action-input').fill('-1')
                page.locator('#action-ok').click()
                expect(page.locator('#action-dlg')).to_be_visible()
                page.locator('#action-input').fill('12.5')
                page.locator('#action-ok').click()
                expect(page.locator('#action-dlg')).not_to_be_visible()
                expect(page.locator('#project-view')).to_contain_text('$12.50')
                assert co.pipeline.project(project['id'])['budget'] == 12.5
                page.locator('[data-key-add]').click()
                page.locator('#key-save').click()
                expect(page.locator('#key-dlg')).to_be_visible()
                page.locator('#key-form button[value="cancel"]').click()
                page.get_by_role('button', name='Team', exact=True).click()
                page.get_by_role('button', name='Add department', exact=True).click()
                page.locator('#org-id').fill('research_lab')
                page.locator('#org-name').fill('Research lab')
                page.locator('#org-form button[type="submit"]').click()
                expect(page.locator('#org-dlg')).not_to_be_visible()
                expect(page.locator('#people')).to_contain_text('Research lab')
                page.locator('[data-org-action="department"][data-org-id="research_lab"]').click()
                page.locator('#org-name').fill('Research office')
                page.locator('#org-form button[type="submit"]').click()
                expect(page.locator('#org-dlg')).not_to_be_visible()
                page.get_by_role('button', name='Add role', exact=True).click()
                page.locator('#org-id').fill('research_builder')
                page.locator('#org-name').fill('Research builder')
                page.locator('#org-department').select_option('research_lab')
                page.locator('#org-prompt').fill('Investigate requirements and write evidence-backed reports.')
                page.locator('#org-tools').fill('read_file,list_files,write_file')
                page.locator('#org-form button[type="submit"]').click()
                expect(page.locator('#org-dlg')).not_to_be_visible()
                research = page.locator('#people .card').filter(has_text='Research office')
                expect(research).to_contain_text('Research builder')
                research.locator('summary').click()
                research.locator('[data-org-action="role"]').click()
                page.locator('#org-name').fill('Research analyst')
                page.locator('#org-form button[type="submit"]').click()
                expect(page.locator('#org-dlg')).not_to_be_visible()
                agent = co.org.staff(role='backend_engineer')[0]
                page.locator(f'[data-org-action="agent"][data-org-id="{agent["id"]}"]').click()
                page.locator('#org-role').select_option('research_builder')
                page.locator('#org-form button[type="submit"]').click()
                expect(page.locator('#org-dlg')).not_to_be_visible()
                assert co.org.agent(agent['id'])['role'] == 'research_builder'
                assert co.org.role('research_builder')['title'] == 'Research analyst'
                page.locator('[data-fire]').first.click()
                expect(page.locator('#action-title')).to_have_text('Replace agent')
                page.locator('#action-input').fill('   ')
                page.locator('#action-ok').click()
                expect(page.locator('#action-error')).to_contain_text('Enter')
                page.keyboard.press('Escape')
                expect(page.locator('#action-dlg')).not_to_be_visible()
                page.get_by_role('button', name='Machine', exact=True).click()
                page.locator('#machine-pair').click()
                expect(page.locator('#action-dlg')).to_be_visible()
                page.locator('#action-cancel').click()
                assert not errors
            finally:
                browser.close()
    finally:
        server.should_exit = True; thread.join(timeout=10); listener.close()
