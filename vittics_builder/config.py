"""Settings loaded from org.yaml."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_ORG = Path(__file__).with_name("default_org.yaml")


@dataclass
class HRPolicy:
    auto_fire: bool = False
    min_tasks: int = 3
    probation_below: float = 60
    fire_below: float = 40
    probation_tasks: int = 2
    recovery_margin: float = 5
    rehire_margin: float = 5
    escalate_model: bool = True
    alpha: float = 0.4


@dataclass
class Settings:
    root: Path
    raw: dict = field(default_factory=dict)
    company: str = "Your Software Company"
    ceo_name: str = "CEO"
    cto_name: str = "CTO"
    provider: str = "anthropic"
    default_model: str = "claude-sonnet-5-5"
    model_ladder: list[str] = field(default_factory=list)
    max_turns: int = 40
    max_tokens: int = 8000
    sandbox_mode: str = "local"
    docker_image: str = "python:3.12-slim"
    docker_network: bool = False
    command_timeout: int = 300
    check_timeout: int = 1800
    review_checks: bool = True
    max_rework: int = 2
    max_delegation_depth: int = 2
    max_parallel: int = 3
    review_mode: str = "standard"
    engines: dict = field(default_factory=dict)
    endpoints: dict = field(default_factory=dict)
    skills: list = field(default_factory=lambda: ["karpathy-guidelines"])
    cli_timeout: int = 1800
    cli_max_turns: int = 80        # tool turns one builder run through a coding CLI may take (0: no cap)
    screenshots: bool = True       # release QA looks at screenshots of the page, taken with a browser on this computer
    cli_resume: bool = True        # a builder sent back on the same ticket continues its own conversation
    cli_review_turns: int = 30     # the same for reviewers, QA and auditors, who should only read and check
    hire_when_waiting: int = 3
    max_per_role: int = 4
    prices: dict = field(default_factory=dict)
    default_budget: float = 25.0
    budget_warn_at: float = 0.8
    auto_reports: bool = True
    hr: HRPolicy = field(default_factory=HRPolicy)

    @property
    def db_path(self) -> Path:
        return self.root / ".vittics" / "company.db"

    @property
    def workspaces(self) -> Path:
        return self.root / "workspaces"

    def human(self, role: str) -> str:
        return self.ceo_name if role == "ceo" else self.cto_name


def resolve_root(root: str | os.PathLike | None = None) -> Path:
    return Path(root or os.environ.get("VITTICS_HOME") or Path.cwd()).resolve()


def ensure_org_file(root: Path) -> Path:
    """Copy the default org.yaml into the company folder if it has none."""
    target = root / "org.yaml"
    if not target.exists():
        root.mkdir(parents=True, exist_ok=True)
        shutil.copy(DEFAULT_ORG, target)
    return target


def load_settings(root: str | os.PathLike | None = None) -> Settings:
    from .legacy import migrate_company
    root = resolve_root(root)
    migrate_company(root)
    org_file = root / "org.yaml"
    raw = yaml.safe_load((org_file if org_file.exists() else DEFAULT_ORG).read_text(encoding="utf-8")) or {}
    # Token caps are opt-in: usage counts input plus output tokens, and a small web app already uses
    # several hundred thousand. Zero means unlimited. Explicit limits in org.yaml are kept as written.
    budgets = raw.setdefault("token_budgets", {"project": 0, "task": 0, "agent": 0})
    if not isinstance(budgets, dict) or any(
        key not in ("project", "task", "agent") or type(cap) is not int or cap < 0
        for key, cap in budgets.items()
    ):
        raise ValueError("token_budgets expects nonnegative integer project, task and agent limits.")
    if type(raw.get("micro_apps", True)) is not bool:
        raise ValueError("micro_apps must be true or false.")
    llm, sandbox = raw.get("llm", {}), raw.get("sandbox", {})
    pipeline, humans = raw.get("pipeline", {}), raw.get("humans", {})
    hr_known = {k: v for k, v in raw.get("hr", {}).items() if k in HRPolicy.__dataclass_fields__}
    s = Settings(root=root, raw=raw, hr=HRPolicy(**hr_known))
    s.company = raw.get("company", s.company)
    s.ceo_name = (humans.get("ceo") or {}).get("name", s.ceo_name)
    s.cto_name = (humans.get("cto") or {}).get("name", s.cto_name)
    s.provider = os.environ.get("VITTICS_PROVIDER") or llm.get("provider", s.provider)
    s.default_model = llm.get("default_model", s.default_model)
    s.model_ladder = list(llm.get("model_ladder") or [s.default_model])
    s.max_turns = int(llm.get("max_turns", s.max_turns))
    s.max_tokens = int(llm.get("max_tokens", s.max_tokens))
    s.sandbox_mode = sandbox.get("mode", s.sandbox_mode)
    s.docker_image = sandbox.get("docker_image", s.docker_image)
    s.docker_network = bool(sandbox.get("docker_network", s.docker_network))
    s.command_timeout = int(sandbox.get("command_timeout", s.command_timeout))
    s.max_rework = int(pipeline.get("max_rework", s.max_rework))
    s.check_timeout = int(pipeline.get("check_timeout", s.check_timeout))
    s.review_checks = bool(pipeline.get("review_checks", s.review_checks))
    s.max_delegation_depth = int(pipeline.get("max_delegation_depth", s.max_delegation_depth))
    s.max_parallel = max(1, int(pipeline.get("max_parallel", s.max_parallel)))
    s.review_mode = str(pipeline.get("review_mode", s.review_mode))
    if s.review_mode not in ("thorough", "standard", "light", "adaptive"):
        raise ValueError("pipeline.review_mode must be thorough, standard, light or adaptive.")
    staffing = raw.get("staffing", {})
    s.hire_when_waiting = max(1, int(staffing.get("hire_when_waiting", s.hire_when_waiting)))
    s.max_per_role = max(1, int(staffing.get("max_per_role", s.max_per_role)))
    s.prices = dict(llm.get("prices") or {})
    from .engines import BUILTIN_ENGINES
    s.engines = {**BUILTIN_ENGINES, **(raw.get("engines") or {})}
    s.cli_timeout = int(llm.get("cli_timeout", s.cli_timeout))
    s.cli_max_turns = int(llm.get("cli_max_turns", s.cli_max_turns))
    s.cli_review_turns = int(llm.get("cli_review_turns", s.cli_review_turns))
    s.cli_resume = bool(llm.get("cli_resume", s.cli_resume))
    s.screenshots = bool(llm.get("screenshots", s.screenshots))
    from .llm import ENDPOINTS
    s.endpoints = {**ENDPOINTS, **(raw.get("endpoints") or {})}
    if "skills" in raw:
        s.skills = [str(x) for x in (raw.get("skills") or [])]
    budgets = raw.get("budgets", {})
    s.default_budget = max(0.0, float(budgets.get("default_project_usd", s.default_budget)))
    s.budget_warn_at = min(1.0, max(0.1, float(budgets.get("warn_at", s.budget_warn_at))))
    s.auto_reports = bool((raw.get("reports") or {}).get("automatic", s.auto_reports))
    return s
