"""How a brief becomes a product.

    brief -> requirements + UX design -> CEO approves -> architecture + plan -> CTO approves
          -> build (each task: implement, then every reviewer and QA role checks it;
             rework or escalate)
          -> release check + audits (security, performance, compliance; findings
             become fix tasks) -> CTO approves release -> CEO signs off -> done

The pipeline is a resumable state machine. `advance()` runs until it needs a
human decision; `decide()` records the decision and moves the stage on.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import subprocess
import threading
from datetime import datetime, timedelta
import time
from pathlib import Path

from .timings import timed_stage
from .agent import AgentRuntime, RunResult
from .costs import spent
from .limits import TokenBudgetReached, NAMES, RAISE_BY, SETTINGS, project_limit, raise_limit, reached
from .config import Settings
from .db import DB, now
from .machine import GAME_TOOLS, requested_editor
from .org import Org
from .performance import Performance
from .tickets import PRIORITY_ORDER, WORK_KINDS, note, ticket_key, where
from .tools import Workspace
from .execution import foundation_error
from collections import Counter
from . import micro
from .validation import read_contract, CONTRACT, CONTRACT_GUIDE, evidence, same_contract, source_fingerprint, validate_plan, verifier_identity, verify_product, brief_coverage

IDEA_STAGES = ["idea", "idea_review", "idea_decision", "plan", "plan_approval"]
STAGES = [*IDEA_STAGES, "prd", "prd_approval", "architecture", "architecture_approval", "build",
          "escalation", "contract_review", "release_blocked", "machine_check", "release_approval", "signoff", "done", "deploying", "deploy_approval", "deploy_failed", "live",
          "parked", "dropped", "paused"]
STAGE_LABELS = {
    "idea": "Assessing the idea", "idea_review": "Technical sign-off with CTO", "idea_decision": "Decision with CEO",
    "plan": "Planning across departments", "plan_approval": "Plan with CEO and CTO",
    "parked": "Parked", "dropped": "Dropped", "paused": "Paused",
    "contract_review": "Acceptance checks changed, with CTO",
    "release_blocked": "Release checks need attention",
    "prd": "Writing requirements", "prd_approval": "Requirements with CEO",
    "architecture": "Designing", "architecture_approval": "Design with CTO",
    "build": "Building", "escalation": "Escalated to CTO", "machine_check": "Preparing this computer",
    "release_approval": "Release with CTO", "signoff": "Sign-off with CEO", "done": "Ready for deployment",
    "deploying": "Deploying", "deploy_approval": "Deployment go-ahead", "deploy_failed": "Deployment failed, with CTO",
    "live": "Running",
}
HUMAN_APPROVED, HUMAN_REJECTED = 92, 35
MILESTONES = {"release_approval": "Ready for release review", "release_blocked": "Release blocked",
              "done": "Signed off", "paused": "Paused", "live": "Running",
              "deploy_failed": "Deployment failed"}
PURPOSES = {"internal": "for internal use", "commercial": "to sell"}
# small: a short PRD, one reviewer per ticket, one repair attempt and no audits. standard: the full process.
SIZES = ("small", "standard")
# Departments whose tickets are about documents, not code: they need the ticket's files, not the whole design.
DOCUMENT_DEPARTMENTS = ("Customer Support", "Marketing", "Product", "Legal and Compliance")
# Every document is read again by every later agent, on every turn: keep them proportionate and honest.
TICKET_SIZE = ("Size every build ticket so one builder can finish it in one short session: about two or three "
               "features each (a feature is something the user can do, such as \"search notes\"), with its own tests. "
               "A product with up to four features can be a single ticket; a bigger one is split into tickets of a few "
               "features each, never the whole product in one ticket, because a long session re-reads everything it "
               "has done on every step.")
VISUAL_DIRECTION = ("Start docs/DESIGN.md with a \"Visual direction\" section: a palette of four or five named colours "
                    "with hex values (background, surface, text, accent, and a danger colour) and their dark-mode "
                    "versions, a deliberate type choice (system fonts are fine; give the families, sizes and weights), a "
                    "corner radius, a spacing scale, and one distinctive trait that gives the product character (for "
                    "example a warm paper-like surface, bold headings or a playful accent). Do not leave default browser "
                    "styling. If the brief names a style, follow it.")
APPLY_DIRECTION = ("Apply the Visual direction in docs/DESIGN.md in the stylesheet (its colours, type, radius and spacing); "
                   "do not leave default browser styling.")
SMALL_QA = ("This is a small project: do one pass. Run the tests once, open each main file once, write a short "
            "docs/QA_REPORT.md (under one page) and submit. Do not re-run checks you have already seen pass.")
SCREENSHOT_QA = ("If .shots/desktop.png and .shots/mobile.png exist, look at both (Read them). Judge only clear problems "
                 "against the Visual direction in docs/DESIGN.md: unstyled or default-looking controls, unreadable "
                 "contrast, clipped or overlapping content, or a mobile page that does not fit the width. A clear "
                 "problem is a defect (blocker_type defect) with what you saw; if the page looks blank because it needs "
                 "a server, say so and do not treat that as a defect.\n\n")
SMALL_BUILD = ("This is a small project, so work economically: write whole files in one step, run the checks once, "
               "do not re-read files you just wrote, and keep any check scripts short (a few focused checks, not an "
               "exhaustive harness). Every extra step re-reads the whole conversation, which is what costs tokens.")
DOC_RULES = ("Documents cost tokens each time an agent reads them again: create a new document only when this ticket "
             "asks for one, keep it under about 4 KB, and link to other documents instead of restating them. Quote "
             "counts, versions and results only from check output you were given or files you read; never estimate or "
             "invent a number.")
REVIEW_BUDGET = ("Review from the changes and check results above. Read another file only when they are not enough "
                 "to judge, and do not re-run checks Vittics already ran: a focused review needs about a dozen tool "
                 "calls, not a tour of the whole project. Flag any number, count or result in a document that you "
                 "cannot find in the check output or the files.")
SMALL_PRD = ("This is a small project: keep docs/PRD.md short, with at most 8 acceptance criteria that cover what "
             "the brief asks for. Do not add operational, compliance, backup, deployment, retention or capacity "
             "requirements unless the brief asks for them; list them under exclusions instead.")
GAME_PLAN = """
For a native game, declare the selected editor in product.json, for example
"game_engine":{"id":"godot","version":"4.4"}. Use godot, unity or unreal. Include the version only if known
(Godot or Unreal major.minor, Unity exact revision). Require the native project files and ignore generated caches.
Use a finite local check that exercises gameplay and fails on errors. Resolve the executable from the matching
VITTICS_GODOT, VITTICS_UNITY or VITTICS_UNREAL environment variable in approved checks. Quote paths with spaces.
Use headless Godot, Unity batch-mode tests, or Unreal automation. Test requested exports separately and document
templates, SDKs, licences, launch and input checks. Do not install editors or silently substitute a browser game."""
RECOMMENDATIONS = {"build_internal": "build it for internal use", "build_to_sell": "build it to sell",
                   "park": "park it for now", "drop": "drop it"}
FEASIBILITY = {"achievable": "achievable", "achievable_with_risks": "achievable, with risks",
               "not_achievable": "not achievable as described"}
# Colleagues the product manager consults on an idea: (role id, or kind for the architect), file, question.
CONSULTS = [
    ("planner", "docs/assessment/FEASIBILITY.md", "Feasibility review",
     "Is this technically achievable? Give a rough size (small, medium or large, and about how many build tickets), "
     "the main components, the technical risks, and what it would need (data, integrations, infrastructure)."),
    ("product_marketer", "docs/assessment/MARKET.md", "Market review",
     "Who would use it? Is it better kept for internal use or sold? Name the likely customers, the alternatives "
     "they use today, possible pricing or revenue models, and how strong the demand looks. Be explicit about "
     "what you are unsure of."),
    ("compliance_officer", "docs/assessment/LEGAL.md", "Legal review",
     "What legal, privacy, data-protection or licensing risks does it carry, and would anything stop it being "
     "sold or used?"),
]


class PipelineError(Exception):
    pass


class ProjectLimit(PipelineError):
    """A project allowance (repairs or agent runs) is used up: the CTO decides whether to allow more."""

    def __init__(self, which: str, used: int, limit: int) -> None:
        self.which, self.used, self.limit = which, used, limit
        super().__init__(reached(which, used, limit))


class Pipeline:
    def __init__(self, db: DB, settings: Settings, org: Org, perf: Performance, runtime: AgentRuntime) -> None:
        self.db, self.s, self.org, self.perf, self.runtime = db, settings, org, perf, runtime
        self._locks: dict[int, threading.Lock] = {}
        self._solo: set[int] = set()            # tickets that hit a merge conflict: redo them alone
        self.swarms = None
        self._cycle_limits = {}
        self.releasing: set[int] = set()        # projects in their release checks: agents' new tickets wait in backlog
        self._pause_requested: set[int] = set() # projects to pause at the next safe point
        self._audit_gaps: dict[int, list[str]] = {}
        self._inconclusive: dict[int, list[str]] = {}   # audits that gave no verdict, shown at the release review
        self.auto_resume = None                 # set by the dashboard server: starts a project's work again
        self._auto_tries: dict[int, int] = {}
        self._auto_timers: dict[int, threading.Timer] = {}
        self.reporter = None                    # writes a pending status report (set by Company)
        self.production = None                  # deploys signed-off releases (set by Company)
        self.machine = None                     # what this computer has and needs (set by Company)
        from .autopilot import Autopilot
        self.autopilot = Autopilot(self)

    # ---- helpers ---------------------------------------------------------
    def project(self, pid: int) -> dict:
        p = self.db.one("SELECT * FROM projects WHERE id=?", pid)
        if not p:
            raise PipelineError(f"No project {pid}.")
        return p

    def small(self, pid: int) -> bool:
        return self.project(pid).get("size") == "small"

    def max_rework(self, pid: int) -> int:
        """Times a ticket is sent back before it goes to the CTO: once for a small project."""
        return min(1, self.s.max_rework) if self.small(pid) else self.s.max_rework

    def workspace(self, project: dict) -> Workspace:
        return Workspace(project["workspace"], mode=self.s.sandbox_mode, docker_image=self.s.docker_image,
                         docker_network=self.s.docker_network, timeout=self.s.command_timeout)

    def _stage(self, pid: int, stage: str, feedback: str | None = None) -> None:
        old = self.db.one("SELECT stage FROM projects WHERE id=?", pid)
        self.db.run("UPDATE projects SET stage=?, updated_at=? WHERE id=?", stage, now(), pid)
        if self.s.auto_reports and old and old["stage"] != stage and (
                stage in MILESTONES or (stage == "build" and old["stage"] == "architecture_approval")):
            self.queue_report(pid, MILESTONES.get(stage, "Build started"))
        if feedback is not None:
            self.db.run("UPDATE projects SET feedback=? WHERE id=?", feedback, pid)

    def _approval(self, pid: int | None, kind: str, role: str, title: str, summary: str, payload: dict) -> int:
        self.db.log("approval", f"Waiting for the {role.upper()}: {title}", pid)
        if len(summary) > 6000:
            summary = summary[:2800] + "\n… middle omitted; failure tail follows …\n" + summary[-3100:]
        return self.db.run(
            "INSERT INTO approvals (project_id, kind, required_role, title, summary, payload, created_at) "
            "VALUES (?,?,?,?,?,?,?)", pid, kind, role, title, summary, json.dumps(payload), now())

    def _stage_ticket(self, pid: int, key: str, title: str, agent: dict, description: str,
                      reporter: str = "Vittics Builder", handoff: str = "") -> int:
        """Open (or reopen) the ticket for one department's stage work and assign it."""
        t, ts = self.db.one("SELECT * FROM tasks WHERE project_id=? AND key=?", pid, key), now()
        if t:
            self.db.run("UPDATE tasks SET status='in_progress', role=?, assignee_id=?, updated_at=? WHERE id=?",
                        agent["role"], agent["id"], ts, t["id"])
            note(self.db, t["id"], agent["name"], "Started again.")
            return t["id"]
        tid = self.db.run(
            "INSERT INTO tasks (project_id, key, title, description, role, assignee_id, status, type, priority, origin, "
            "reporter, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", pid, key, title, description,
            agent["role"], agent["id"], "in_progress", "story", "high", "stage", reporter, ts, ts)
        note(self.db, tid, reporter, (f"Handed over from {handoff} to " if handoff else "Assigned to ")
             + f"{agent['name']}, {where(self.db, agent['role'])}.", kind="handoff" if handoff else "change")
        return tid

    def _stage_status(self, pid: int, keys: str, status: str, author: str, body: str, kind: str = "change",
                      only: tuple[str, ...] = ()) -> None:
        """Move this project's stage tickets matching a key pattern and record why."""
        sql = "SELECT id FROM tasks WHERE project_id=? AND origin='stage' AND key LIKE ?"
        if only:
            sql += f" AND status IN ({','.join('?' * len(only))})"
        for t in self.db.all(sql, pid, keys, *only):
            self.db.run("UPDATE tasks SET status=?, updated_at=? WHERE id=?", status, now(), t["id"])
            note(self.db, t["id"], author, body, kind=kind)

    @staticmethod
    def _read(ws: Workspace, path: str) -> str:
        target = ws.resolve(path)
        return target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""

    # ---- projects --------------------------------------------------------
    def create_project(self, name: str, brief: str, by: str = "ceo", idea: bool = False,
                       budget: float | None = None, size: str = "standard") -> dict:
        """A project that starts building, or with `idea` an idea that is assessed and decided first.
        `size` small runs a lighter process (see SIZES); auto chooses from the brief (see sizing.py)."""
        why = ""
        if size == "auto":
            from .sizing import suggest_size
            size, why = suggest_size(brief)
        if size not in SIZES:
            raise PipelineError(f"Size must be one of: {', '.join(SIZES)}, or auto.")
        ts = now()
        pid = self.db.run("INSERT INTO projects (name, brief, stage, author, budget, size, created_at, updated_at) "
                          "VALUES (?,?,?,?,?,?,?,?)", name, brief, "idea" if idea else "prd", by,
                          self.s.default_budget if budget is None else max(0.0, budget), size, ts, ts)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project"
        path = self.s.workspaces / f"{pid:03d}-{slug}"
        self.db.run("UPDATE projects SET workspace=? WHERE id=?", str(path), pid)
        # Direct build briefs can explicitly declare a commercial intent. Persist it
        # immediately so commercial release gates are active from the first cycle.
        brief_words = brief.casefold()
        if any(term in brief_words for term in ("commercial", "for sale", "sellable", "monetize", "subscription")):
            self.db.run("UPDATE projects SET purpose='commercial' WHERE id=?", pid)
        ws = Workspace(path)
        ws.init_repo()
        ws.write_file("BRIEF.md", f"# {name}\n\n{brief}\n")
        ws.commit(f"{'Idea' if idea else 'Brief'} from {by}")
        self.db.log("project", f"New {'idea' if idea else 'project'}: {name}", pid, actor=by)
        if why:
            self.db.log("project", f"Size chosen automatically: {size}. {why} Change it on the project page if it is wrong.",
                        pid, actor="Vittics Builder")
        return self.project(pid)

    def create_task(self, title: str, brief: str, by: str = "ceo", repo: str | None = None, issue: str | None = None,
                    checks: list[str] | None = None, role: str | None = None, budget: float | None = None) -> dict:
        """A quick task: one ticket straight to build, optionally on an existing repository or GitHub issue.
        No idea, plan, requirements or design stages; the CTO reviews the changes at the end."""
        from .sources import SourceError, clone, github_issue
        found = None
        if issue:
            try:
                found = github_issue(issue)
            except SourceError as exc:
                raise PipelineError(str(exc)) from exc
            repo = repo or found["repo"]
            title = title or f"#{found['number']} {found['title']}"
            brief = (brief + "\n\n" if brief else "") + f"GitHub issue {found['url']}:\n{found['title']}\n\n{found['body']}"
        if not (title or "").strip() or not (brief or "").strip():
            raise PipelineError("A task needs a title and a description (or a GitHub issue).")
        builders = {r["id"] for r in self._builder_roles()}
        if role and role not in builders:
            raise PipelineError(f"'{role}' is not a staffed builder role: {', '.join(sorted(builders))}.")
        ts = now()
        pid = self.db.run("INSERT INTO projects (name, brief, stage, author, budget, kind, source, checks, created_at, "
                          "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)", title.strip()[:120], brief.strip(), "build", by,
                          self.s.default_budget if budget is None else max(0.0, budget), "task", repo or "",
                          json.dumps([c for c in (checks or []) if c.strip()]), ts, ts)
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "task"
        path = self.s.workspaces / f"{pid:03d}-{slug}"
        branch = f"vittics/task-{pid}"
        try:
            if repo:
                base = clone(repo, path, branch)
            else:
                Workspace(path).init_repo()
                base = ""
        except (SourceError, subprocess.SubprocessError) as exc:
            self.db.run("DELETE FROM projects WHERE id=?", pid)
            raise PipelineError(str(exc)) from exc
        self.db.run("UPDATE projects SET workspace=?, base_branch=?, branch=? WHERE id=?", str(path), base,
                    branch if repo else "main", pid)
        ws = Workspace(path)
        ws.ensure_ignores(shared=not repo)
        if not repo:
            ws.write_file("TASK.md", f"# {title}\n\n{brief}\n")
            ws.commit(f"Task from {by}")
        role = role or (self._fix_role(pid) if builders else None)
        if not role:
            self.db.run("DELETE FROM projects WHERE id=?", pid)
            raise PipelineError("Nobody on staff can build. Hire a builder.")
        guide = (f"\n\nWork on the branch {branch} of the existing repository{f' ({repo})' if repo else ''}. Read the code "
                 "and its README first, follow its conventions, keep the change focused, add or update tests, and run "
                 "the existing tests. Never push." if repo else "")
        tid = self.db.run("INSERT INTO tasks (project_id, key, title, description, role, status, type, priority, origin, "
                          "reporter, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", pid, "task", title.strip(),
                          brief.strip() + guide, role, "todo", "bug" if found and any("bug" in l for l in found["labels"])
                          else "task", "high", "human", by, ts, ts)
        note(self.db, tid, by, f"Quick task for {where(self.db, role)}" + (f", on {repo}" if repo else "")
             + (f" (from {found['url']})" if found else "") + ".")
        self.db.log("project", f"New task: {title}" + (f" on {repo}" if repo else ""), pid, actor=by)
        return self.project(pid)

    def _task_finish(self, p: dict, ws: Workspace) -> None:
        """A quick task's tickets are done: run its checks, then the CTO reviews the changes."""
        pid, findings, results = p["id"], [], []
        commands = json.loads(p["checks"] or "[]")
        editors = self.machine.editor_env(ws, {}, commands) if self.machine and commands else {}
        for command in commands:
            output = ws.run_command(command, extra_env=editors)
            passed = output.splitlines()[0] == "exit code 0"
            results.append(f"{'PASS' if passed else 'FAIL'}  {command}")
            if not passed:
                findings.append(f"Check failed: {command}\n{output[:3000]}")
        if findings:
            self._release_failure(p, findings)
            return
        base = p["base_branch"]
        try:
            stat = ws.git("diff", "--stat", f"{base}...HEAD") if base else ws.git("show", "--stat", "--format=", "HEAD")
            log = ws.git("log", "--oneline", f"{base}..HEAD") if base else ws.git("log", "--oneline", "-15")
        except Exception:
            stat, log = "", ""
        done = self.db.all("SELECT id, title FROM tasks WHERE project_id=? AND status='done' ORDER BY id", pid)
        summary = ("Tickets done:\n" + "\n".join(f"- T-{t['id']} {t['title']}" for t in done)
                   + ("\n\nChecks:\n" + "\n".join(results) if results else "")
                   + f"\n\nChanges on {p['branch']}" + (f" (from {base})" if base else "") + f":\n{stat or '(none)'}"
                   + f"\n\nCommits:\n{log}\n\nApprove to accept the changes. Open the review to read the diff.")
        self._approval(pid, "task_review", "cto", f"Review the changes: {p['name']}", summary,
                       {"verified_head": ws.git("rev-parse", "HEAD")})
        self._stage(pid, "release_approval")

    def advance(self, pid: int, *, max_cycles: int | None = None, max_seconds: float | None = None) -> dict:
        """Run the project forward until it needs a human or is finished."""
        from .engines import EngineUnavailable
        if max_cycles is not None and (isinstance(max_cycles, bool) or not isinstance(max_cycles, int) or max_cycles < 1):
            raise ValueError('max_cycles must be a positive integer.')
        if max_seconds is not None and (not isinstance(max_seconds, (int, float)) or
                                       not 0 < max_seconds < float('inf')):
            raise ValueError('max_seconds must be positive and finite.')
        lock = self._locks.setdefault(pid, threading.Lock())
        if not lock.acquire(blocking=False):
            return self.project(pid)          # already running in another thread
        self._cycle_limits[pid] = {'remaining': max_cycles,
                                   'deadline': time.monotonic() + max_seconds if max_seconds else None}
        try:
            if self._attention_pending(pid):         # waiting for the CTO: do not retry or log the same stop again
                return self.project(pid)
            result = self._advance(pid)
            self._auto_tries.pop(pid, None)       # it got somewhere: the next stop starts counting again
            return result
        except EngineUnavailable as exc:
            self.db.run("UPDATE tasks SET status='todo' WHERE project_id=? AND status IN ('in_progress','in_review') "
                        "AND origin!='stage'", pid)
            from .engines import ProjectRunLimit
            if isinstance(exc, ProjectRunLimit):
                self.db.log('paused', str(exc), pid)
                self._limit_decision(pid, 'runs', exc.used, exc.limit)
                raise PipelineError(str(exc)) from exc
            again = self._schedule_resume(pid, str(exc))
            self.db.log("paused", f"Work paused: {exc}. Nothing was counted against the team. "
                        + (f"Vittics will try again automatically at {again} while it is open; " if again else "")
                        + f"or use Resume work (or `vittics-builder run {pid}`).", pid)
            raise PipelineError(f"Work paused: {exc}. Nothing was counted against the team; resume once it is back "
                                f"with Resume work or `vittics-builder run {pid}`.") from exc
        except TokenBudgetReached as exc:
            self.db.run("UPDATE tasks SET status='todo' WHERE project_id=? AND status IN ('in_progress','in_review') AND origin!='stage'", pid)
            self._attention(pid, str(exc))
            raise PipelineError(str(exc)) from exc
        except ProjectLimit as exc:
            self._limit_decision(pid, exc.which, exc.used, exc.limit)
            raise
        except PipelineError as exc:
            self._attention(pid, str(exc))
            raise
        finally:
            self._cycle_limits.pop(pid, None)
            lock.release()

    def _schedule_resume(self, pid: int, message: str) -> str:
        """After a usage or rate limit, try again when the engine says it is back (or in half an hour), up to four
        times in a row. Only while the app is open. A login that has expired needs a person, so it is not retried.
        Returns the time it will try, or '' when it will not."""
        from .failover import reset_after
        if not self.auto_resume or re.search(r"sign in|signed out|log in|login|expired|authenticat", message, re.I):
            return ""
        if self._auto_tries.get(pid, 0) >= 4 or pid in self._auto_timers:
            return ""
        wait = reset_after(message, 30) + 60

        def fire() -> None:
            self._auto_timers.pop(pid, None)
            self._auto_tries[pid] = self._auto_tries.get(pid, 0) + 1
            if self.project(pid)["stage"] in ("done", "live", "dropped", "parked", "paused"):
                return
            self.db.log("work", "The engine should be back: trying again automatically.", pid)
            self.auto_resume(pid)
        timer = threading.Timer(wait, fire)
        timer.daemon = True
        self._auto_timers[pid] = timer
        timer.start()
        return (datetime.now() + timedelta(seconds=wait)).strftime("%H:%M")

    # ---- stops that need a person --------------------------------------------
    def _attention_pending(self, pid: int) -> bool:
        return bool(self.db.one("SELECT 1 FROM approvals WHERE project_id=? AND status='pending' "
                                "AND kind IN ('limit', 'attention')", pid))

    def _open_tickets(self, pid: int, n: int = 6) -> str:
        rows = self.db.all("SELECT id, title, status FROM tasks WHERE project_id=? AND origin!='stage' "
                           "AND status NOT IN ('done', 'cancelled', 'backlog') ORDER BY id LIMIT ?", pid, n)
        return "\n".join(f"- {ticket_key(r['id'])} {r['title']} ({r['status'].replace('_', ' ')})" for r in rows)

    def _limit_decision(self, pid: int, which: str, used: int, limit: int) -> None:
        """A project allowance ran out. Ask the CTO instead of stopping without a word."""
        if self._attention_pending(pid):
            return
        p, more = self.project(pid), RAISE_BY[which]
        open_tickets = self._open_tickets(pid)
        self._approval(pid, "limit", "cto", f"{p['name']} used its {NAMES[which]} allowance ({used}/{limit})",
                       f"{p['name']} used {used} of its {limit} {NAMES[which]}, so work stopped. Nothing is lost: the "
                       "work so far is preserved. The allowance is a guard against a loop, so look at what is still "
                       "open before you allow more."
                       + (f"\n\nStill open:\n{open_tickets}" if open_tickets else "")
                       + f"\n\nApprove to allow {more} more {NAMES[which]} and carry on. Send back to pause the "
                       "project (you can cancel tickets you no longer need, then resume).",
                       {"which": which, "used": used, "limit": limit, "stage": p["stage"]})

    def _attention(self, pid: int, text: str) -> None:
        """Work stopped for a reason a person has to deal with: say so, with the reason, instead of only logging it."""
        if self._attention_pending(pid):
            return
        p = self.project(pid)
        self._approval(pid, "attention", "cto", f"{p['name']} stopped and needs you",
                       f"{text[:1500]}\n\nDeal with this (for example hire, cancel a ticket or change a setting), "
                       "then approve to try again. Send back to pause the project.",
                       {"error": text[:500], "stage": p["stage"]})

    def running(self, pid: int) -> bool:
        lock = self._locks.get(pid)
        return bool(lock and lock.locked())

    def pause(self, pid: int, by: str) -> dict:
        """Stop a project at the next safe point: now if it is idle, else once the tickets in progress finish."""
        p = self.project(pid)
        if p["stage"] in ("done", "live", "dropped", "parked", "paused"):
            raise PipelineError(f"{p['name']} is {STAGE_LABELS.get(p['stage'], p['stage']).lower()}; there is nothing to pause.")
        if self.running(pid):
            self._pause_requested.add(pid)
            self.db.log("project", f"{by} paused {p['name']}: it stops once the work in progress finishes.", pid, actor=by)
        else:
            self._pause_now(pid)
            self.db.log("project", f"{by} paused {p['name']}.", pid, actor=by)
        return self.project(pid)

    def _pause_now(self, pid: int) -> None:
        self._pause_requested.discard(pid)
        self.db.run("UPDATE projects SET paused_stage=? WHERE id=?", self.project(pid)["stage"], pid)
        self._stage(pid, "paused")

    def wait_for_verification(self, pid: int, by: str, reason: str) -> dict:
        reason = reason.strip()
        if not reason:
            raise PipelineError("Describe the missing verification and the human check needed.")
        lock = self._locks.setdefault(pid, threading.Lock())
        if not lock.acquire(blocking=False):
            raise PipelineError("Pause the project and wait for current work to finish before holding verification.")
        try:
            p = self.project(pid)
            if p["stage"] not in ("build", "release_blocked", "paused"):
                raise PipelineError("Verification can be held only during build or blocked release review.")
            if p["stage"] == "paused" and p["paused_stage"] not in ("build", "release_blocked"):
                raise PipelineError("Resolve the original pause before holding verification.")
            with self.db.lock:
                if self.db.one("SELECT id FROM approvals WHERE project_id=? AND status='pending' AND kind!='release_blocked'", pid):
                    raise PipelineError("Resolve other pending decisions before holding verification.")
                self.db.run("UPDATE approvals SET status='rejected',feedback=?,decided_by=?,decided_at=? "
                            "WHERE project_id=? AND kind='release_blocked' AND status='pending'",
                            reason, by, now(), pid)
                self._release_failure(p, ["Human verification requested by " + by + ": " + reason], verification_only=True)
                self.db.run("UPDATE projects SET paused_stage='' WHERE id=?", pid)
                self._pause_requested.discard(pid)
            return self.project(pid)
        finally:
            lock.release()

    def resume(self, pid: int, by: str) -> dict:
        """Undo a pause. A project paused because its budget ran out needs a larger budget instead."""
        self._pause_requested.discard(pid)
        p = self.project(pid)
        if p["stage"] != "paused":
            return p
        if p["budget"] > 0 and spent(self.db, pid) >= p["budget"]:
            raise PipelineError(f"{p['name']} has used its budget. Raise the budget to resume it.")
        self._stage(pid, p["paused_stage"] or "build")
        self.db.log("project", f"{by} resumed {p['name']}.", pid, actor=by)
        return self.project(pid)

    def _cycle_available(self, pid: int, consume: bool = False) -> bool:
        limit = self._cycle_limits.get(pid)
        if not limit:
            return True
        available = ((limit['remaining'] is None or limit['remaining'] > 0) and
                     (limit['deadline'] is None or time.monotonic() < limit['deadline']))
        if available and consume and limit['remaining'] is not None:
            limit['remaining'] -= 1
        return available

    def _advance(self, pid: int) -> dict:
        try:
            self.db.run("UPDATE tasks SET status='todo' WHERE project_id=? AND status IN ('in_progress', 'in_review') AND origin!='stage'", pid)
            steps = {"idea": self._idea, "plan": self._plan, "prd": self._prd, "architecture": self._architecture,
                     "build": self._build}
            if self.production:
                steps["deploying"] = self.production.run
            self.write_reports(pid)
            while True:
                while (stage := self.project(pid)["stage"]) in steps:
                    if pid in self._pause_requested:
                        self._pause_now(pid)
                        break
                    if not self._budget_ok(pid) or not self._cycle_available(pid, consume=stage != 'build'):
                        break
                    steps[stage](self.project(pid))
                if pid in self._pause_requested:           # asked while a gate step was running
                    self._pause_now(pid)
                if self.project(pid)["stage"] == "paused":
                    break
                stopped = self.project(pid)["stage"] in steps          # budget or cycle limit, not a gate
                if stopped or not (self.autopilot and self.autopilot.step(pid)):
                    break
            self.write_reports(pid)
        except Exception as exc:
            from .engines import EngineUnavailable
            if not isinstance(exc, (EngineUnavailable, ProjectLimit)):   # logged by advance(), as a pause or a decision
                self.db.log("error", f"{type(exc).__name__}: {exc}", pid)
            raise
        return self.project(pid)

    # ---- budgets and reports ---------------------------------------------
    def _budget_ok(self, pid: int) -> bool:
        """False when the project has used its budget; the CEO is asked to raise it or stop."""
        p, used = self.project(pid), spent(self.db, pid)
        budget = p["budget"]
        if budget <= 0:
            return True
        if used >= budget * self.s.budget_warn_at and p["budget_warned"] != budget:
            self.db.run("UPDATE projects SET budget_warned=? WHERE id=?", budget, pid)
            self.db.log("budget", f"{p['name']} has used ${used:.2f} of its ${budget:.2f} budget.", pid)
        if used < budget:
            return True
        if not self.db.one("SELECT 1 FROM approvals WHERE project_id=? AND kind='budget' AND status='pending'", pid):
            suggested = round(max(budget * 1.5, used + 5), 2)
            self._approval(pid, "budget", "ceo", f"Budget used up: {p['name']}",
                           f"{p['name']} has used ${used:.2f} of its ${budget:.2f} budget, so work is paused "
                           f"({STAGE_LABELS.get(p['stage'], p['stage'])}).\n\nApprove to raise the budget to "
                           f"${suggested:.2f}, or write a different amount in the note (e.g. 60). "
                           "Send back to stop work; you can set a new budget later to resume.",
                           {"suggested": suggested, "stage": p["stage"]})
        return False

    def set_budget(self, pid: int, amount: float, by: str) -> dict:
        """Set a project's budget (0 = no limit). Resumes a project paused for budget if there is room."""
        p = self.project(pid)
        amount = max(0.0, float(amount))
        self.db.run("UPDATE projects SET budget=? WHERE id=?", amount, pid)
        self.db.log("budget", f"Budget for {p['name']} set to " + (f"${amount:.2f}." if amount else "no limit."),
                    pid, actor=by)
        if amount == 0 or amount > spent(self.db, pid):
            self.db.run("UPDATE approvals SET status='withdrawn', decided_by=?, decided_at=? WHERE project_id=? "
                        "AND kind='budget' AND status='pending'", by, now(), pid)
            if p["stage"] == "paused":
                self._stage(pid, p["paused_stage"] or "build")
        return self.project(pid)

    def queue_report(self, pid: int, trigger: str, by: str = "") -> None:
        if not self.db.one("SELECT 1 FROM reports WHERE project_id=? AND status='pending'", pid):
            self.db.run("INSERT INTO reports (project_id, trigger, requested_by, created_at) VALUES (?,?,?,?)",
                        pid, trigger, by, now())

    def write_reports(self, pid: int) -> None:
        """Write any status reports waiting for this project (set by Company: see reports.py)."""
        if self.reporter:
            for r in self.db.all("SELECT * FROM reports WHERE project_id=? AND status='pending' ORDER BY id", pid):
                self.reporter(r)

    # ---- stages ----------------------------------------------------------
    def _idea(self, p: dict) -> None:
        """Product leads an assessment of the idea, with feasibility, market and legal input from colleagues."""
        ws, pid = self.workspace(p), p["id"]
        pm = self.org.pick(kind="product")
        if not pm:
            raise PipelineError("Nobody can assess ideas. Hire a role of kind 'product' (e.g. product manager).")
        author = p["author"] or self.s.ceo_name
        lead = self._stage_ticket(pid, "stage-assessment", f"Assess the idea: {p['name']}", pm, p["brief"],
                                  reporter=author)
        for ref, path, label, question in CONSULTS:
            if ref != "planner" and self.small(pid):
                continue                       # a small local tool needs no market or legal opinion, only a feasibility check
            colleague = self.org.pick(kind=ref) if ref == "planner" else self.org.pick(role=ref)
            if not colleague or colleague["id"] == pm["id"]:
                continue
            # A usage-limit retry must not reopen a consultation that already
            # finished. A rejected assessment with feedback still needs fresh input.
            completed = self.db.one("SELECT status FROM tasks WHERE project_id=? AND key=?",
                                    pid, f"stage-consult-{colleague['role']}")
            if not p["feedback"] and completed and completed["status"] == "done" and self._read(ws, path):
                continue
            note(self.db, lead, pm["name"], f"Asked {colleague['name']}, {where(self.db, colleague['role'])}, "
                 f"for a {label.lower()}.", kind="handoff")
            ticket = self._stage_ticket(pid, f"stage-consult-{colleague['role']}", f"{label}: {p['name']}", colleague,
                                        question, reporter=pm["name"], handoff=where(self.db, pm["role"]))
            ask = (f"{pm['name']} ({where(self.db, pm['role'])}) is assessing an idea from {author} and asks for your "
                   f"{label.lower()}.\n\nThe idea, \"{p['name']}\":\n{p['brief']}\n\n{question}\n\n"
                   f"Write your answer to {path}. Keep it short and concrete.")
            if p["feedback"]:
                ask += f"\n\nThe previous assessment was sent back with this feedback; take it into account:\n{p['feedback']}"
            res = self.runtime.run(colleague, ask, ws, project_id=pid,
                                   meta={"purpose": "consult", "file": path, "ticket_id": ticket})
            if not self._read(ws, path):
                ws.write_file(path, f"# {label}\n\n{res.text or '(no answer)'}\n")
            ws.commit(f"{label} ({colleague['name']})")
            self._stage_status(pid, f"stage-consult-{colleague['role']}", "done", colleague["name"],
                               f"Written to {path}.", kind="handoff")
        ask = (f"{author} has an idea, \"{p['name']}\":\n\n{p['brief']}\n\nAssess whether the company should build it. "
               "Read your colleagues' input in docs/assessment/. Write docs/ASSESSMENT.md with: the problem and who it "
               "is for; whether it is better for internal use or to sell; feasibility; rough effort and cost (agents, "
               "tickets, model usage); revenue options if sold; risks; and your recommendation. Be honest when the "
               "answer is not to build it. Then call submit_assessment.")
        if p["feedback"]:
            ask += f"\n\nYour previous assessment was sent back. Address this:\n{p['feedback']}"
        self.db.log("work", f"{pm['name']} is assessing the idea.", pid, actor=pm["name"])
        res = self.runtime.run(pm, ask, ws, project_id=pid, meta={"purpose": "assessment", "ticket_id": lead},
                               extra_tools=["submit_assessment"])
        if not res.assessment:
            res = self.runtime.run(pm, "Your assessment is in docs/ASSESSMENT.md. Call submit_assessment now.", ws,
                                   project_id=pid, meta={"purpose": "assessment", "ticket_id": lead},
                                   extra_tools=["submit_assessment"])
        if not res.assessment:
            raise PipelineError(f"{pm['name']} did not submit an assessment. Run the project again to retry.")
        ws.commit(f"Idea assessment ({pm['name']})")
        a = res.assessment
        self._stage_status(pid, "stage-assessment", "in_review", pm["name"],
                           f"Recommends: {RECOMMENDATIONS[a['recommendation']]}. Feasibility: "
                           f"{FEASIBILITY[a['feasibility']]}. Sent to {self._boss('cto')} for technical sign-off.",
                           kind="handoff")
        self._approval(pid, "feasibility", "cto", f"Technical sign-off: {p['name']}",
                       self._assessment_summary(ws, a) + "\n\nApprove if the technical assessment is sound. Send back "
                       f"with your concerns otherwise. {self._boss('ceo')} decides after you.", {"assessment": a})
        self._stage(pid, "idea_review", "")

    def _assessment_summary(self, ws: Workspace, a: dict) -> str:
        return (f"Recommendation: {RECOMMENDATIONS[a['recommendation']]}\nFeasibility: {FEASIBILITY[a['feasibility']]}\n\n"
                f"{a['summary']}\n\n----- docs/ASSESSMENT.md -----\n{self._read(ws, 'docs/ASSESSMENT.md')}")

    def _plan(self, p: dict) -> None:
        """After a go decision, product writes one plan of action and assigns department tickets."""
        ws, pid = self.workspace(p), p["id"]
        pm = self.org.pick(kind="product")
        if not pm:
            raise PipelineError("Nobody can plan the work. Hire a role of kind 'product' (e.g. product manager).")
        purpose = PURPOSES.get(p["purpose"], "")
        selling = p["purpose"] == "commercial"
        ticket = self._stage_ticket(pid, "stage-plan", f"Plan of action: {p['name']}", pm,
                                    f"Plan the work across departments to build {p['name']} {purpose}.",
                                    reporter=self.s.ceo_name)
        roles = "\n".join(f"- {r['id']}: {r['title']} ({r['department']})" for r in self._work_roles())
        ask = (f"{self._boss('ceo')} decided to build \"{p['name']}\" {purpose}. Read docs/ASSESSMENT.md.\n\n"
               "Write docs/PLAN.md, the plan of action across departments: goals; scope of the first release; what "
               "each department does and in what order (Product requirements, Design, Engineering design and build, "
               "Quality and Security checks, Legal, Support" + (", Marketing pricing and launch" if selling else "")
               + "); milestones; risks.\n\nRequirements, UX design, architecture and build, QA and audits happen "
               "automatically. File department tickets only for other work, such as help docs for Support and terms "
               "and privacy for Legal" + (", and pricing and a launch plan for Marketing" if selling else
                                          ". It is for internal use, so do not plan marketing or pricing work, and "
                                          "file no legal, support or documentation tickets unless the assessment "
                                          "found a specific need for them: for a small internal tool that is usually "
                                          "none")
               + ". Set after_build for work that needs the finished product. Then call submit_department_plan.\n\n"
               f"Roles that can own tickets:\n{roles}")
        if p["feedback"]:
            ask += f"\n\nYour previous plan was sent back. Address this:\n{p['feedback']}"
        self.db.log("work", f"{pm['name']} is planning the work across departments.", pid, actor=pm["name"])
        meta = {"purpose": "plan_of_action", "ticket_id": ticket, "selling": selling}
        res = self.runtime.run(pm, ask, ws, project_id=pid, meta=meta, extra_tools=["submit_department_plan"])
        if not res.dept_plan:
            res = self.runtime.run(pm, "The plan is in docs/PLAN.md. Call submit_department_plan now.", ws,
                                   project_id=pid, meta=meta, extra_tools=["submit_department_plan"])
        if not res.dept_plan:
            raise PipelineError(f"{pm['name']} did not submit a plan. Run the project again to retry.")
        ws.commit(f"Plan of action ({pm['name']})")
        plan = res.dept_plan
        # A small project has one product outcome, not a miniature company launch.
        # Keep the plan useful, but do not create speculative legal, marketing,
        # support, or operations tickets that consume the whole run budget.
        if self.small(pid):
            plan["tickets"] = []
            plan["summary"] = (plan.get("summary") or "").rstrip() + \
                "\n\nSmall-project policy: extra department tickets are deferred until the owner explicitly requests them."
        listing = "\n".join(f"- {where(self.db, t['role'])}: {t['title']}" + (" (after the build)" if t["after_build"] else "")
                             for t in plan["tickets"]) or "- (no extra department tickets)"
        body = (f"{plan['summary']}\n\nDepartment tickets:\n{listing}\n\n----- docs/PLAN.md -----\n"
                f"{self._read(ws, 'docs/PLAN.md')}")
        self._stage_status(pid, "stage-plan", "in_review", pm["name"],
                           f"Plan shared with {self._boss('ceo')} and {self._boss('cto')} for approval.", kind="handoff")
        payload = {"tickets": plan["tickets"], "planner": pm["name"]}
        self._approval(pid, "plan", "ceo", f"Plan of action for {p['name']}: business side",
                       body + "\n\nApprove the business side: scope, launch, pricing, support and legal work.", payload)
        self._approval(pid, "plan", "cto", f"Plan of action for {p['name']}: technical side",
                       body + "\n\nApprove the technical side: scope, order of work, and what Engineering, Quality "
                       "and Security take on.", payload)
        self._stage(pid, "plan_approval", "")

    def _work_roles(self) -> list[dict]:
        marks = ",".join("?" * len(WORK_KINDS))
        return self.db.all(f"SELECT DISTINCT r.id, r.title, d.name AS department FROM roles r JOIN agents a ON "
                           f"a.role=r.id AND a.status!='fired' JOIN departments d ON d.id=r.department WHERE r.kind "
                           f"IN ({marks}) ORDER BY d.name, r.title", *WORK_KINDS)

    def revisit(self, pid: int, by: str) -> dict:
        """Bring a parked idea back to the CEO for a fresh decision."""
        p = self.project(pid)
        if p["stage"] != "parked":
            raise PipelineError(f"{p['name']} is not parked.")
        a = self.db.one("SELECT payload FROM approvals WHERE project_id=? AND kind='idea_decision' ORDER BY id DESC "
                        "LIMIT 1", pid)
        assessment = json.loads(a["payload"]).get("assessment") if a else None
        summary = (self._assessment_summary(self.workspace(p), assessment) if assessment
                   else self._read(self.workspace(p), "docs/ASSESSMENT.md"))
        self._approval(pid, "idea_decision", "ceo", f"Decide again: {p['name']}",
                       "This idea was parked and is back for a decision.\n\n" + summary,
                       {"assessment": assessment})
        self._stage(pid, "idea_decision")
        self.db.log("project", f"{p['name']} is back for a decision.", pid, actor=by)
        return self.project(pid)

    def _prd(self, p: dict) -> None:
        ws = self.workspace(p)
        frontend = self.org.pick(role='frontend_engineer')
        if (self.small(p['id']) and not p['feedback'] and not p['source']
                and self.s.raw.get('micro_apps', True) and not requested_editor(p['brief']) and micro.eligible(p['brief'])
                and frontend and frontend['model'].startswith('cli:')
                and not self.db.one("SELECT 1 FROM tasks WHERE project_id=?", p['id'])):
            spec = '\n'.join(f'{i}. {c}' for i,c in enumerate(micro.requirements(p['brief']),1))
            ws.write_file('docs/PRD.md', spec)
            ws.write_file('docs/DESIGN.md', micro.DESIGN)
            ws.commit('Capture offline tool scope and visual standards')
            self.db.log("work","Micro workflow selected for a new offline page. Fixed plan and one implementation ticket.",p['id'])
            self._approval(p['id'], 'prd', 'ceo', f"Requirements for {p['name']}",
                           spec + '\n' + micro.DESIGN, {'micro': True, 'file':'docs/PRD.md'})
            self._stage(p['id'], 'prd_approval', '')
            return
        pm = self.org.pick(kind="product")
        if not pm:                             # no product staff: the brief is the requirements
            ws.write_file("docs/PRD.md", f"# {p['name']}\n\n{p['brief']}\n")
            ws.commit("Requirements (CEO brief)")
            self._stage(p["id"], "architecture", "")
            return
        ask = (f"The CEO's brief for a new product, \"{p['name']}\":\n\n{p['brief']}\n\n"
               "Write the requirements document to docs/PRD.md. Include numbered, testable acceptance criteria, "
               "main user journeys, error cases, data persistence, required integrations, and explicit exclusions.")
        if p.get("size") == "small":
            ask += "\n\n" + SMALL_PRD
        if p["purpose"]:
            ask += (f"\n\nThis product was assessed and planned, and is being built {PURPOSES[p['purpose']]}. Read "
                    "docs/ASSESSMENT.md and docs/PLAN.md first, and keep the requirements within the planned scope.")
        if p["feedback"]:
            ask += f"\n\nThe CEO sent the previous version back. Revise docs/PRD.md to address this:\n{p['feedback']}"
        self.db.log("work", f"{pm['name']} is writing the requirements.", p["id"], actor=pm["name"])
        prd_ticket = self._stage_ticket(p["id"], "stage-requirements", f"Requirements for {p['name']}", pm,
                                        p["brief"], reporter=self.s.ceo_name)
        res = self.runtime.run(pm, ask, ws, project_id=p["id"], meta={"ticket_id": prd_ticket})
        if not self._read(ws, "docs/PRD.md"):
            ws.write_file("docs/PRD.md", res.text or p["brief"])
        ws.commit(f"Requirements ({pm['name']})")
        note(self.db, prd_ticket, pm["name"], "Requirements written to docs/PRD.md.\n" + (res.text or "")[:1500])
        authors = [pm["id"]]
        for role in self.org.staffed_roles("designer"):
            designer = self.org.pick(role=role["id"])
            ask = (f"Project \"{p['name']}\". Read docs/PRD.md, then write the design to docs/DESIGN.md. "
                   "For a graphical product, also create docs/design/prototype.html: a self-contained visual "
                   "prototype of the main screens, with no external scripts or services. Show desktop/mobile "
                   "layout, typography, spacing, navigation, and loading, empty, error and success states. "
                   "Explain visual choices and how builders will match the approved prototype. "
                   "For a non-graphical product, explain why a visual prototype is not applicable. "
                   "This is an early design artifact for the existing CEO requirements approval, not a claim of working functionality.\n\n"
                   + VISUAL_DIRECTION)
            if p.get("size") == "small":
                ask += ("\n\nThis is a small project: keep docs/DESIGN.md to about one page, and do not create "
                        "docs/design/prototype.html. Describe the layout, states and wording in the document instead.")
            if p["feedback"]:
                ask += f"\n\nThe CEO sent the previous version back. Address this where it concerns the design:\n{p['feedback']}"
            self.db.log("work", f"{designer['name']} is designing the user experience.", p["id"], actor=designer["name"])
            note(self.db, prd_ticket, pm["name"], f"Handed to {designer['name']}, {where(self.db, role['id'])}, "
                 "for the user experience design.", kind="handoff")
            design_ticket = self._stage_ticket(p["id"], f"stage-design-{role['id']}", f"UX design for {p['name']}",
                                               designer, "Design the user experience from docs/PRD.md into docs/DESIGN.md.",
                                               reporter=pm["name"], handoff=where(self.db, pm["role"]))
            design = self.runtime.run(designer, ask, ws, project_id=p["id"], meta={"ticket_id": design_ticket})
            ws.commit(f"UX design ({designer['name']})")
            note(self.db, design_ticket, designer["name"], "Design written to docs/DESIGN.md.\n" + (design.text or "")[:1500])
            authors.append(designer["id"])
        self._stage_status(p["id"], "stage-requirements", "in_review", pm["name"], f"Submitted to {self._boss('ceo')} for approval.", kind="handoff")
        self._stage_status(p["id"], "stage-design-%", "in_review", "Vittics Builder", f"Submitted to {self._boss('ceo')} with the requirements.", kind="handoff", only=("in_progress",))
        summary = self._read(ws, "docs/PRD.md")
        if design := self._read(ws, "docs/DESIGN.md"):
            summary += f"\n\n----- docs/DESIGN.md -----\n{design}"
        if ws.resolve("docs/design/prototype.html").is_file():
            summary += "\n\nVisual prototype: docs/design/prototype.html. Review the screens before approving implementation."
        self._approval(p["id"], "prd", "ceo", f"Requirements for {p['name']}", summary,
                       {"agent_ids": authors, "file": "docs/PRD.md"})
        self._stage(p["id"], "prd_approval", "")

    @staticmethod
    def _review_diff(ws: Workspace, base: str | None, limit: int = 14000) -> str:
        """What this ticket changed, for the reviewers' prompt, so they need not explore the project to find out."""
        if not base:
            return ""
        skip = ("--", ".", ":(exclude)*.lock", ":(exclude)package-lock.json", ":(exclude)docs/VERIFICATION.json")
        try:
            stat = ws.git("diff", "--no-renames", "--stat=100", base, "HEAD", *skip).strip()
            diff = ws.git("diff", "--no-renames", "-U2", base, "HEAD", *skip)
        except Exception:
            return ""
        if not diff.strip():
            return ""
        if len(diff) > limit:
            diff = diff[:limit] + f"\n… [{len(diff) - limit} more characters of the diff; read the files for the rest]"
        return f"The changes of this ticket (git diff from where the builder started):\n{stat}\n\n{diff}\n\n"

    def _escalate(self, pid: int, task: dict) -> None:
        self._approval(pid, "escalation", "cto",
                       f"Task \"{task['title']}\" keeps failing review",
                       f"Sent back {task['attempts']} time(s). Latest findings:\n{task['feedback']}\n\n"
                       "Approve to accept the work as it stands. Reject with guidance to have it redone.",
                       {"task_id": task["id"]})

    def _escalate_orphans(self, pid: int) -> bool:
        """A ticket can fail without its escalation ever reaching the CTO (work interrupted, or tickets failing side
        by side). Send those now, instead of stopping on a ticket nobody is told about. True if any was sent."""
        waiting = {json.loads(a["payload"] or "{}").get("task_id") for a in self.db.all(
            "SELECT payload FROM approvals WHERE project_id=? AND kind='escalation' AND status='pending'", pid)}
        orphans = [t for t in self.db.all("SELECT * FROM tasks WHERE project_id=? AND status='failed' "
                                          "AND origin!='stage' ORDER BY id", pid) if t["id"] not in waiting]
        for task in orphans:
            self._escalate(pid, task)
        if orphans or waiting:
            self._stage(pid, "escalation")
        return bool(orphans)

    def _builder_roles(self) -> list[dict]:
        ids = sorted({a["role"] for a in self.org.staff(kind="builder")})
        return [self.org.role(r) for r in ids]

    def _micro(self, pid, kind='architecture'):
        row = self.db.one("SELECT payload FROM approvals WHERE project_id=? AND kind=? "
                          "AND status='approved' ORDER BY id DESC LIMIT 1", pid, kind)
        return bool(row and json.loads(row['payload']).get('micro') and self.small(pid))

    def _architecture(self, p: dict) -> None:
        ws = self.workspace(p)
        architect = self.org.pick(kind="planner")
        roles = self._builder_roles()
        if not architect:
            raise PipelineError("Nobody on staff can plan the work. Hire a role of kind 'planner' (e.g. architect).")
        if not roles:
            raise PipelineError("Nobody on staff can build. Hire at least one role of kind 'builder'.")
        role_list = "\n".join(f"- {r['id']}: {r['title']}" for r in roles)
        ask = (f"Project \"{p['name']}\". Read docs/PRD.md (and docs/DESIGN.md if it exists), then write the "
               "technical design to docs/ARCHITECTURE.md.\n"
               "Review existing backlog proposals first; consolidate overlapping work into one authoritative plan. Leave superseded proposals in backlog, not scheduled alongside the plan. Finish by calling submit_plan with the build tasks. Assign each task to one of these roles:\n"
               f"{role_list}\nUse only the roles this product needs. Where the team has them, include tasks for "
               "run/deploy setup, automated tests and user documentation.\n" + CONTRACT_GUIDE)
        ask += ("\nUse the smallest suitable stack. Prefer browser-native code for local tools. "
                "Separate independent tasks using shared interfaces. Only declare true dependencies. "
                "For npm ci, generate and commit the complete lockfile on the first ticket. "
                "Build production assets before preview. Include concrete evidence for each requested flow. "
                "For timers include a visible and accessible completion alert.")
        if p.get("purpose") == "commercial":
            ask += (f"\nThe requested product is commercial. Use {p['name']!r} consistently. "
                    "Declare a nonempty product.json requirements registry mapped to executable checks. "
                    "For web products declare serve.command and a health path.")
        native = requested_editor(p["brief"]) or re.search(
            r"\b(?:native|desktop|console) (?:2d |3d )?game\b", p["brief"], re.I)
        if native:
            ask += GAME_PLAN
        if p.get("size") != "small":
            ask += "\n\n" + TICKET_SIZE
        elif native:
            ask += "\nKeep the plan to one implementation ticket with tests if possible."
        else:
            ask += ("\n\nThis is a small project: plan as few build tasks as the PRD needs (usually one), "
                    "and keep product.json's checks to installation/build, tests and the main user flow. "
                    "Keep the stack as small as the PRD allows: no packages to install, no test framework, no browser "
                    "automation (no Playwright, Cypress or Selenium) and no build step. Use the language's built-in test "
                    "runner (for example `node --test`), put the logic in a plain module the tests can import, and plan "
                    "one build ticket for the app with its unit tests (several tickets cost more: each one re-reads the documents "
                    "and the earlier code). Do not plan a separate end-to-end test ticket.")
        if p.get("purpose") == "commercial":
            ask += f"\nUse product name {p['name']!r} in README and product.json. Include requirements and executable checks, and serve.command for web previews."
        if p["feedback"]:
            ask += f"\n\nThe CTO sent the previous design back. Address this:\n{p['feedback']}"
        arch_ticket = self._stage_ticket(p["id"], "stage-architecture", f"Architecture and build plan for {p['name']}",
                                         architect, "Design the system in docs/ARCHITECTURE.md, write product.json and "
                                         "submit the build plan.", reporter=self.s.cto_name,
                                         handoff="Product and Design (approved requirements)")
        meta = {"builder_roles": [r["id"] for r in roles], "ticket_id": arch_ticket}
        compact = self._micro(p['id'], 'prd') and not p['feedback'] and any(r['id']=='frontend_engineer' for r in roles)
        if compact:
            res = RunResult(completed=True, plan=[micro.scaffold(ws,p)])
        else:
            self.db.log("work", f"{architect['name']} is designing the system.", p["id"], actor=architect["name"])
            res = self.runtime.run(architect, ask, ws, project_id=p["id"], meta=meta)
        if not res.plan:
            res = self.runtime.run(architect, "The design is in docs/ARCHITECTURE.md but no plan was submitted. "
                                   f"Read it and call submit_plan now. Roles:\n{role_list}", ws,
                                   project_id=p["id"], meta=meta)
        if not res.plan:
            raise PipelineError(f"{architect['name']} did not submit a build plan. Run the project again to retry.")

        try:
            validate_plan(res.plan, {r["id"] for r in roles})
            if ws.resolve(CONTRACT).is_file():
                read_contract(ws)
        except (OSError, ValueError) as exc:
            raise PipelineError(str(exc)) from exc
        self.db.run("DELETE FROM ticket_comments WHERE task_id IN (SELECT id FROM tasks WHERE project_id=? "
                    "AND status!='done' AND origin IN ('plan', 'pipeline'))", p["id"])
        self.db.run("DELETE FROM tasks WHERE project_id=? AND status!='done' AND origin IN ('plan', 'pipeline')", p["id"])
        valid, keys = {r["id"] for r in roles}, set()
        for i, t in enumerate(res.plan, 1):
            key = re.sub(r"[^a-z0-9_-]+", "-", str(t.get("key") or f"task-{i}").lower()).strip("-") or f"task-{i}"
            while key in keys:
                key += "-x"
            keys.add(key)
            t["key"] = key
        for t in res.plan:
            deps = [d for d in (t.get("depends_on") or []) if d in keys and d != t["key"]]
            role = t.get("role") if t.get("role") in valid else roles[0]["id"]
            ts = now()
            # Reuse one matching, unstarted suggestion. Keep the existing history and scope.
            matches = self.db.all("SELECT id,description FROM tasks WHERE project_id=? AND origin='agent' "
                                  "AND status='backlog' AND role=? AND type='task' AND lower(trim(title))=lower(trim(?))",
                                  p['id'],role,t.get('title',t['key']))
            if len(matches)==1 and matches[0]['description'].strip()==t.get('description','').strip():
                tid = matches[0]['id']
                self.db.run("UPDATE tasks SET key=?,depends_on=?,status='todo',origin='plan',updated_at=? WHERE id=?",
                            t['key'],json.dumps(deps),ts,tid)
                note(self.db,tid,architect['name'],'Promoted existing suggestion into the approved plan.')
                continue
            tid = self.db.run(
                "INSERT INTO tasks (project_id, key, title, description, role, depends_on, status, reporter, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)", p["id"], t["key"], t.get("title", t["key"]),
                t.get("description", ""), role, json.dumps(deps), "todo", architect["name"], ts, ts)
            note(self.db, tid, architect["name"], f"Created from the build plan for {where(self.db, role)}."
                 + (f" Depends on: {', '.join(deps)}." if deps else ""))
        ws.commit(f"Architecture and plan ({architect['name']})")
        built = self.db.all("SELECT id FROM tasks WHERE project_id=? AND origin='plan' AND status='todo' ORDER BY id", p["id"])
        self._stage_status(p["id"], "stage-architecture", "in_review", architect["name"],
                           f"Plan submitted: {len(built)} build ticket(s) for Engineering "
                           f"({', '.join(ticket_key(t['id']) for t in built)}). Sent to {self._boss('cto')} for approval.",
                           kind="handoff")
        plan_text = "\n".join(f"- [{t['key']}] {t.get('title', '')} ({t.get('role', '')})" for t in res.plan)
        self._approval(p["id"], "architecture", "cto", f"Design and plan for {p['name']}",
                       f"Plan ({len(res.plan)} tasks):\n{plan_text}\n\n"
                       f"Acceptance checks ({CONTRACT}):\n{self._read(ws, CONTRACT) or '(none written)'}\n\n"
                       f"{self._read(ws, 'docs/ARCHITECTURE.md')}",
                       {"micro": compact, "agent_ids": [] if compact else [architect["id"]], "file": "docs/ARCHITECTURE.md",
                        "contract": self._read(ws, CONTRACT) or None})
        self._stage(p["id"], "architecture_approval", "")

    def _ready_tasks(self, pid: int) -> list[dict]:
        """To-do tickets whose dependencies are finished, most urgent first."""
        tasks = self.db.all(f"SELECT * FROM tasks WHERE project_id=? AND origin!='stage' ORDER BY {PRIORITY_ORDER}, id", pid)
        done = {t["key"] for t in tasks if t["status"] in ("done", "cancelled")}
        plan = [t for t in tasks if t["origin"] == "plan"]
        if plan and all(t["status"] in ("done", "cancelled") for t in plan):
            done.add("@build")                  # department work that needs the finished product can start
        return [t for t in tasks if t["status"] == "todo" and t["type"] != "question"
                and all(d in done for d in json.loads(t["depends_on"]))]

    def _next_task(self, pid: int) -> dict | None:
        ready = self._ready_tasks(pid)
        return ready[0] if ready else None

    def _build(self, p: dict) -> None:
        ws, pid = self.workspace(p), p["id"]
        if self._machine_gate(pid, editors_only=True):
            return
        if ws.ensure_ignores(shared=not p["source"]):   # projects from before 0.10.1 committed caches; stop that
            ws.commit("Ignore caches and build output")
        if self.db.one("SELECT 1 FROM approvals WHERE project_id=? AND kind='escalation' AND status='pending'", pid):
            self._stage(pid, "escalation")      # another failed ticket is still waiting for the CTO
            return
        while True:
            if pid in self._pause_requested or not self._budget_ok(pid) or not self._cycle_available(pid, consume=True):
                return
            self._check_staffing(pid)
            if not self._ready_tasks(pid):
                break
            batch = self._claim_batch(pid)
            if not batch:
                break
            if len(batch) == 1:
                self._solo.discard(batch[0]["id"])
                failed = [] if self._run_task(p, batch[0], ws) else [batch[0]]
            else:
                failed = self._run_parallel(p, batch, ws)
            if failed:
                for task in failed:
                    self._escalate(pid, self.db.one("SELECT * FROM tasks WHERE id=?", task["id"]))
                self._stage(pid, "escalation")
                return
        if self._escalate_orphans(pid):
            return
        stuck = self.db.all("SELECT key FROM tasks WHERE project_id=? AND origin!='stage' AND type!='question' "
                            "AND status NOT IN ('done', 'cancelled', 'backlog')", p["id"])
        if stuck:
            raise PipelineError("Tasks cannot start because their dependencies never finish: "
                                + ", ".join(t["key"] for t in stuck))
        # The builder may have introduced a marker or changed the required version.
        if self._machine_gate(pid, editors_only=True):
            return
        if p["kind"] == "task":
            self._task_finish(p, ws)
            return
        # While the release checks run, tickets agents file wait in the backlog instead of restarting them.
        self.releasing.add(pid)
        release_started = now()
        try:
            release_findings = []
            # Agents' sandboxes cannot reach Docker, databases, local ports or browsers, so the checks run here first:
            # real failures go straight back to Engineering, and QA reviews with the real results in hand.
            # Only the checks the CTO approved are run.
            if not self._contract_unchanged(p, ws):
                return
            waiver = self._waiver(p, ws)
            checked = self._current_release_evidence(pid, ws, waiver.get("ledger_id")) if waiver else None
            if checked:
                self.db.log("work", "Reusing executable verification for the unchanged candidate.", pid)
            else:
                self.db.log("work", "Running the product's acceptance checks on this computer.", pid)
                checked = self._host_checks(p, ws)
            ws.commit("Executable product verification")
            checked_head = ws.git("rev-parse", "HEAD").strip()
            if not checked["passed"]:
                self._release_failure(p, self._check_findings(checked))
                return
            # A sellable web product must declare how Vittics can run its
            # signed-off version. Without this, release appears ready while
            # Start preview can only fail later with "no serve command".
            contract = read_contract(ws)
            modern_commercial = p.get("purpose") == "commercial"
            if modern_commercial and not contract.get("requirements"):
                self._release_failure(p, ["Commercial product.json needs requirements mapped to executable checks."])
                return
            if modern_commercial and contract.get("name", "").strip().casefold() != p.get("name", "").strip().casefold():
                self._release_failure(
                    p,
                    [f"Commercial release product identity mismatch: project is {p['name']!r}, "
                     f"but product.json declares {contract.get('name')!r}. Rebuild the requested product; "
                     "generic or stale scaffolds cannot be released."],
                )
                return
            if modern_commercial:
                findings = brief_coverage(p.get("brief", ""), contract)
                if findings:
                    self._release_failure(p, findings)
                    return
                readme = ws.resolve("README.md")
                if readme.is_file():
                    readme_text = readme.read_text(encoding="utf-8", errors="replace")
                    if "demo library" in readme_text.casefold() or p["name"].casefold() not in readme_text.casefold():
                        self._release_failure(
                            p,
                            ["Commercial release README does not identify the approved product. "
                             "Remove stale scaffold documentation and regenerate product-specific documentation."],
                        )
                        return
                core = ws.resolve("src/core.py")
                if core.is_file() and 'return "core ok"' in self._read(ws, "src/core.py"):
                    self._release_failure(
                        p,
                        ["Commercial release still contains the generic scaffold marker 'core ok'. "
                         "Replace placeholder implementation with product-specific behavior."],
                    )
                    return
            serve = contract.get("serve")
            if modern_commercial and not contract.get("game_engine") and (
                    not isinstance(serve, dict) or not isinstance(serve.get("command"), str)
                    or not serve["command"].strip()):
                self._release_failure(
                    p,
                    ["Commercial web release is missing product.json serve.command. "
                     "Declare the preview setup, command, and health path before release approval."],
                )
                return
            qa = self.org.pick(kind="qa")
            if waiver:
                qa = None                      # the same source was already checked; the CTO accepted what only a person can check
                self.db.log("work", f"Release QA not repeated: {waiver['by']} accepted the human-only checks for this exact version.", p["id"])
            if qa:
                self.db.log("work", f"{qa['name']} is running the release check.", p["id"], actor=qa["name"])
                qa_ticket = self._stage_ticket(p["id"], "stage-release-qa", f"Release QA for {p['name']}", qa,
                                               "Check the whole product against docs/PRD.md and report in docs/QA_REPORT.md.",
                                               handoff="Engineering (all build tickets done)")
                if (self._micro(pid) and all(ws.resolve(f).is_file() for f in micro.FILES)
                        and not self.db.one("SELECT 1 FROM tasks WHERE project_id=? AND origin!='stage' "
                                            "AND key!='static-ui' AND status='done'",pid)):
                    integration = self._micro_qa(p, ws, qa, qa_ticket, checked)
                else:
                    shots = self._screenshots(p, ws)
                    integration = self.runtime.run(qa, "All build tasks are complete. Check the product as a whole against docs/PRD.md: "
                                 "install it, run the full test suite and try the main flows. Write what you ran and "
                                 "what you found to docs/QA_REPORT.md, including anything that does not work. "
                                 "If the sole blocker is missing verification access/evidence, set blocker_type to verification and list exact human-assisted steps in notes; do not propose code repairs. "
                                 "Finish by calling submit_review; request_changes if any required flow fails OR any required acceptance check has not been executed. Passing automated commands do not satisfy manual accessibility, visual or other unexecuted requirements. Supply the acceptance array in submit_review with a criterion-by-criterion evidence checklist; do not approve incomplete verification.\n\n"
                                 + (SCREENSHOT_QA if shots else "") + (SMALL_QA + "\n\n" if self.small(pid) else "")
                                 + evidence(checked),
                                 ws, project_id=p["id"], meta={"purpose": "integration", "ticket_id": qa_ticket,
                                                               **({"max_turns": 20} if self.small(pid) else {})})
                ws.commit(f"Release check ({qa['name']})")
                if not integration.completed or not integration.review or integration.review["verdict"] != "approve" or not self._read(ws, "docs/QA_REPORT.md"):
                    release_findings.append("Integration QA: " + ((integration.review or {}).get("notes") or "No completed approval verdict."))
                self._stage_status(p["id"], "stage-release-qa", "done", qa["name"], self._verdict(integration.review)
                                   + ("" if not release_findings else " Release remains blocked pending evidence or demonstrated defect repair."), kind="comment")
            elif not waiver:
                release_findings.append("No QA agent is staffed to validate the full product.")
            if qa and not integration.review:
                raise PipelineError("Release review returned no structured verdict. Work is preserved; "
                                    "a complete review is required before release. " + (integration.text or ""))
            verification_only = bool(release_findings and qa and integration.completed and integration.review
                and integration.review.get("blocker_type") == "verification"
                and integration.review.get("verdict") == "request_changes"
                and integration.review.get("acceptance")
                and any(c.get("status") == "unverified" for c in integration.review["acceptance"])
                and not any(c.get("status") == "failed" for c in integration.review["acceptance"]))
            if verification_only:
                release_findings.extend(
                    f"Missing check: {c['criterion']} — {c['evidence']}"
                    for c in integration.review["acceptance"] if c.get("status") == "unverified"
                )
                # QA can write tracked files. Refresh evidence before the hold if those inputs changed.
                if source_fingerprint(ws) != checked.get("source_sha256"):
                    checked = self._host_checks(p, ws)
                    ws.commit("Executable product verification")
                if not checked["passed"]:
                    self._release_failure(p, self._check_findings(checked))
                    return
                self._release_failure(p, release_findings, verification_only=True, ledger_id=checked.get("ledger_id"))
                return
            if release_findings:
                self._release_failure(p, release_findings, verification_only=verification_only)
                return
            open_findings = self._audit(p, ws, checked, checked_head)
            if open_findings is None:
                return
            if open_findings:
                self._release_failure(p, ["UNRESOLVED AUDIT FINDINGS", *open_findings])
                return
            if self._next_task(p["id"]):
                self.db.log("work", "The team filed new tickets during the release checks; building those first.", p["id"])
                return
            if not self._contract_unchanged(p, ws):
                return
            changed = [f for f in ws.git("diff", "--name-only", checked_head, "HEAD").splitlines() if f.strip()]
            if changed:    # Documentation can contain executable inputs; no blanket exemption.
                checked = self._host_checks(p, ws)
                ws.commit("Executable product verification")
            if not checked["passed"]:
                self._release_failure(p, self._check_findings(checked))
                return
            report = self._read(ws, "docs/QA_REPORT.md") or "No QA report was produced."
            audits = sorted((ws.root / "docs" / "audits").glob("*.md")) if (ws.root / "docs" / "audits").is_dir() else []
            report += "\n\nExecutable acceptance checks passed. Evidence: docs/VERIFICATION.json"
            if audits:
                report += "\n\nAudit reports: " + ", ".join(f"docs/audits/{a.name}" for a in audits)
            later = self.db.all("SELECT id, title FROM tasks WHERE project_id=? AND origin='agent' AND status='backlog' "
                                "AND created_at>=? ORDER BY id", pid, release_started)
            if later:
                report += ("\n\nFiled by the team during the release and waiting in the backlog for you to triage "
                           "(not built into this release):\n" + "\n".join(f"- {ticket_key(t['id'])} {t['title']}" for t in later))
            if (ratio := self._docs_ratio(ws)):
                report += "\n\n" + ratio
            if waiver and waiver.get("verified"):
                report += f"\n\nManual verification reported by {waiver['by']}: {waiver['reason']}"
            elif waiver:
                report += (f"\n\nNot checked by a person: {waiver['by']} accepted the checks only a person can do "
                           f"(real keys, zoom, contrast, screen reader) without doing them. Their reason: {waiver['reason']}")
            inconclusive = self._inconclusive.pop(pid, [])
            if inconclusive:
                report += ("\n\nAudits without a verdict (review their reports yourself before approving):\n"
                           + "\n".join(f"- {line}" for line in inconclusive))
            gaps = self._audit_gaps.pop(pid, [])
            if gaps:
                report += "\n\nMissing audit evidence (verify before approving):\n" + "\n".join(f"- {g}" for g in gaps)
                inconclusive.extend(gaps)  # keep automatic release disabled
            self._approval(p["id"], "release", "cto", f"Release {p['name']}", report,
                           {"verified_head": ws.git("rev-parse", "HEAD"), "inconclusive": inconclusive,
                            "ledger_id": checked.get('ledger_id'),
                            "manual_waived": bool(waiver and not waiver.get("verified"))})
            self._stage(p["id"], "release_approval")
        finally:
            self.releasing.discard(pid)

    def _micro_qa(self, p, ws, qa, ticket, checked):
        browser = (self.s.raw.get('tools') or {}).get('browser') or {}
        observations = 'Rendered browser checks unavailable.'
        if self.s.screenshots and browser.get('enabled') and qa['role'] in browser.get('roles',[]):
            from .browser import static_layout
            try:
                observations = static_layout(ws, browser)
            except Exception as exc:
                self.db.log('warn', f'Browser observations unavailable ({type(exc).__name__}).', p['id'])
        elif self.s.screenshots:
            self._screenshots(p,ws)
        self.db.log('work', observations, p['id'])
        source = '\n'.join(f"--- {f}\n{ws.read_file(f)}" for f in micro.FILES)
        prompt = ("Independent final QA. Review code, design and test coverage against each numbered requirement. "
                  "Use host results, report actual defects and missing evidence separately. Never infer screen reader "
                  "speech from markup. Use blocker_type verification when only evidence is missing. "
                  "Do not edit files. Submit review with one acceptance entry per number, in order. "
                  "Include concrete evidence and steps for outstanding checks.\n" + ws.read_file('docs/PRD.md')
                  + '\n' + ws.read_file('docs/DESIGN.md') + evidence(checked) + '\n' + observations + '\n' + source)
        review = self.runtime.run(qa, prompt, ws, project_id=p['id'], only_tools={'submit_review'},
                                  meta={'micro':'qa','purpose':'integration','ticket_id':ticket})
        if review.completed and review.review:
            if review.review['verdict'] == 'approve':
                criteria = {x['criterion'] for x in review.review.get('acceptance', [])}
                if len(criteria) != len(micro.requirements(p['brief'])):
                    raise PipelineError('Incomplete independent QA evidence. Resume release review.')
                # This workflow provides browser observations, never an audio transcript.
                # Only a human can attest to speech through the existing verification gate.
                review.review.update(verdict='request_changes', blocker_type='verification',
                                     notes='Confirm audible screen reader feedback for results and errors.')
                review.review['acceptance'].append(dict(criterion='Screen reader speech',
                    status='unverified', evidence='Listen to the result, error and clear announcements.'))
            ws.write_file('docs/QA_REPORT.md', '# Independent QA\n' + review.review['notes'] + '\n' +
                          '\n'.join(f"- {c['criterion']} ({c['status']}): {c['evidence']}"
                                    for c in review.review.get('acceptance',[])))
        return review

    def _screenshots(self, p: dict, ws: Workspace) -> bool:
        """Screenshots of the page (desktop and phone width) for release QA, taken with Chrome or Edge on this computer.
        They go in .shots/, which git ignores, so they never change what was verified. False when there is nothing to show."""
        if not self.s.screenshots:
            return False
        import shutil, tempfile
        page = next((ws.root / n for n in ("index.html", "public/index.html", "dist/index.html", "docs/index.html")
                     if (ws.root / n).is_file()), None)
        browser = next((b for b in (shutil.which(n) for n in ("google-chrome", "chromium", "chrome", "msedge", "microsoft-edge")) if b), None) \
            or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") if Path(c).is_file()), None)
        if not page or not browser:
            return False
        shots = ws.root / ".shots"
        try:
            shots.mkdir(exist_ok=True)
            exclude = ws.root / ".git" / "info" / "exclude"
            if exclude.parent.is_dir() and ".shots/" not in (exclude.read_text("utf-8", "replace") if exclude.exists() else ""):
                with exclude.open("a", encoding="utf-8") as f:
                    f.write("\n.shots/\n")
            for old in shots.glob("*.png"):          # never leave a picture of an earlier version
                old.unlink()
            done = 0
            # Chrome will not open a window narrower than about 500px, so the phone view is the page in a 390px frame
            # (its media queries answer to the frame's width).
            frame = shots / "phone.html"
            frame.write_text('<!doctype html><body style="margin:0;background:#888"><iframe src="' + page.as_uri() +
                             '" style="width:390px;height:800px;border:0;background:#fff"></iframe>', encoding="utf-8")
            for name, size, target in (("desktop", "1280,800", page), ("mobile", "390,800", frame)):
                with tempfile.TemporaryDirectory(prefix="vittics-shot-") as profile:
                    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                                    f"--user-data-dir={profile}", f"--window-size={size}", "--virtual-time-budget=3000",
                                    f"--screenshot={shots / (name + '.png')}", target.as_uri()],
                                   capture_output=True, timeout=45)
                done += (shots / f"{name}.png").is_file()
            if done:
                self.db.log("work", "Took screenshots of the page for release QA.", p["id"])
            return done == 2
        except Exception as exc:                 # no screenshots is not a reason to stop a release
            self.db.log("warn", f"Screenshots were not taken: {exc}", p["id"])
            return False

    def _audit(self, p: dict, ws: Workspace, checked: dict | None = None, checked_head: str | None = None) -> list[str] | None:
        """Run every staffed auditor role over the finished product. Returns None
        if fix tasks were raised (build continues), else the findings still open."""
        pid, findings = p["id"], []
        self._inconclusive[pid] = []
        self._audit_gaps[pid] = []
        if self.small(pid):
            return []                            # small projects: release QA and the checks, no audits
        for role in self.org.staffed_roles("auditor"):
            auditor = self.org.pick(role=role["id"])
            self.db.log("work", f"{auditor['name']} is running the {role['title'].lower()} audit.", pid, actor=auditor["name"])
            audit_ticket = self._stage_ticket(pid, f"stage-audit-{role['id']}", f"{role['title']} audit for {p['name']}",
                                              auditor, f"Audit the product and report in docs/audits/{role['id']}.md.",
                                              handoff="Quality (release QA passed)")
            supplied = ""
            if checked is not None and checked_head:
                changed = ws.git("diff", "--name-only", checked_head).splitlines()
                changed += ws.git("ls-files", "--others", "--exclude-standard").splitlines()
                report_only = lambda name: name == "docs/QA_REPORT.md" or (name.startswith("docs/audits/") and name.endswith(".md"))
                if all(report_only(name) for name in changed):
                    supplied = ("\n\nAuthorized host results for candidate " + checked_head + ":\n" + evidence(checked)
                        + "\nOnly review-report files may have changed since these results. Reuse this evidence; "
                        "do not repeat the full suite solely because your sandbox cannot execute it. "
                        "Request a focused approved check only for a changed runtime input, an uncovered requirement, "
                        "or a concrete suspected regression. State that reason.")
                else:
                    supplied = "\n\nRuntime inputs changed since the previous host checks; do not treat their results as current."
            ask = (f"All build tasks for \"{p['name']}\" are complete. Audit the whole product in the workspace "
                   f"against docs/PRD.md and docs/ARCHITECTURE.md. Write your report to docs/audits/{role['id']}.md, "
                   "then finish by calling submit_review. Use request_changes only for findings that must be fixed "
                   "before release, and list exactly what to fix. Distinguish blockers for the approved current release "
                   "scope from future production or distribution requirements. Never waive an applicable security "
                   "or licence requirement, but do not silently expand the approved scope. If only evidence is missing, use request_changes with blocker_type verification, list unverified criteria and say exactly how to verify them." + supplied)
            for attempt in (1, 2):
                res = self.runtime.run(auditor, ask, ws, project_id=pid, meta={"ticket_id": audit_ticket})
                ws.commit(f"{role['title']} audit ({auditor['name']})")
                if res.completed and res.review and self._read(ws, f"docs/audits/{role['id']}.md"):
                    break
                ask += ("\n\nYour previous audit run ended without a verdict. Finish this run with your report and "
                        "submit_review; do not leave commands running, because you are not resumed afterwards.")
            self._stage_status(pid, f"stage-audit-{role['id']}", "done", auditor["name"], self._verdict(res.review),
                               kind="comment")
            if not res.completed or not res.review or not self._read(ws, f"docs/audits/{role['id']}.md"):
                # Twice without a verdict is not a finding: tell the CTO at the release review instead of filing work.
                self._inconclusive[pid].append(f"{role['title']} ({auditor['name']}) gave no verdict in two attempts.")
                self.db.log("warn", f"The {role['title'].lower()} audit gave no verdict; the CTO reviews it at release.",
                            pid, actor=auditor["name"])
            elif res.review.get("blocker_type") == "verification":
                gaps = [f"{item['criterion']}: {item['evidence']}" for item in res.review["acceptance"]
                        if item["status"] == "unverified"]
                self._audit_gaps[pid].append(f"{role['title']} requires verification: " + "; ".join(gaps))
            elif res.review["verdict"] != "approve":
                findings.append((role, auditor, res.review.get("notes") or "Changes requested without notes."))
        if not findings:
            return []
        rounds = {t["key"].split("-")[1] for t in self.db.all(
            "SELECT key FROM tasks WHERE project_id=? AND key LIKE 'audit-%'", pid)}
        if len(rounds) >= self.max_rework(pid):
            return [f"{role['title']}: {notes}" for role, _, notes in findings]
        for role, auditor, notes in findings:
            fix = self._fix_task(pid, f"Fix {role['title'].lower()} audit findings",
                           f"{auditor['name']} ({role['title']}) audited the product and requires these fixes "
                           f"before release:\n{notes}\n\nFull report: docs/audits/{role['id']}.md",
                           key=f"audit-{len(rounds) + 1}-{role['id']}", reporter=auditor["name"])
            self._stage_status(pid, f"stage-audit-{role['id']}", "done", auditor["name"],
                               f"Filed {ticket_key(fix)} for {where(self.db, self._fix_role(pid))} to fix the findings.",
                               kind="handoff")
        self.db.log("work", f"Audits raised {len(findings)} fix task(s).", pid)
        return None

    def _approved_contract(self, pid: int) -> str | None:
        """The product.json text the CTO last approved, with the design or as a later change."""
        row = self.db.one("SELECT payload FROM approvals WHERE project_id=? AND status='approved' "
                          "AND kind IN ('architecture', 'contract') ORDER BY id DESC LIMIT 1", pid)
        return json.loads(row["payload"]).get("contract") if row else None

    def _contract_unchanged(self, p: dict, ws: Workspace) -> bool:
        """Agents may not rewrite the acceptance checks the CTO approved; any change goes back to the CTO."""
        approved, current = self._approved_contract(p["id"]), self._read(ws, CONTRACT) or None
        if same_contract(current, approved):
            return True
        diff = "\n".join(difflib.unified_diff((approved or "").splitlines(), (current or "").splitlines(),
                                              "approved/product.json", "current/product.json", lineterm=""))
        self._approval(p["id"], "contract", "cto", f"Acceptance checks changed for {p['name']}",
                       "The team changed product.json after you approved it. Approve to accept the new checks. "
                       "Send back to restore the approved checks and pass your feedback to the team.\n\n" + diff,
                       {"contract": current, "approved": approved})
        self._stage(p["id"], "contract_review")
        return False

    @timed_stage("acceptance_checks")
    def _host_checks(self, p: dict, ws: Workspace, record: bool = True, *, ids=None) -> dict:
        """Run product.json's checks on this computer (not in an agent's sandbox), with the project's keys."""
        vault = getattr(self.runtime, "vault", None)
        current = ws.resolve(CONTRACT)
        if not current.is_file() or not same_contract(current.read_text(encoding="utf-8"), self._approved_contract(p["id"])):
            return {"passed": False, "checks": [], "errors": ["Acceptance contract changed or has not been approved; no host commands ran."], "recorded": False}
        before = source_fingerprint(ws) if record else None
        source_commit = ws.git('rev-parse', 'HEAD') if record else None
        report = verify_product(ws, vault.env(p["id"]) if vault else None,
                              (lambda text: vault.redact(p["id"], text)) if vault else None,
                              timeout=self.s.check_timeout, record=record, ids=ids, machine=self.machine)
        if record:
            report['source_sha256'] = before
            try:
                unchanged = source_fingerprint(ws) == before and ws.git('rev-parse', 'HEAD') == source_commit
            except (OSError, ValueError):
                unchanged = False
            if not unchanged:
                report['errors'].append('Tracked inputs changed during verification; rerun on a stable candidate.')
                report['passed'] = report['release_eligible'] = False
            report['ledger_id'] = self.db.run(
                "INSERT INTO verification_runs (project_id,source_commit,report,created_at) VALUES (?,?,?,?)",
                p['id'], source_commit, json.dumps(report), now())
        return report

    @staticmethod
    def _check_findings(report: dict) -> list[str]:
        return [*report["errors"], *(f"Check {c['id']} failed when run on this computer: {c['output']}"
                                     for c in report["checks"] if not c["passed"])]

    @staticmethod
    def _docs_ratio(ws: Workspace) -> str:
        """Words of documents against lines of code, so a project that wrote far more than it built is visible."""
        try:
            files = ws.git("ls-files").splitlines()
            words = lines = 0
            for name in files:
                path = ws.root / name
                if not path.is_file() or path.stat().st_size > 2_000_000:
                    continue
                if name.endswith(".md") or name.startswith("docs/"):
                    words += len(path.read_text(errors="ignore").split())
                elif path.suffix in (".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".go", ".rs", ".java", ".rb", ".php"):
                    lines += len(path.read_text(errors="ignore").splitlines())
        except Exception:
            return ""
        if words < 2000 or lines == 0 or words / lines < 15:
            return ""
        return (f"Documents: about {words:,} words for {lines:,} lines of code ({words // lines} words per line). "
                "That is a lot of writing for this much product; consider trimming before it is maintained.")

    def _source(self, p: dict) -> str:
        try:
            return source_fingerprint(self.workspace(p))
        except Exception:
            return ""

    def _waiver(self, p: dict, ws: Workspace) -> dict | None:
        """The CTO's recorded resolution of missing checks for this exact source."""
        row = self.db.one("SELECT waiver FROM projects WHERE id=?", p["id"])
        w = json.loads(row["waiver"]) if row and row["waiver"] else None
        try:
            return w if w and w.get("source") and w["source"] == source_fingerprint(ws) else None
        except Exception:
            return None

    def _current_release_evidence(self, pid: int, ws: Workspace, ledger_id: int | None) -> dict | None:
        entry = self.db.one("SELECT report FROM verification_runs WHERE id=? AND project_id=?", ledger_id, pid)
        proof = json.loads(entry["report"]) if entry else {}
        if (proof.get("release_eligible") and proof.get("source_sha256") == source_fingerprint(ws)
                and proof.get("verifier") == verifier_identity()):
            return {**proof, "ledger_id": ledger_id}
        return None

    def _release_failure(self, p: dict, findings: list[str], *, verification_only: bool = False,
                         ledger_id: int | None = None, candidate_source: str | None = None) -> None:
        pid = p["id"]
        if verification_only:
            self._approval(pid, "release_blocked", "cto", f"Human verification required for {p['name']}",
                           "\n".join(findings) + "\n\nRelease remains blocked. Complete the missing checks on the current candidate, "
                           "then record the results using Confirm missing checks passed.",
                           {"verification_only": True, "source": candidate_source if candidate_source is not None else self._source(p), "ledger_id": ledger_id})
            self._stage(pid, "release_blocked")
            return
        if self.runtime.learning:
            self.runtime.learning.settle_project(pid, False, "Vittics Builder", "the release checks then failed")
        rounds = self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND key LIKE 'verify-%'", pid)["n"]
        feedback = "\n".join(findings)
        if self.machine and (hints := self.machine.explain(feedback)):
            feedback += "\n\nThis computer may be the problem, not the code:\n" + "\n".join(f"- {h}" for h in hints)
            self.db.log("machine", "Release checks failed on a missing command: " + " ".join(hints), pid)
        if rounds < self.max_rework(pid):
            task = p["kind"] == "task"
            self._fix_task(pid, "Make the failing checks pass" if task else "Repair product acceptance failures",
                           feedback + ("" if task else "\n" + CONTRACT_GUIDE), key=f"verify-{rounds + 1}")
            self.db.log("work", f"{'Checks' if task else 'Product verification'} failed; repair task created.", pid)
        else:
            self._approval(pid, "release_blocked", "cto", f"Release checks failed for {p['name']}", feedback,
                           {})
            self._stage(pid, "release_blocked")

    # ---- parallel work and staffing ----------------------------------------
    def _claim_batch(self, pid: int) -> list[dict]:
        """Give up to max_parallel ready tickets to distinct free agents. Returns the claimed tickets."""
        ready, busy, batch = self._ready_tasks(pid), set(), []
        if len(ready) > 1 and self.s.max_parallel > 1:
            # Within a priority, free the most downstream tickets first.
            from collections import Counter
            from .tickets import PRIORITIES
            dependents = Counter(d for row in self.db.all(
                "SELECT depends_on FROM tasks WHERE project_id=? AND status='todo'",pid)
                for d in json.loads(row['depends_on']))
            ready.sort(key=lambda t: (PRIORITIES.index(t['priority']), -dependents[t['key']]))
        solo = [t for t in ready if t["id"] in self._solo]
        limit = 1 if solo else self.s.max_parallel
        for task in solo[:1] or ready:
            if len(batch) >= limit:
                break
            agent = self._free_agent(task, pid, busy)
            if not agent:
                continue                        # everyone who can do it is busy: it waits for the next round
            busy.add(agent["id"])
            if self.swarms:
                self.swarms.assign(pid, task['id'], agent)
            self.db.run("UPDATE tasks SET assignee_id=?, updated_at=? WHERE id=?", agent["id"], now(), task["id"])
            batch.append(self.db.one("SELECT * FROM tasks WHERE id=?", task["id"]))
        if ready and not batch:
            raise PipelineError(f"Nobody on staff can take task '{ready[0]['key']}'. Hire a builder.")
        return batch

    def _free_agent(self, task: dict, pid: int, busy: set[int]) -> dict | None:
        """Rework stays with the same seat; new work goes to the least-loaded free agent in the role."""
        if self.swarms:
            return self.swarms.pick(task, pid, busy)
        if task["assignee_id"]:
            prev = self.db.one("SELECT * FROM agents WHERE id=?", task["assignee_id"])
            holder = prev and self.db.one("SELECT * FROM agents WHERE seat=? AND status!='fired'", prev["seat"])
            if holder and holder["role"] == task["role"]:
                return None if holder["id"] in busy else holder
        agent = self.org.pick(role=task["role"], project_id=pid, exclude=busy)
        if agent or self.org.staff(role=task["role"]):
            return agent
        return self.org.pick(kind="builder", project_id=pid, exclude=busy)

    def _run_parallel(self, p: dict, batch: list[dict], ws: Workspace) -> list[dict]:
        """Work several tickets at once, each in its own git worktree, merging each into main as it passes."""
        pid, results, errors = p["id"], {}, []
        if ws.changed_files() != "(no uncommitted changes)":
            ws.commit("Work in progress before parallel tickets")
        root = self.s.workspaces / ".worktrees"
        self.db.log("work", f"Working {len(batch)} tickets in parallel: "
                    + ", ".join(ticket_key(t["id"]) for t in batch), pid)

        def work(task: dict) -> None:
            branch, path = f"ticket/t-{task['id']}", root / f"{pid:03d}-t{task['id']}"
            try:
                ws.add_worktree(path, branch)
                wt = Workspace(path, mode=self.s.sandbox_mode, docker_image=self.s.docker_image,
                               docker_network=self.s.docker_network, timeout=self.s.command_timeout)
                ok = self._run_task(p, task, wt)
                if wt.changed_files() != "(no uncommitted changes)":
                    wt.commit(f"[{task['key']}] work in progress")
                results[task["id"]] = self._merge_ticket(p, task, ws, branch, ok)
            except Exception as exc:            # retain the candidate before removing its worktree
                if 'wt' in locals():
                    try:
                        wt.commit(f"[{task['key']}] interrupted work")
                        recovery = f"recovery/t-{task['id']}-{time.time_ns()}"
                        ws.git("branch", recovery, branch)
                        note(self.db, task["id"], "Vittics Builder",
                             f"Interrupted candidate preserved on {recovery} before retry.")
                        self._merge_ticket(p, task, ws, branch, False)
                    except Exception as preserve_error:
                        errors.append(preserve_error)
                errors.append(exc)
            finally:
                try:
                    ws.remove_worktree(path, branch)
                except Exception as exc:
                    errors.append(exc)

        threads = [threading.Thread(target=work, args=(t,), name=f"ticket-{t['id']}") for t in batch]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise errors[0]
        return [t for t in batch if results.get(t["id"]) is False]

    def _merge_ticket(self, p: dict, task: dict, ws: Workspace, branch: str, ok: bool) -> bool:
        """Merge a ticket's branch into main. A conflict sends passed work back to be redone on the latest code."""
        current = self.db.one("SELECT * FROM tasks WHERE id=?", task["id"])
        agent = self.org.agent(current["assignee_id"]) if current["assignee_id"] else None
        conflicts = ws.merge(branch, f"Merge {ticket_key(task['id'])} [{task['key']}] {task['title']}")
        if not conflicts:
            if current["status"] == "done":
                note(self.db, task["id"], "Vittics Builder", "Merged into the main code.")
            return ok
        files = ", ".join(conflicts[:10])
        if current["status"] != "done":
            note(self.db, task["id"], "Vittics Builder", f"This attempt could not be merged (conflicts in {files}); "
                 "it was set aside.", kind="handoff")
            return ok
        # Not the agent's fault, so it does not count as a failed attempt. Redone alone, it cannot conflict again.
        feedback = (f"Your work passed review but conflicts with changes merged meanwhile in: {files}. "
                    "Redo it on top of the latest code; keep the other changes working.")
        self.db.run("UPDATE tasks SET status='todo', feedback=?, updated_at=? WHERE id=?", feedback, now(), task["id"])
        self._solo.add(task["id"])
        note(self.db, task["id"], "Vittics Builder", f"Sent back to {agent['name'] if agent else 'the team'} to redo alone "
             f"on the latest code: {feedback}", kind="handoff")
        self.db.log("work", f"[{task['key']}] conflicted with merged work; it will be redone on its own.", p["id"])
        return True

    def _check_staffing(self, pid: int) -> None:
        """Ask the department's boss to hire when a role's waiting work outgrows its people."""
        demand = Counter(t["role"] for t in self._ready_tasks(pid))
        if self.swarms and self.swarms.scale(pid, demand):
            return
        for row in (dict(role=role, n=n) for role, n in demand.items()):
            staff = self.org.staff(role=row["role"])
            if not staff or len(staff) >= self.s.max_per_role or row["n"] < self.s.hire_when_waiting * len(staff):
                continue
            asks = [json.loads(a["payload"]) | {"status": a["status"]} for a in self.db.all(
                "SELECT payload, status FROM approvals WHERE kind='hire' AND status IN ('pending', 'rejected') "
                "ORDER BY id DESC")]
            asks = [a for a in asks if a.get("role") == row["role"]]
            if any(a["status"] == "pending" for a in asks):
                continue
            declined = next((a for a in asks if a["status"] == "rejected"), None)
            if declined and declined.get("staff") == len(staff) and row["n"] <= declined.get("waiting", 0):
                continue                         # declined before, and the queue has not grown since
            role = self.org.role(row["role"])
            boss = self.db.one("SELECT reports_to FROM departments WHERE id=?", role["department"])["reports_to"]
            summary = (f"{row['n']} tickets are waiting for {where(self.db, role['id'])}, which has {len(staff)} "
                       f"agent(s): {', '.join(a['name'] for a in staff)}. Each agent works one ticket at a time, and "
                       f"the team works up to {self.s.max_parallel} tickets in parallel per project, so another "
                       f"{role['title']} would clear this queue sooner. Each extra agent adds model cost.\n\n"
                       "Approve to hire one more (seat and name are assigned automatically). "
                       "Send back to keep the team as it is.")
            self._approval(pid, "hire", boss, f"Hire another {role['title']}?", summary,
                           {"role": role["id"], "waiting": row["n"], "staff": len(staff)})

    def _checkers(self, pid: int | None = None, *, task=None, paths=None) -> list[dict]:
        """Roles that check each ticket, by review_mode (light for a small project). Fewer checks cost less;
        release QA always runs, and the audits for standard projects."""
        staffed = self.org.staffed_roles("reviewer", "qa")
        mode = "light" if pid is not None and self.small(pid) else self.s.review_mode
        if self.s.review_mode == 'adaptive':
            from .review_policy import review_level
            mode, reason = review_level(task or {}, paths or [])
            if pid is not None:
                self.db.log('review_policy', f'Adaptive review: {mode}. {reason}.', pid)
        if mode == "thorough":
            return staffed
        reviewers = sorted((r for r in staffed if r["kind"] == "reviewer"), key=lambda r: r["id"] != "code_reviewer")
        qa = [r for r in staffed if r["kind"] == "qa"]
        if mode == "light":
            return (reviewers or qa)[:1]
        return reviewers[:1] + qa[:1]

    def _assignee(self, task: dict, pid: int) -> dict | None:
        """Rework stays with the same seat (or its new holder); new work goes to whoever is free."""
        if task["assignee_id"]:
            prev = self.db.one("SELECT * FROM agents WHERE id=?", task["assignee_id"])
            holder = prev and self.db.one("SELECT * FROM agents WHERE seat=? AND status!='fired'", prev["seat"])
            if holder:
                return holder
        return self.org.pick(role=task["role"], project_id=pid) or self.org.pick(kind="builder", project_id=pid)

    def _reserve_builder_start(self, pid: int, tid: int) -> None:
        """Durably bound actual rebuild launches across tickets, including merge retries.

        Review-only checkpoint resumes do not call this. Interrupted launches
        remain charged: they may already have consumed tokens or changed files.
        """
        try:
            limit = project_limit(self.db, self.s, pid, 'repairs')
        except ValueError as exc:
            raise PipelineError(str(exc)) from exc
        with self.db.lock:
            self.db.conn.execute('SAVEPOINT builder_reservation')
            try:
                # Acquire the SQLite write lock before reading counters, including
                # when another process shares the company database.
                self.db.run('UPDATE projects SET repair_starts=repair_starts WHERE id=?', pid)
                task = self.db.one('SELECT builder_starts, attempts, type FROM tasks WHERE id=? AND project_id=?', tid, pid)
                if not task:
                    raise PipelineError('Builder task does not belong to this project.')
                repair = task['builder_starts'] > 0 or task['attempts'] > 0 or task['type'] == 'bug'
                used = self.db.one('SELECT repair_starts FROM projects WHERE id=?', pid)['repair_starts']
                if repair and limit is not None and used >= limit:
                    raise ProjectLimit('repairs', used, limit)
                self.db.run('UPDATE tasks SET builder_starts=builder_starts+1 WHERE id=?', tid)
                if repair:
                    self.db.run('UPDATE projects SET repair_starts=repair_starts+1 WHERE id=?', pid)
            except BaseException:
                self.db.conn.execute('ROLLBACK TO builder_reservation')
                raise
            finally:
                self.db.conn.execute('RELEASE builder_reservation')

    def _run_task(self, p: dict, task: dict, ws: Workspace) -> bool:
        pid = p["id"]
        while True:
            task = self.db.one("SELECT * FROM tasks WHERE id=?", task["id"])
            agent = self._assignee(task, pid)
            if not agent:
                raise PipelineError(f"Nobody on staff can take task '{task['key']}'. Hire a builder.")
            self.db.run("UPDATE tasks SET status='in_progress', assignee_id=?, updated_at=? WHERE id=?",
                        agent["id"], now(), task["id"])
            self.db.log("work", f"{agent['name']} started [{task['key']}] {task['title']}"
                        + (f" (attempt {task['attempts'] + 1})" if task["attempts"] else ""), pid, actor=agent["name"])
            note(self.db, task["id"], agent["name"], "Started work" + (f" (attempt {task['attempts'] + 1})."
                                                                      if task["attempts"] else "."))
            department = (self.db.one("SELECT d.name FROM roles r JOIN departments d ON d.id=r.department "
                                      "WHERE r.id=?", agent["role"]) or {}).get("name")
            reading = ("Read only the files this ticket names and the acceptance criteria in docs/PRD.md that it "
                       "touches; do not read every document." if department in DOCUMENT_DEPARTMENTS else
                       "Read docs/PRD.md and docs/ARCHITECTURE.md (and docs/DESIGN.md if present) first, only the parts "
                       "this ticket needs.")
            ask = (f"Project \"{p['name']}\". {reading}\n\n"
                   f"Your task [{task['key']}]: {task['title']}\n{task['description']}\n\n"
                   "Done means: the work is in the workspace, tests exist and pass where they apply, "
                   "and nothing that worked before is broken.\n\n" + DOC_RULES
                   + ("\n\nUse the native editor's scene and UI system. Run approved gameplay checks and report any missing export prerequisites."
                      if requested_editor(p["brief"]) else "\n\n" + APPLY_DIRECTION if department not in DOCUMENT_DEPARTMENTS else "")
                   + ("\n\n" + SMALL_BUILD if self.small(pid) else ""))
            if task["feedback"]:
                ask += f"\n\nYour previous attempt was sent back. Fix these findings:\n{task['feedback']}"
            comments = self.db.all("SELECT author, body FROM (SELECT * FROM ticket_comments WHERE task_id=? "
                                   "AND kind IN ('comment', 'transfer') ORDER BY id DESC LIMIT 12) ORDER BY id", task["id"])
            bosses = {self.s.ceo_name: "CEO", self.s.cto_name: "CTO"}
            if comments:
                ask += ("\n\nRecent comments and transfers on this ticket. Instructions from the CEO or CTO "
                        "override everything else:\n"
                        + "\n".join(f"- {c['author']}{' (' + bosses[c['author']] + ')' if c['author'] in bosses else ''}: "
                                     f"{c['body']}" for c in comments))
            ask += (f"\n\nThis is ticket {ticket_key(task['id'])}, owned by {where(self.db, task['role'])}. Log your "
                    "progress on it, file tickets for anything outside it, and transfer it if another department "
                    "should own it.")
            meta = {"task_key": task["key"], "ticket_id": task["id"],
                    "skill_context": task["title"] + " " + task["description"] + (" debugging" if task["attempts"] or task["type"] == "bug" else "")}
            from .review_policy import SENSITIVE
            meta['complexity'] = ('sensitive' if SENSITIVE.search(meta['skill_context']) or task['attempts']
                                  else 'routine' if self.small(pid) else 'standard')
            checkpoint = None
            try:
                saved = json.loads(task["result"] or "{}")
                if (isinstance(saved, dict) and saved.get("review_checkpoint") == 1
                        and ws.changed_files() == "(no uncommitted changes)"
                        and saved.get("tree") == ws.git("rev-parse", "HEAD^{tree}").strip()
                        and saved.get("assignment") == {k: task[k] for k in ("title", "description", "role", "feedback")}):
                    checkpoint = saved
            except (ValueError, TypeError):
                pass
            review_base = None
            if checkpoint:
                review_base = checkpoint.get("review_base")
                res = RunResult(text=checkpoint["text"], completed=checkpoint["completed"],
                                route_id=checkpoint.get("route_id"))
                self.db.log("work", f"Resuming review of [{task['key']}] without rebuilding unchanged work.", pid)
            else:
                review_base = ws.git('rev-parse', 'HEAD').strip()
                try:
                    self._reserve_builder_start(pid, task['id'])
                except PipelineError:
                    self.db.run("UPDATE tasks SET status='todo', updated_at=? WHERE id=?", now(), task['id'])
                    raise
                if (self._micro(pid) and task['key'] == 'static-ui' and not task['attempts']
                        and not task['feedback'] and not any(ws.resolve(f).exists() for f in micro.FILES)):
                    meta.update(micro='build', skill_context=p['brief'])
                    directions = '\n'.join(c['body'] for c in comments if c['author'] in bosses)
                    directions += '\n' + task['title'] + '\n' + task['description']
                    res = self.runtime.run(agent, micro.prompt(ws,directions), ws, project_id=pid, meta=meta,
                                           only_tools=set())
                    try:
                        if not res.completed:
                            raise ValueError('Generation stopped before complete delivery.')
                        files = micro.unpack(res.text)
                    except ValueError as exc:
                        self.db.run("UPDATE tasks SET status='todo',feedback=? WHERE id=?",
                                    "The compact delivery was incomplete. Implement the approved plan in the workspace.",
                                    task['id'])
                        raise PipelineError(str(exc)) from exc
                    for name, body in files.items():
                        ws.write_file(name, body)
                    res.text = 'Delivered local HTML, CSS, production logic and tests.'
                else:
                    res = self.runtime.run(agent, ask + "\nIf using npm ci, generate the complete lockfile using npm install --package-lock-only --ignore-scripts and commit it. Never handwrite a partial lockfile.", ws, project_id=pid, meta=meta)
                meta.pop('micro', None)

            if res.transfer:                    # the agent handed the ticket to another department
                if ws.changed_files() != "(no uncommitted changes)":
                    ws.commit(f"[{task['key']}] work so far, before transfer ({agent['name']})")
                self.db.run("UPDATE tasks SET status='todo', role=?, assignee_id=NULL, attempts=0, result=?, "
                            "updated_at=? WHERE id=?", res.transfer["role"], res.text, now(), task["id"])
                if res.text:
                    note(self.db, task["id"], agent["name"], res.text[:2000], kind="comment")
                return True

            changed = ws.changed_files()
            ws.commit(f"[{task['key']}] candidate for review")
            # Retain the original path evidence across review-only resumptions.
            # Disable rename detection so moving source into docs cannot lower review.
            review_paths = (checkpoint.get('review_paths', []) if checkpoint else
                            [p for p in ws.git('diff', '--no-renames', '--name-only', '-z',
                                               review_base, 'HEAD').split('\0') if p])
            progress = {
                "review_checkpoint": 1, "tree": ws.git("rev-parse", "HEAD^{tree}").strip(),
                "text": res.text, "completed": res.completed, "route_id": res.route_id,
                "review_paths": review_paths, "review_base": review_base,
                "assignment": {k: task[k] for k in ("title", "description", "role", "feedback")}}
            if not checkpoint:
                self.db.run("UPDATE tasks SET result=? WHERE id=?", json.dumps(progress), task["id"])
            self.db.run("UPDATE tasks SET status='in_review', updated_at=? WHERE id=?", now(), task["id"])
            note(self.db, task["id"], agent["name"], "Submitted for review.\n" + (res.text or "")[:1500])
            findings, approved, scores, person_only, skipped = [], res.completed, [], [], []
            if not res.completed:
                findings.append("Builder did not finish within its turn budget.")
            diff_text = self._review_diff(ws, review_base)
            checked = ""
            defect = foundation_error(ws) if not p.get("source") else ""
            if defect:
                approved = False
                findings.append(defect)
                self.db.log("preflight", defect, pid)
            elif self.s.review_checks and ws.resolve(CONTRACT).is_file():
                if task["key"] in {"foundation", "scaffold", "app-shell"}:
                    try:
                        ids = [c["id"] for c in read_contract(ws)["checks"]
                               if re.fullmatch(r"npm\s+ci\s*&&\s*npm\s+run\s+build", c["command"].strip())]
                    except (ValueError, OSError):
                        ids = []
                    report = self._host_checks(p, ws, record=False, ids=ids or None)
                    for c in report["checks"]:
                        if ids and not c["passed"] and re.search(r"error TS\d+|npm (?:ERR!|error) code EUSAGE", c["output"]):
                            defect = f"Fix {c['id']} before review. " + c["output"][-1800:]
                            if "TS2882" in defect and "vite" in self._read(ws, "package.json"):
                                defect += " Check vite/client declarations in src/vite-env.d.ts."
                            approved = False
                            findings.append(defect)
                            self.db.log("preflight", defect, pid)
                else:
                    report = self._host_checks(p, ws, record=False)
                checked = ("\n\n" + evidence(report) + "\nA check may fail only because a later ticket has not built "
                           "its part yet: judge this task's part.")
                note(self.db, task["id"], "Vittics Builder", "Ran the acceptance checks on this computer: "
                     + ", ".join(f"{c['id']} {'passed' if c['passed'] else 'FAILED'}" for c in report["checks"])
                     + ("" if report["checks"] else "none defined") + ".", kind="comment")
            # A resumed review can reuse independent approvals only for the same
            # candidate, assignment, author, and check evidence.
            direction = self.db.one("SELECT id, author, body FROM ticket_comments WHERE task_id=? "
                                    "AND author IN (?,?) ORDER BY id DESC LIMIT 1",
                                    task["id"], self.s.ceo_name, self.s.cto_name)
            latest = f"Latest direction from {direction['author']}: {direction['body']}\n" if direction else ""
            decision = self.db.one("SELECT MAX(id) AS last FROM approvals WHERE project_id=? "
                                   "AND status IN ('approved','rejected')", pid)
            context = hashlib.sha256(json.dumps([direction, decision, checked, review_paths]).encode()).hexdigest()
            progress.update(context=context, author=agent["id"], approvals={})
            if checkpoint and checkpoint.get("context") == context and checkpoint.get("author") == agent["id"]:
                progress["approvals"] = checkpoint.get("approvals", {})
            checks = [] if defect else self._checkers(pid, task=task, paths=review_paths)
            compact = (self._micro(pid) and task['key']=='static-ui' and not task['attempts']
                       and self.s.review_mode == 'adaptive' and not task['feedback']
                       and micro.low_risk(ws, review_paths)
                       and any(c['id']=='code_reviewer' for c in checks) and len(checks)==2)
            if compact:
                checks = [c for c in checks if c['id']=='code_reviewer']
                diff_text = ws.read_file('docs/PRD.md') + '\n' + self._review_diff(ws, review_base, limit=50000)
                self.db.log('review_policy','Independent code review now, full QA at release for this single ticket.',pid)
            for check_role in checks:
                if (self._micro(pid) and check_role['kind']=='qa' and findings and not approved
                        and self.s.review_mode=='adaptive'):
                    self.db.log('review_policy','Defect requires a repair. QA will check the corrected revision.',pid)
                    continue
                checker = self.org.pick(role=check_role["id"], exclude=agent["id"])
                review_tools = {}
                if not checker and check_role["id"] == "qa_engineer" and agent["role"] == "qa_engineer":
                    checker = self.org.pick(role="test_automation_engineer", exclude=agent["id"])
                    if checker:
                        review_tools = dict(only_tools={"read_file", "list_files", "run_command"},
                                            extra_tools=["submit_review"])
                if not checker:
                    if self.small(pid):          # one QA seat that wrote the ticket cannot check it: the reviewer's check stands
                        skipped.append(check_role["title"])
                        self.db.log("review_policy", f"No independent {check_role['title']} for [{task['key']}]; "
                                    "the other check stands (small project).", pid)
                        continue
                    if self.s.review_mode == 'adaptive':
                        raise PipelineError(f"Adaptive review requires an independent {check_role['title']}. "
                                            "Review is incomplete; restore staffing before resuming.")
                    continue
                prior = progress["approvals"].get(check_role["id"])
                if prior and prior["checker"] == checker["id"]:
                    scores.append(prior["score"])
                    self.db.log("work", f"Reused {checker['name']}'s approval for [{task['key']}].", pid)
                    continue
                if compact:
                    meta.update(micro='review')
                    review_tools = dict(only_tools={'submit_review'})
                source = "qa" if check_role["kind"] == "qa" else "peer"
                note(self.db, task["id"], agent["name"], f"Handed to {checker['name']}, "
                     f"{where(self.db, check_role['id'])}, for review.", kind="handoff")
                check = self.runtime.run(
                    checker,
                    f"As {check_role['title']}, check task [{task['key']}] \"{task['title']}\" in project "
                    f"\"{p['name']}\", done by {agent['name']}.\n\nTask:\n{task['description']}\n\n"
                    f"{agent['name']}'s summary:\n{res.text}\n\nFiles changed (git status):\n{changed}\n\n"
                    f"{latest}{diff_text}"
                    "Requirements are in docs/PRD.md and the design in docs/ARCHITECTURE.md. "
                    "Finish by calling submit_review." + checked + "\n\n" + REVIEW_BUDGET,
                    ws, project_id=pid, **review_tools, meta={**meta, "author": agent["name"],
                                               "author_model": self.db.one('SELECT model FROM routing_decisions WHERE id=?',
                                                                           res.route_id)['model'] if res.route_id else agent['model']})
                note(self.db, task["id"], checker["name"], self._verdict(check.review), kind="comment")
                if not check.review:
                    self.db.log("warn", f"{checker['name']} gave no verdict on [{task['key']}].", pid)
                    detail = (check.text or "No structured review action was returned.")[-2000:]
                    raise PipelineError(f"{checker['name']} gave no valid verdict: {detail} Review is incomplete; "
                                        "resume to retry review without charging a builder rework attempt.")
                if not check.completed:
                    approved = False
                    findings.append(f"{checker['name']} did not complete the review.")
                rv = check.review
                if rv.get("blocker_type") != "verification":
                    scores.append(rv["score"])
                if self.runtime.learning:
                    self.runtime.learning.verdict(pid, task["id"], checker["id"], check.route_id, rv["verdict"], rv["score"],
                                                  unverifiable=rv.get("blocker_type") == "verification")
                if rv.get("blocker_type") != "verification":
                    self.perf.record(agent["id"], rv["score"], source=source, reviewer=checker["name"],
                                     notes=rv["notes"], task_id=task["id"], project_id=pid)
                if (check.completed and rv["verdict"] == "approve"
                        and ws.changed_files() == "(no uncommitted changes)"
                        and progress["tree"] == ws.git("rev-parse", "HEAD^{tree}").strip()):
                    progress["approvals"][check_role["id"]] = {"checker": checker["id"], "score": rv["score"]}
                    self.db.run("UPDATE tasks SET result=? WHERE id=?", json.dumps(progress), task["id"])
                if rv["verdict"] != "approve" and rv.get("blocker_type") == "verification":
                    # Nothing for the builder to fix: only a person can supply this evidence. Rework would just spend
                    # tokens, so the ticket passes and the gap is carried to the release check, where the CTO can accept it.
                    person_only.append(f"{checker['name']} ({check_role['title']}): {rv['notes']}")
                elif rv["verdict"] != "approve":
                    approved = False
                    findings.append(f"{checker['name']} ({check_role['title']}, {rv['score']:.0f}/100): {rv['notes']}")
            if skipped and not scores:           # nobody at all could check it: that is a staffing problem
                raise PipelineError(f"Review requires an independent {skipped[0]}. Review is incomplete; restore staffing before resuming.")
            if not defect:
                self.perf.evaluate(agent["id"])
            if not defect and res.route_id and self.runtime.router:
                self.runtime.router.evaluate(res.route_id, approved, sum(scores) / len(scores) if scores else None, lessons='\n'.join(findings))
            if not approved and self.runtime.memory:
                self.runtime.memory.remember(
                    f"Task {task['key']} failed review: " + '\n'.join(findings), 'Vittics Builder', pid,
                    category='failure', source=f"ticket:{task['id']};attempt:{task['attempts'] + 1}")
            if not approved and not defect and self.runtime.learning:
                if not self.small(pid):          # a small project is not worth a new house strategy
                    self.runtime.learning.after_failure(res.route_id, pid)

            if approved:
                ws.commit(f"[{task['key']}] {task['title']} ({agent['name']})")
                self.db.run("UPDATE tasks SET status='done', result=?, updated_at=? WHERE id=?",
                            res.text, now(), task["id"])
                self.db.log("work", f"[{task['key']}] passed review.", pid, actor=agent["name"])
                note(self.db, task["id"], agent["name"], "Passed review. Done."
                     + ("\n\nNot checked by a person (no rework asked; carried to the release check):\n" + "\n".join(person_only)
                        if person_only else ""))
                return True
            attempts = task["attempts"] + 1
            failed = attempts > self.max_rework(pid)
            self.db.run("UPDATE tasks SET status=?, attempts=?, feedback=?, result=?, updated_at=? WHERE id=?",
                        "failed" if failed else "todo", attempts, "\n".join(findings), res.text, now(), task["id"])
            self.db.log("work", f"[{task['key']}] sent back ({attempts}).", pid, actor=agent["name"])
            note(self.db, task["id"], "Vittics Builder", (f"Escalated to {self._boss('cto')} after {attempts} attempts:\n"
                 if failed else f"Sent back to {agent['name']}, {where(self.db, task['role'])} (attempt {attempts}):\n")
                 + "\n".join(findings), kind="handoff")
            if failed:
                return False

    def _autopilot_summary(self, pid: int) -> str:
        decided = self.db.all("SELECT title, feedback FROM approvals WHERE project_id=? AND decided_by LIKE 'Autopilot for %' "
                              "ORDER BY id", pid)
        if not decided:
            return ""
        return ("\n\nAutopilot decided these for you:\n"
                + "\n".join(f"- {a['title']}: {a['feedback'].removeprefix('Approved by autopilot: ')}" for a in decided))

    def _machine_gate(self, pid: int, editors_only: bool = False) -> bool:
        """Before building: if this computer lacks what the project needs, wait for a person to install it."""
        missing = self.machine.missing(pid, editors_only=editors_only) if self.machine else []
        if not missing:
            return False
        editors = any(t["id"] in GAME_TOOLS for t in missing)
        lines = []
        for tool in missing:
            if tool["id"] in GAME_TOOLS:
                reason = f"{tool['name']} ({', '.join(tool['needed_by'])})"
                if tool["required_versions"]:
                    reason += " requires " + ", ".join(tool["required_versions"])
                detail = tool["detail"] or tool["state"]
                self.db.log("machine", f"{reason}. {detail}", pid)
                lines.append(f"- {reason}\n  {detail}\n  {tool['install']['how']}")
                continue
            self.db.log("machine", f"This computer is missing {tool['name']}, which the project needs "
                        f"({'; '.join(tool['needed_by'])}).", pid)
            how = tool["install"]["how"]
            lines.append(f"- {tool['name']} (needed by {'; '.join(tool['needed_by'])})\n  "
                         + (f"Install from Machine, or run: {how}" if tool["install"]["auto"] else f"Run: {how}"))
        p = self.project(pid)
        self._approval(pid, "machine", "cto", f"Prepare this computer for {p['name']}",
                       "Check these tools before building.\n\n" + "\n".join(lines)
                       + ("\n\nOpen Machine, select this project and set up a compatible editor. Recheck to continue."
                          if editors else "\n\nInstall missing tools on Machine, then approve to start building. "
                          "Approving without installing builds anyway. Checks that need these tools will fail."),
                       {"missing": [t["id"] for t in missing], "editor_check_required": editors})
        self._stage(pid, "machine_check")
        return True

    def co_previews(self, pid: int) -> dict | None:
        previews = getattr(self.production, "co", None) and self.production.co.previews if self.production else None
        return previews.current(pid) if previews else None

    def co_keys(self, pid: int) -> list[str]:
        vault = getattr(self.runtime, "vault", None)
        return vault.names(pid) if vault else []

    def _boss(self, role: str) -> str:
        name = self.s.human(role)
        return name if name.upper() == role.upper() else f"{name} ({role.upper()})"

    @staticmethod
    def _verdict(review: dict | None) -> str:
        if not review:
            return "No verdict submitted."
        word = "Approved" if review["verdict"] == "approve" else "Changes requested"
        return f"{word} ({review['score']:.0f}/100). {review['notes']}".strip()

    def _fix_role(self, pid: int) -> str:
        staffed = [r["id"] for r in self._builder_roles()]
        if not staffed:
            raise PipelineError("Nobody on staff can build. Hire a builder.")
        # Fixes go to the role that built most of this product (engineers, not e.g. marketing).
        by_work = self.db.all("SELECT role, COUNT(*) AS n FROM tasks WHERE project_id=? AND key NOT LIKE 'fix-%' "
                              "AND key NOT LIKE 'audit-%' GROUP BY role ORDER BY n DESC, MIN(id)", pid)
        return next((r["role"] for r in by_work if r["role"] in staffed), staffed[0])

    def _fix_task(self, pid: int, title: str, feedback: str, key: str | None = None, reporter: str = "Vittics Builder") -> int:
        role = self._fix_role(pid)
        if not key:
            n = self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND key LIKE 'fix-%'", pid)["n"] + 1
            key = f"fix-{n}"
        ts = now()
        tid = self.db.run("INSERT INTO tasks (project_id, key, title, description, role, status, type, priority, origin, "
                          "reporter, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          pid, key, title, feedback, role, "todo", "bug", "high", "pipeline", reporter, ts, ts)
        note(self.db, tid, reporter, f"Filed for {where(self.db, role)} from a failed check or a sent-back decision.")
        return tid

    # ---- human decisions -------------------------------------------------
    def decide(self, approval_id: int, role: str, decision: str, feedback: str = "", choice: str = "",
               autopilot: bool = False) -> dict:
        """Record a CEO/CTO decision. Returns the approval. Call advance() on its project afterwards."""
        a = self.db.one("SELECT * FROM approvals WHERE id=?", approval_id)
        if not a:
            raise PipelineError(f"No approval {approval_id}.")
        if a["status"] != "pending":
            raise PipelineError(f"Approval {approval_id} was already {a['status']}.")
        if role != a["required_role"]:
            raise PermissionError(f"This decision belongs to the {a['required_role'].upper()}.")
        if decision not in ("approved", "rejected"):
            raise PipelineError("Decision must be 'approved' or 'rejected'.")
        feedback = feedback.strip()
        if a["kind"] == "idea_decision":
            allowed = ("internal", "commercial") if decision == "approved" else ("park", "drop")
            if choice not in allowed:
                raise PipelineError("Decide the idea with one of: build it for internal use (internal), build it to "
                                    "sell (commercial), park it (park), or drop it (drop).")
        if decision == "rejected" and not feedback and a["kind"] not in ("hr", "hire", "idea_decision", "budget", "deploy", "strategy", "machine", "limit", "attention"):
            raise PipelineError("Say what needs to change when you reject, so the team can act on it.")
        who, ok, pid = self.s.human(role), decision == "approved", a["project_id"]
        if autopilot:                       # decided on the CEO's or CTO's behalf, within the level they chose
            who = f"Autopilot for {who}"
        payload = json.loads(a["payload"])
        if a["kind"] == "machine" and self.machine:
            pending_editors = self.machine.missing(pid, editors_only=True)
            if pending_editors:
                raise PipelineError("Check Machine before continuing. " + " ".join(
                    f"{t['name']} is {t['state']}. {t['detail']}" for t in pending_editors))
        if a['kind']=='board':
            assessment=self.db.one('SELECT * FROM company_assessments WHERE id=?',payload.get('assessment_id'))
            board_ws=self.workspace(self.project(pid))
            if not assessment or board_ws.changed_files()!='(no uncommitted changes)' or board_ws.git('rev-parse','HEAD')!=assessment['revision']:
                raise PipelineError('Board assessment is stale; rerun it on the current product revision.')
        blocked = a["kind"] == "release_blocked"
        if blocked and choice not in ("", "wait", "retry", "repair", "accept", "verified"):
            raise PipelineError("Choose wait, confirm passing checks, retry verification, accept without checks, or request repair.")
        if blocked and choice in ("accept", "verified"):
            if not json.loads(a["payload"]).get("verification_only"):
                raise PipelineError("Only checks that need a person can be accepted. Failed checks need a repair.")
            if choice == "verified":
                if autopilot or not payload.get("source") or payload["source"] != self._source(self.project(pid)):
                    raise PipelineError("Manual results require the CTO and the same candidate shown in the hold.")
                if not feedback:
                    raise PipelineError("Record the checks you performed and their results.")
            if not feedback.strip():
                raise PipelineError("Say why you accept it without the human checks. The reason goes on the release record.")
            ok, decision = True, "approved"
        elif ok and blocked:
            raise PipelineError("Failed release checks cannot be approved. Reject with repair guidance to retry.")
        if blocked and choice == "retry" and json.loads(a["payload"]).get("verification_only"):
            old_source = json.loads(a["payload"]).get("source")
            if old_source and old_source == self._source(self.project(a["project_id"])):
                raise PipelineError("Nothing in the product has changed since this check, so QA would stop for the same reason. "
                                    "If the missing checks pass, record their results using Confirm missing checks passed.")
        if ok and a["kind"] in ("release", "signoff", "task_review"):
            ws = self.workspace(self.project(pid))
            if ws.changed_files() != "(no uncommitted changes)" or ws.git("rev-parse", "HEAD") != payload.get("verified_head"):
                raise PipelineError("Product changed after verification. Reject with guidance to rebuild and recheck.")
            if a['kind'] in ('release', 'signoff'):
                entry = self.db.one('SELECT * FROM verification_runs WHERE id=? AND project_id=?', payload.get('ledger_id'), pid)
                proof = json.loads(entry['report']) if entry else {}
                if (not proof.get('release_eligible') or proof.get('source_sha256') != source_fingerprint(ws)
                        or proof.get('verifier') != verifier_identity()):
                    raise PipelineError('Release evidence is missing, failed or stale; rerun acceptance.')
        self.db.run("UPDATE approvals SET status=?, feedback=?, decided_by=?, decided_at=? WHERE id=?",
                    decision, feedback, who, now(), approval_id)
        self.db.log("decision", f"{a['title']}: {decision}" + (f" — {feedback}" if feedback else ""), pid, actor=who)

        kind = a["kind"]
        if kind == "feasibility":
            if ok:
                p = self.project(pid)
                self._stage_status(pid, "stage-assessment", "in_review", who,
                                   f"Technical sign-off by {who}." + (f" {feedback}" if feedback else ""), kind="comment")
                self._approval(pid, "idea_decision", "ceo", f"Decide: {p['name']}",
                               f"{who} (CTO) signed off the technical assessment."
                               + (f"\nTheir note: {feedback}" if feedback else "") + "\n\n"
                               + self._assessment_summary(self.workspace(p), payload["assessment"])
                               + "\n\nChoose: build it for internal use, build it to sell, park it, or drop it.",
                               payload)
                self._stage(pid, "idea_decision")
            else:
                self._stage_status(pid, "stage-assessment", "todo", who, f"Sent back by {who}: {feedback}", kind="comment")
                self._stage(pid, "idea", feedback)
        elif kind == "idea_decision":
            label = {"internal": "build it for internal use", "commercial": "build it to sell", "park": "park it",
                     "drop": "drop it"}[choice]
            body = f"{who} decided to {label}." + (f" {feedback}" if feedback else "")
            if choice in PURPOSES:
                self.db.run("UPDATE projects SET purpose=? WHERE id=?", choice, pid)
                self._stage_status(pid, "stage-assessment", "done", who, body)
                self._stage(pid, "plan", "")
            else:
                self._stage_status(pid, "stage-assessment", "done" if choice == "park" else "cancelled", who, body)
                self._stage(pid, "parked" if choice == "park" else "dropped")
            self.db.log("project", body, pid, actor=who)
        elif kind == "plan":
            if not ok:
                self.db.run("UPDATE approvals SET status='withdrawn', decided_at=? WHERE project_id=? AND kind='plan' "
                            "AND status='pending'", now(), pid)
                self._stage_status(pid, "stage-plan", "todo", who, f"Sent back by {who}: {feedback}", kind="comment")
                self._stage(pid, "plan", feedback)
            elif not self.db.one("SELECT 1 FROM approvals WHERE project_id=? AND kind='plan' AND status='pending'", pid):
                created = []
                for t in payload["tickets"]:
                    ts = now()
                    tid = self.db.run(
                        "INSERT INTO tasks (project_id, key, title, description, role, depends_on, status, type, "
                        "priority, origin, reporter, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        pid, "pending", t["title"], t["description"], t["role"],
                        json.dumps(["@build"] if t["after_build"] else []), "todo", "task", "medium", "dept",
                        payload.get("planner", "Vittics Builder"), ts, ts)
                    self.db.run("UPDATE tasks SET key=? WHERE id=?", f"dept-{tid}", tid)
                    note(self.db, tid, payload.get("planner", "Vittics Builder"), f"From the plan of action, for "
                         f"{where(self.db, t['role'])}." + (" Starts once the build is finished." if t["after_build"] else ""))
                    created.append(ticket_key(tid))
                self._stage_status(pid, "stage-plan", "done", who,
                                   f"Plan approved by {self._boss('ceo')} and {self._boss('cto')}. Department tickets: "
                                   + (", ".join(created) or "none") + ".", kind="handoff")
                self._stage(pid, "prd", "")
            else:
                self.db.log("decision", f"Plan approved by {who}; waiting for the other sign-off.", pid, actor=who)
        elif kind in ("prd", "architecture"):
            for author in payload.get("agent_ids") or [payload.get("agent_id")]:
                if author and not autopilot and self.org.agent(author)["status"] != "fired":   # only people score
                    self.perf.record(author, HUMAN_APPROVED if ok else HUMAN_REJECTED, source="human", reviewer=who,
                                     notes=feedback or f"{a['title']} approved.", project_id=pid)
                    self.perf.evaluate(author)
            keys = ("stage-requirements", "stage-design-%") if kind == "prd" else ("stage-architecture",)
            for key in keys:
                self._stage_status(pid, key, "done" if ok else "todo", who,
                                   f"Approved by {who}." if ok else f"Sent back by {who}: {feedback}",
                                   kind="change" if ok else "comment", only=("in_review",))
            if kind == "prd":
                self._stage(pid, "architecture" if ok else "prd", "" if ok else feedback)
            else:
                self._stage(pid, "build" if ok else "architecture", "" if ok else feedback)
                if ok:
                    self._machine_gate(pid)
        elif kind == "escalation":
            task = self.db.one("SELECT * FROM tasks WHERE id=?", payload["task_id"])
            if self.runtime.learning:
                self.runtime.learning.settle_task(task["id"], ok, who)
            if ok:
                self.workspace(self.project(pid)).commit(f"[{task['key']}] accepted by the CTO")
                self.db.run("UPDATE tasks SET status='done', updated_at=? WHERE id=?", now(), task["id"])
                note(self.db, task["id"], who, "Accepted as it stands." + (f" {feedback}" if feedback else ""))
            else:
                note(self.db, task["id"], who, f"Sent back to the team with guidance: {feedback}")
                self.db.run("UPDATE tasks SET status='todo', attempts=0, feedback=?, updated_at=? WHERE id=?",
                            f"Guidance from the CTO: {feedback}\n{task['feedback']}", now(), task["id"])
            self._stage(pid, "build")
        elif kind == "contract":
            if not ok:
                ws = self.workspace(self.project(pid))
                if payload.get("approved") is None:
                    ws.resolve(CONTRACT).unlink(missing_ok=True)
                else:
                    ws.write_file(CONTRACT, payload["approved"])
                ws.commit(f"Restore the CTO-approved {CONTRACT}")
                self._fix_task(pid, "Address the CTO's feedback on the acceptance checks",
                               f"The CTO rejected your changes to {CONTRACT}, which has been restored to the approved "
                               f"version. Do not edit {CONTRACT} again unless the CTO asks.\n{feedback}", reporter=who)
            self._stage(pid, "build")
        elif kind == "release_blocked" and choice in ("accept", "verified"):
            p = self.project(pid)
            waiver = {"by": who, "reason": feedback.strip(), "source": payload.get("source") or self._source(p), "at": now(),
                      "verified": choice == "verified", "ledger_id": payload.get("ledger_id")}
            self.db.run("UPDATE projects SET waiver=? WHERE id=?", json.dumps(waiver), pid)
            if choice == "verified":
                self.db.log("project", f"{who} recorded passing manual checks: {feedback}", pid, actor=who)
            else:
                self.db.log("project", f"{who} accepted the checks only a person can do, without doing them: {feedback}", pid, actor=who)
            self._stage(pid, "build")          # goes on to the release review; QA is not repeated for this exact version
        elif kind == "release_blocked":
            action = choice or ("wait" if payload.get("verification_only") else "repair")
            if action == "wait":
                self._release_failure(self.project(pid), [a["summary"], feedback], verification_only=True,
                                      ledger_id=payload.get("ledger_id"), candidate_source=payload.get("source") or "")
            elif action == "retry":
                self._stage(pid, "build")  # rerun verification; do not create another implementation ticket
            else:
                self.db.run("UPDATE tasks SET key='retried-' || key || '-' || id WHERE project_id=? AND key LIKE 'verify-%'", pid)
                self._fix_task(pid, "Repair blocked release", feedback, reporter=who)
                self._stage(pid, "build")
        elif kind == "task_review":
            if self.runtime.learning:
                self.runtime.learning.settle_project(pid, ok, who, f"{who} {'accepted' if ok else 'sent back'} the changes")
            if ok:
                self._stage(pid, "done")
                p = self.project(pid)
                self.db.log("project", f"Task accepted by {who}. The changes are on {p['branch']} in {p['workspace']}.",
                            pid, actor=who)
            else:
                self._fix_task(pid, "Address the CTO's review of the changes", feedback, reporter=who)
                self._stage(pid, "build")
        elif kind == "release":
            if not ok and self.runtime.learning:
                self.runtime.learning.settle_project(pid, False, who, f"{who} sent the release back")
            if ok:
                name = self.project(pid)["name"]
                self._approval(pid, "signoff", "ceo", f"Sign off {name}",
                               f"{who} approved the release. Review the product in its workspace and sign off."
                               + self._autopilot_summary(pid), payload)
                self._stage(pid, "signoff")
            else:
                self._fix_task(pid, "Address the CTO's release feedback", feedback, reporter=who)
                self._stage(pid, "build")
        elif kind == "signoff":
            if ok and self.runtime.learning:
                self.runtime.learning.settle_project(pid, True, who, "the release was accepted")
            if ok:
                ws = self.workspace(self.project(pid))
                ws.commit("Release signed off by the CEO")
                self.db.run("UPDATE projects SET version=version+1 WHERE id=?", pid)
                version = self.project(pid)["version"]
                ws.git("tag", "-f", "release")
                ws.git("tag", "-f", f"v{version}")
                deploys = bool(self.production and self.production.configured(self.project(pid)))
                self._stage(pid, "deploying" if deploys else "done")
                self.db.log("project", f"Version {version} verified and " + ("is being deployed." if deploys else
                            "ready for deployment."), pid, actor=who)
            else:
                self._fix_task(pid, "Address the CEO's sign-off feedback", feedback, reporter=who)
                self._stage(pid, "build")
        elif kind == "machine":
            still = [t["name"] for t in self.machine.missing(pid)] if self.machine else []
            self.db.log("machine", "Building on this computer" + (f", still without {', '.join(still)}." if still
                        else ": everything the project needs is installed."), pid, actor=who)
            self._stage(pid, "build")
        elif kind == "strategy":
            if self.runtime.learning:
                self.runtime.learning.decide(payload, ok, who)
        elif kind == "deploy":
            if ok:
                self._stage(pid, "deploying")
            else:
                self._stage(pid, "done")
                self.db.log("deploy", f"{who} held v{payload['version']} back from {payload['environment']}"
                            + (f": {feedback}" if feedback else "."), pid, actor=who)
        elif kind == "deploy_failed":
            if ok:
                self._stage(pid, "deploying")
            else:
                self._fix_task(pid, "Fix the failed deployment", feedback, reporter=who)
                self._stage(pid, "build")
        elif kind == "budget":
            if ok:
                amount = payload["suggested"]
                if m := re.search(r"\d+(?:\.\d+)?", feedback or ""):
                    amount = float(m.group(0))
                self.set_budget(pid, amount, who)
            else:
                self.db.run("UPDATE projects SET paused_stage=? WHERE id=?", payload["stage"], pid)
                self._stage(pid, "paused")
                self.db.log("budget", f"{who} stopped work when the budget ran out. Set a new budget to resume.",
                            pid, actor=who)
        elif kind in ("limit", "attention"):
            if ok and kind == "limit":
                new = raise_limit(self.db, pid, payload["which"], payload["used"])
                self.db.log("limit", f"{who} allowed more {NAMES[payload['which']]}: the limit is now {new}.", pid, actor=who)
            elif ok:
                self.db.log("project", f"{who} dealt with the stop; trying again.", pid, actor=who)
            else:
                self._pause_now(pid)
                self.db.log("project", f"{who} paused the project. Resume it from its page when ready.", pid, actor=who)
        elif kind == "hire":
            if ok:
                hired = self.org.hire(payload["role"], by=who)
                self.db.log("hire", f"{who} approved hiring {hired['name']} as {payload['role']} for the workload.",
                            pid, actor=who)
        elif kind == 'board':
            assessment = self.db.one('SELECT * FROM company_assessments WHERE id=?',payload['assessment_id'])
            self.db.run('UPDATE company_assessments SET status=? WHERE id=?','accepted' if ok else 'changes_requested',assessment['id'])
            if not ok:
                from .tickets import Tickets
                Tickets(self.db,self).create(pid,'Address board feedback',feedback,who,status='backlog',origin='board')
        elif kind == "hr":
            if ok:
                self.perf.execute(payload["action"], payload["agent_id"], payload.get("reason", ""), by=who)
            else:
                self.perf.keep(payload["agent_id"])
        return self.db.one("SELECT * FROM approvals WHERE id=?", approval_id)

    # ---- views -----------------------------------------------------------
    def inbox(self, role: str | None = None) -> list[dict]:
        sql = "SELECT * FROM approvals WHERE status='pending'" + (" AND required_role=?" if role else "") + " ORDER BY id"
        return self.db.all(sql, *([role] if role else []))

    def overview(self) -> list[dict]:
        out = []
        for p in self.db.all("SELECT * FROM projects ORDER BY id DESC"):
            tasks = self.db.all(
                "SELECT t.*, a.name AS assignee FROM tasks t LEFT JOIN agents a ON a.id=t.assignee_id "
                "WHERE t.project_id=? ORDER BY t.id", p["id"])
            label = "Changes with CTO" if p["kind"] == "task" and p["stage"] == "release_approval" else \
                STAGE_LABELS.get(p["stage"], p["stage"])
            out.append({**p, "stage_label": label, "tasks": tasks,
                        "micro": p['size']=='small' and self._micro(p['id']),
                        "workspace": str(Path(p["workspace"])),
                        "production": bool(self.production and self.production.configured(p)),
                        "autopilot": p.get("autopilot") or "off",
                        "preview": self.co_previews(p["id"]),
                        "keys": self.co_keys(p["id"]),
                        "deployments": self.production.list(p["id"], 10) if self.production else []})
        return out
