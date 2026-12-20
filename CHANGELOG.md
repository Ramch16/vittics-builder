# Changelog

## 0.29.2 — 2026-12-19
- A direct build brief that says commercial, for sale, sellable, monetize or subscription now marks the project commercial from
  the start, so the commercial release checks apply from the first cycle.
- Token budgets are applied to existing companies. They stay **off by default** (zero means unlimited): a small web app uses
  several hundred thousand tokens, so low caps would stop ordinary projects. Set `token_budgets` in org.yaml to opt in.
- The Python package version now matches the app (it said 0.29.0).

Known: a brief that only mentions "subscription" or "commercial" in passing is treated as commercial.

## 0.29.1 — 2026-12-19
Commercial releases get stricter checks, so a sellable product cannot ship as a leftover scaffold.
- A commercial release must declare a preview command (`product.json` `serve`), and the product name in `product.json`
  must match the project.
- Requirements must trace back to the approved brief, and scaffold leftovers (a demo README, placeholder code) block release.
- Older contracts without a requirements registry are left alone.
- Small projects no longer get speculative marketing, legal, help and operations tickets.
- Preview setup text such as "None" is no longer run as a shell command.
- A release review with no structured verdict now stops the run instead of passing.

## 0.29.0 — 2026-12-19
Project Desk (a Standard project) spent 19.7M input tokens and three repair allowances, and then stopped because review
needed a QA Engineer who had not built the work. This release goes after those costs and rebuilds the workspace.
- **Evidence is reused.** Release checks reuse earlier evidence when the missing checks are confirmed, completed
  reviews are not run again, and gaps in the evidence go to release instead of back to the builder.
- **Agents get less to read.** Assigned context is trimmed, and skills are scoped to the role that needs them.
- **Small offline apps have a bounded workflow**, with token limits and independent browser QA (`micro.py`,
  `limits.py`, `browser.py`; see docs/MICRO_APPS.md).
- **A rebuilt workspace**: responsive navigation, project search and token comparisons between projects.
- **Light and dark themes match the Vittics website palette**, and the app icons are refreshed.
- **Native game projects are detected** (engine and editor readiness) and the app says what is missing.

Not measured yet: the token cost of a Standard project on this release, and whether Project Desk's QA stop is gone
(a person still has to deal with its pending decision 69).

## 0.28.2 — 2026-11-15
Rebuilding the notes app on 0.28.1 cost 15.74M input tokens (9.47M on 0.28.0). Three tickets cost more than one: each
builder re-reads the PRD, design and the earlier code, and each ticket is reviewed. About 5.7M of the total came from a
restart in the middle of release QA, which left the project idle until it was run again by hand.
- **A small project builds one ticket again.** The ticket-sizing rule now applies to Standard projects only.
- **Work a restart cut off goes on by itself.** When the app starts, a project that was working (and is not paused,
  parked, dropped or finished) carries on. Anything waiting for a decision still waits.
- **The phone screenshot is a real phone width.** Chrome will not open a window narrower than about 500px, so the
  page was cropped and looked clipped. It is now shown in a 390px frame, so its phone layout applies.
- The visual direction stays for every size.

Not measured yet: the token cost of the notes app on 0.28.2 (expect about the 0.28.0 figure plus the design), and what
caused the app to restart at 22:50 during the 0.28.1 run (the screenshot step ran just before; nothing shows it was the cause).

## 0.28.1 — 2026-11-15
A notes app (eight features) on 0.28.0 cost 9.47M input tokens, because the planner put the whole app in one ticket
and one builder session re-read its growing conversation on every step. Its design was also generic: the one-page
design for small projects said "system sans, 14px, a solid accent button" and nothing else.
- **Tickets are sized for one short session, for every project size.** About two or three features each, with their own
  tests. A product of up to four features can still be one ticket; a bigger one is split. (Small projects were told to
  plan one ticket; that line is gone.)
- **The design starts with a visual direction.** A palette with dark-mode versions, type, corner radius, spacing and one
  distinctive trait. Builders apply it in the stylesheet instead of leaving default styling.
- **Release QA looks at the page.** Chrome or Edge on this computer takes a desktop and a phone-width screenshot (kept in
  `.shots/`, which git ignores, so they never change what was verified); QA reports clear visual problems as defects.
  Skipped when there is no browser, no `index.html` at the top of the project, or `llm.screenshots: false`. Pages that
  need a server may show blank; QA is told not to count that as a defect.
- **A small project's release QA does one pass.** Capped at 20 turns, with a short report.

Not measured yet: the token saving from smaller tickets, and whether the visual direction changes how the result looks.

## 0.28.0 — 2026-11-15
On 0.27.5 the one-page checklist cost 4.07M input tokens (9.33M on 0.27.4, 14.82M before that). Most of what is left is
agents re-reading and re-discovering what they already knew, because every run started from nothing.
- **A builder sent back on the same ticket continues its own conversation.** It already read the files and wrote the
  code, so it fixes the findings instead of starting over. Reviewers, QA and auditors still start fresh every time, so a
  check stays independent. If the saved conversation is gone, the builder starts a new one. Turn it off with
  `llm.cli_resume: false`. Claude Code only; other engines are unchanged.
- The conversation is kept by Claude Code on this computer (its normal session files) only for builders on a ticket.

Not measured yet: how many tokens this saves. A project that is never sent back for rework saves nothing, so a
clean one-page build looks the same as on 0.27.5.

## 0.27.5 — 2026-11-15
The one-page checklist on 0.27.4 finished at 9.33M input tokens (down from 14.82M), but release QA still stopped for
checks only a person can do, and a strategy proposal and three status reports each cost an agent call.
- **A small project's release goes on when nothing failed.** If the only open items are checks a person must do
  (browser clicks, zoom, contrast), release QA no longer stops the project for a decision. The release summary lists
  them under "Not checked by a person". A failed check still blocks, and Standard projects are unchanged.
- **No strategy proposals for a small project.** Failed reviews no longer start an agent that proposes a house strategy.
- **Status reports on a small project are written from the facts.** No agent call.

Not done: agents still start from scratch on every run (no session resume); this is the largest remaining cost.

## 0.27.4 — 2026-11-15
Rebuilding the one-page checklist on 0.27.3 cut the planning and build cost (3.2M tokens at the point where the
previous run had used over 5M) but stopped at review: the code reviewer filed a ticket, "Manually verify browser flow",
the only QA agent did it, and no independent QA existed to review that.
- **A small project builds only its plan.** Tickets agents file on their own wait in the backlog for triage (an urgent
  or high bug is still built), instead of becoming extra work nobody asked for.
- **A small project is not stopped by a missing second QA.** When the only QA seat wrote the ticket, the code reviewer's
  check stands. It still stops if nobody at all could review.

Not done: agents still start from scratch on every run (no session resume).

## 0.27.3 — 2026-11-15
A one-page checklist rebuilt on 0.27.2 still used 14.8M input tokens. The architecture said "plain HTML, no framework"
and then added Vitest, Playwright and a Node server (a 2,297-line lockfile); the e2e ticket alone took about 3.4M, and a
ticket was sent back twice only because nobody had clicked through the app in a browser.
- **Small projects get a minimal stack:** no packages to install, no test framework, no browser automation, no build
  step; the built-in test runner (for example `node --test`), one build ticket, and no separate end-to-end ticket.
- **Small projects skip the design prototype** and keep the design to about one page.
- **A ticket blocked only by checks a person has to do now passes** with a note carried to the release check, instead of
  being sent back for rework that cannot help. Real defects are still sent back.

Not done: agents still start from scratch on every run (no session resume), and the saving is not yet measured.

## 0.27.2 — 2026-11-14
From the checklist pilot finished on 0.27.1 (18.8M input tokens: builders 60%, QA and reviews 25%; two reviewers put on
probation for blocking on checks only a person could do):
- **Reviewers are not marked wrong for what only a person could check.** A review that blocked only for evidence a
  person has to give (`blocker_type: verification`) is not judged against the CTO's decision to accept anyway, so it no
  longer drags the reviewer toward probation.
- **Quitting the app stops its agents.** Agents started by the app are stopped when it exits, and a backend left with no
  parent exits by itself. Before, an agent could keep working (and spending) after its window closed.
- **Work starts again by itself after a usage limit.** When an engine says when it is back (or after 30 minutes),
  Vittics resumes the project while it is open, up to four times in a row. An expired login is not retried; it needs you.
- **Small projects: builders are told to work economically** (whole files in one step, run checks once, short check
  scripts), because every extra step re-reads the whole conversation.
- One shared "is this process alive" check instead of two.

Not done: agents still start from scratch on every run (no session resume), there are no desktop notifications, and
failover between engines is still off by default.

## 0.27.1 — 2026-11-14
From the first pilot rebuilt on 0.27.0 (a personal checklist): its release QA looped, blocked each time for checks only
a person can do (real keys, 200% zoom, screen reader), and the project used 17.4M input tokens, more than before.
- **Accept without human checks.** When the only thing blocking a release is a check a person has to do, the CTO
  can accept it with a reason. The reason goes on the release record, QA is not repeated for that exact version, and
  the acceptance lapses if the product changes. Failed checks can never be accepted.
- **Retry no longer loops.** Retry verification on a product that has not changed since the last check now says so
  instead of running QA again for the same result.
- **Small projects skip the market and legal opinions** (a feasibility check remains).
- **Turn caps for Claude Code runs:** builders 80 turns, reviewers, QA and auditors 30 (`llm.cli_max_turns`,
  `llm.cli_review_turns`; 0 turns the cap off).
- **The release summary flags a project that wrote far more than it built** (documents against lines of code).
- **Costs shows each project's input tokens by kind of work** (build, review, QA and so on), so the cost of a
  project can be measured rather than estimated.

Not done yet: agents still start from scratch on every run (no session resume), and the 0.27.0 token saving
is still unmeasured on a clean run.

## 0.27.0 — 2026-11-12
From two pilots of tiny tools (a personal checklist used 12.7M tokens; 86% of them went on legal, support and
documentation tickets, and the project then sat idle for two hours without saying why):
- **A project that stops says so.** When a project reaches its repair or agent-run allowance, or stops for any
  other reason (nobody can take a ticket, a reviewer gave no verdict), the CTO now gets a decision with the reason
  and the open tickets: **Allow more and continue** (the limit is raised for that project only, with no org.yaml
  edit or restart), **Try again**, or **Pause project**. Nothing is retried or logged again while one waits.
  Tickets that failed without ever reaching the CTO are now escalated instead of ending in "tasks cannot start".
- **Saner default limits**: 6 repairs and 150 agent runs for a Standard project (2 and 60 for Small), sized from
  real pilots (a one-page tool used about 110 runs). `pipeline.max_project_repairs` and `max_project_runs` still
  override them; `null` turns a limit off.
- **Ghost runs are cleared.** Runs left marked "running" by a closed or crashed app are marked stopped at start-up
  (each run now records the process that started it), so they no longer count toward limits or look busy.
- **Fewer tokens.** Reviewers get the ticket's diff and the check results in their prompt, a budget of about a
  dozen tool calls and a rule not to re-run checks Vittics already ran. Builders read only what their ticket needs
  (document tickets no longer start by reading the whole design), every agent gets a document rule (create a new
  document only when asked, keep it short, link instead of restating) and must quote numbers only from real
  output, never invent them. An internal tool is no longer given legal, support or documentation tickets unless
  the assessment found a need.
- **Size: Auto.** New projects default to Auto: Small when the brief says it is a small local tool (single page,
  personal, localStorage, calculator...) and asks for nothing heavy (accounts, database, payments, a backend,
  teams, customers...); otherwise Standard. "No backend, login or deployment" is understood as not wanting them.
  The choice and its reason are logged; pick Small or Standard yourself at any time.
- **Costs shows cached versus fresh input.** Claude Code re-reads the conversation on every turn and Vittics counts
  those cached tokens as input; the Costs page now shows how much of the input was re-read from cache, and each
  project's calls and tokens.
- **An expired login is not an agent's failure.** "OAuth session expired" and similar now pause the work with the
  exact command to sign in again (`claude auth login`, `codex login`), instead of failing tickets and sending
  them back. New hires on a subscription are named from the name pool without an "ANTHROPIC_API_KEY is not set"
  warning.
- **Remove project** (project page, CEO only; `vittics-builder delete-project ID --yes "Exact name"`): permanently
  removes a project's tickets, history, costs, memories, keys, previews and folders in one all-or-nothing step,
  after you type its name. Agents and settings stay.
- **The app says which build it is**: the sidebar shows the version and the commit it was built from
  (`0.26.0+7784264`), so a release and a later build no longer look the same.
- Hold verification-only release blockers for human evidence instead of opening implementation repairs.
  Add CTO-owned verification holds and separate wait, retry-verification and explicit code-repair actions;
  failed checks and unexecuted requirements still prevent release approval.
- Retry a rejected or missing CLI review action once with its validation error and explicit scope, using
  read-only permissions and no repeated ticket actions. Preserve acceptance gates and expose the
  actual error when review remains incomplete.
- Default new companies to conservative adaptive review; existing org.yaml settings remain unchanged.
- Pause dashboard polling in hidden tabs and coalesce slow requests, while refreshing after actions.
- Batch agent presence lookups into four queries regardless of team size.
- Add bounded wall-clock stage timings to Operations and authenticated /api/performance. Timings include
  failed attempts and do not replace acceptance evidence or imply measured end-to-end speed gains.
- Add role-scoped remote Streamable HTTP MCP connections, environment-bound authentication headers,
  disabled-server enforcement and a redacted connection inventory; existing stdio servers still work.
- Add dashboard/API/CLI department and role editing and agent reassignment, with CEO/CTO scope checks
  and guards against restructuring running agents or moving unfinished assignments.
- Add checksum-pinned team package import/export, optional department definitions, two example teams
  and an MCP server starter. See `docs/EXTENDING.md`; no public marketplace or community size is implied.
- Add independent, persistent CEO/CTO manual approval switches per project. OFF delegates routine
  decisions and verified final sign-off; ON overrides Autopilot and requires manual approval.
  Existing role permissions, exception handling and release verification remain enforced.
- Fix five documented command-boundary regressions: refuse literal parent traversal and quoted
  absolute host operands, scrub inherited credential-bearing URLs, and disable hooks/fsmonitor and
  inherited Git configuration for company Git operations. Local command policy remains a guard,
  not OS isolation; use Docker for untrusted shell execution.
- Install the MCP SDK in browser integration CI so its optional test runs alongside Chromium tests.
- Add offline `benchmark-compare` reports for matched independent trials, retaining failed/incomplete
  costs and unknown prices. See `docs/BENCHMARKS.md` for the protocol and observation format.
- Add opt-in adaptive ticket review based on actual changed paths and task risk hints. Plain docs
  receive one reviewer; source/unknown changes receive code review and QA; sensitive work receives
  all staffed reviewers and QA, including on small projects. Preserve path evidence across resumes.
- Route using total recorded cost per reviewed success rather than cost per evaluation, so failed
  attempts count toward cost effectiveness. No measured savings or comparative superiority claimed.
- **CLI engines no longer inherit your secrets.** Claude Code, Codex and the other CLIs used to receive the
  whole server environment except `ANTHROPIC_API_KEY`, including the CEO and CTO dashboard tokens and other
  providers' keys. They now get the same scrubbed environment as agents' commands, plus only the login
  variables each one signs in with (`env_keep`). A custom engine under `engines:` that needs a key must list
  it in `env_keep`.
- **Autopilot decides only for whoever chose it.** Either dashboard token could set any autopilot level, so
  the CTO could have the CEO's requirements, idea and plan approved automatically (and the reverse). A level
  now covers the gates of the people who chose it; the other person opts in by choosing the same level
  (**Add my decisions**). The desktop app and the command line, where one person is both, are unchanged.
  Existing projects keep their current level for both people.

## 0.25.0 — 2026-10-12
- Keep planning proposals in backlog instead of scheduling duplicate implementation work.
- Share recorded approvals with project workers so stale file wording does not override decisions.
- Recognize model capacity errors; checkpoint candidates and resume interrupted reviews without rebuilding unchanged work.
- Preserve interrupted parallel candidates on recovery branches.
- Require structured release acceptance evidence and reject approvals with explicitly unverified or failed items.
- Label running projects accurately without implying every local preview is production.

## 0.24.0 — 2026-10-11
- Give release auditors candidate-checked host evidence and explicit release-scope guidance to avoid unnecessary full-suite reruns.
- Request self-contained graphical prototypes during requirements design and reference them in approval summaries.
- Preserve release preview configuration and local data across restarts and failed setup; repeated Start is idempotent.

## 0.23.0 — 2026-10-11
From a pilot where a one-page tip calculator took 4½ days (3.2 hours of agent work) and 25 tickets:
- **Small projects.** Choose Small on Home, in New idea or with `--size small`: no idea assessment, at most 8
  acceptance criteria, one reviewer per ticket, one repair attempt before the CTO, and no audits. Standard
  (the default) is unchanged.
- **Release checks no longer restart over small tickets.** While they run, agents' new tickets wait in the
  backlog unless they are urgent or high-priority bugs, and the release review lists them.
- **Audits without a verdict** are retried once, then listed at the release review for the CTO instead of
  becoming fix tickets with no findings. Autopilot does not approve a release past them.
- **Agents run commands in the foreground.** Claude Code's background tasks are off for agents
  (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`): an agent that started a long job in the background ended its run
  waiting for a result it could never receive.
- **Description text in product.json** (setup, run, release notes) can change without a new CTO approval;
  only its name, checks and serve command are compared.
- **Pause and Resume** each project from its page or with `vittics-builder pause`. **Resume work** now says
  what happened.
- **The computer stays awake** while Vittics Builder runs (`machine.keep_awake`, on by default): on macOS
  with `caffeinate`, on Windows with SetThreadExecutionState.

## 0.22.0
- Builders and QA can request selected CTO-approved acceptance checks through Vittics while working, then consume the actual output before submission. Coding CLI sandbox permissions stay unchanged.
- Bound check/repair continuations, retain check output in run history, show valid staffed ticket roles, and preserve failure tails in long approval summaries.
- Reject unapproved acceptance-contract changes before ticket-review host execution.

## 0.21.0 — 2026-10-08
- **Checks run on this computer, not in the agents' sandboxes.** Codex's sandbox (and similar ones) cannot
  reach Docker, databases, local ports or browsers, so QA reported "permission denied" instead of results,
  releases were blocked forever and agents were fired for it. Now Vittics Builder runs the `product.json`
  checks itself before release QA: real failures go straight back to Engineering with the real output,
  and QA reviews with the results in hand. Ticket reviewers get the same results and are told not to send
  work back only because their own sandbox could not run something. Only the checks the CTO approved run.
- Each check may run up to `pipeline.check_timeout` seconds (default 1800) instead of the agents' 300.
  `pipeline.review_checks: false` turns off the checks before ticket reviews.
- The desktop app also looks for Docker Desktop's CLI in `~/.docker/bin`.

## 0.20.3 — 2026-10-07
- Fixed desktop buttons for AI provider selection, worker pairing, tool installation, budget changes, agent replacement and key/node removal by using in-app dialogs.
- Empty sign-in, build, message and key submissions now show validation instead of silently doing nothing.
- Retrying an interrupted idea assessment preserves completed consultations; feedback still triggers fresh consultation.

## 0.20.2 — 2026-10-06
- **The macOS app no longer reports itself as "damaged".** The 0.20.1 app's signature did not cover the
  whole bundle, and macOS refuses downloaded apps with a broken signature as "damaged", with no way to
  open them. The app is now sealed with an ad-hoc signature, so macOS shows its usual "cannot verify"
  message and **Privacy & Security → Open Anyway** opens it. The hardened runtime stays off until the
  app is notarised with an Apple Developer ID: with it on, the bundled Python could not load.
- The desktop workflow now checks the macOS app's signature (built and inside the `.dmg`) and starts
  its backend from inside the app before uploading the installers.
- Corrected the first-open instructions: Control-click → Open does not work on current macOS.
- If macOS stops the app's backend before it starts, the loading screen now says so and shows how to
  allow it (Open Anyway, or one Terminal command) instead of an empty "could not start".
- The loading screen and dashboard logo placeholder said "O" (from OrgForge); now "V".

## 0.20.1 — 2026-10-06
- **Choose how your agents think, in the app.** A new install could not be set up without a terminal:
  it defaulted to the Anthropic API with no way to enter a key, and the desktop app could not switch
  agents to a subscription. Now a banner on every page says when agents cannot work and why, and
  **How your agents think** (on Machine) offers Claude Code, Codex, an Anthropic API key or the offline
  demo, with each one's install and sign-in status, a **Test** button, and a private key field.
  Choosing moves every agent and new hires to it; the choice lives in the company's database (org.yaml
  is untouched). An API key is stored in `.vittics/credentials.json` (owner-only), loaded into the
  server only, and never reaches agents' commands or the product's checks.
  New: `vittics-builder ai [use claude-code|codex|api|demo | key | test]`.

## 0.20.0 — 2026-10-06
- **Idea to production.** One sentence starts it: **What do you want to build?** on Home, or
  `vittics-builder build "..."`. The project is named from the brief and runs until a decision is yours.
- **Autopilot** per project: `off` (every stage), `key` (you decide the idea, the plan and the final
  sign-off) or `final` (only the final sign-off). Only the technical sign-off, the idea decision (when
  the assessment recommends building), the plan, requirements, design and the release review can be
  automatic; failures, changed acceptance checks, budgets, hiring, deployments and the final sign-off
  always wait for a person. Decisions are recorded as "Autopilot for <name>" with a reason, listed at
  sign-off, and never score agents.
- **Preparing this computer:** building waits when the machine lacks what the project needs, with
  the install commands.
- **Keys:** per-project API keys and URLs, stored privately (not in the database), given to the
  product's checks, preview and deploy commands, redacted from output (including the committed
  verification report); agents see names only.
- **Preview:** products with `serve` in `product.json` run on this computer after sign-off when no
  `production:` entry exists, from a clean worktree of the release, health-checked, with the old
  version kept running if the new one fails. Previews stop when the server or desktop app stops.

## 0.19.0 — 2026-10-06
- **OrgForge is now Vittics Builder.** The command is `vittics-builder`, the Python package
  `vittics_builder`, settings are `VITTICS_*`, a company's data folder is `.vittics/`, the desktop app
  is *Vittics Builder* (`~/VitticsBuilder`), and the repository is Ramch16/vittics-builder.
- Carried over for one release: `orgforge` still runs (with a note); `ORGFORGE_*` variables still
  work; a company's `.orgforge/` folder is renamed to `.vittics/` when first opened; a paired worker's
  `~/.orgforge/worker.json` moves to `~/.vittics/`; the desktop app keeps an existing `~/OrgForge`;
  CLI agents may still answer with an `orgforge` block. Hosted servers now keep data in
  `/var/lib/vittics-builder` (same `company` volume).
- A company that was moved (or whose hosted data path changed) finds its projects' workspaces in its
  own `workspaces/` folder and updates the saved paths.

## 0.18.0 — 2026-10-06
- **Windows.** The tests now run on Windows (and macOS) in CI, and pass. Commands (product checks,
  deploy and health commands, agents' commands) run in Git Bash from Git for Windows, never WSL's
  bash. CLIs installed by npm as `.cmd` wrappers are started through their Node script so cmd.exe
  never re-reads agents' prompts; other batch wrappers are refused when an argument could inject
  commands. The doctor recognises the Microsoft Store's python shortcut; workspaces enable long
  paths; Windows commands are added to the denied list.
- Fixed on Windows: files and command output used the legacy encoding (the dashboard did not load);
  arena benchmark fixtures were not pinned (paths used backslashes); agents' files had their line
  endings changed; listed paths used backslashes.
- **Desktop installers in CI.** A workflow builds the Windows installer (NSIS `.exe`) and the macOS
  `.dmg`, after smoke-testing the bundled backend on each; both unsigned.

## 0.17.0 — 2026-10-06 (released with 0.18.0)
- **Desktop app (macOS).** A Tauri app (`desktop/`) that starts a bundled OrgForge backend
  (PyInstaller) and shows the dashboard: company in `~/OrgForge` created on first launch, automatic
  sign-in, a CEO/CTO switch, and a first-run welcome (check this computer, then submit an idea).
  The backend listens on 127.0.0.1 only, loads the login shell's PATH so Homebrew tools and AI CLIs
  are found when opened from Finder, and exits when the app quits, even if the app is killed. The
  dashboard gets no Tauri APIs. Builds `OrgForge.app` and a `.dmg`; not signed yet.
  New: `orgforge desktop`, the `desktop` extra.

## 0.16.0 — 2026-10-06 (released with 0.18.0)
- **Worker machines.** Other computers can run agents' coding CLIs for the company: pair with a
  one-time code (`orgforge machines pair`, `orgforge worker join`), assign CLI agents to them, and
  their CLI work runs there on that machine's logins while reviews and checks stay here. Workers
  connect out and need no open port; pairing proves the code both ways without sending it; every
  request and reply is signed with a timestamp and single-use nonce; jobs name an engine, never a
  command; workspaces travel as archives without dependency folders and changes come back as
  patches. An offline worker hands the turn back to this computer when the engine is installed
  here. Machine in the dashboard pairs, assigns and revokes.

## 0.15.0 — 2026-10-06 (released with 0.18.0)
- **Machine readiness.** `orgforge doctor` and a Machine page show what the company and each
  project need (from agents' engines, the sandbox, project files, `product.json` and production
  commands), what is installed and at which version, whether Docker is running, and whether
  Claude Code, Codex and the GitHub CLI are signed in. Missing tools install with consent, one at a
  time, from a fixed catalog via Homebrew, winget or npm; admin-only installs (Docker Desktop,
  Homebrew, Apple's command line tools, apt) are shown as commands to run. Never on a hosted
  server. Failed checks that hit "command not found" now name the missing tool, and approving a
  design warns about tools the project needs. macOS command line tool stubs are detected without
  triggering their install dialog.

## 0.14.0 — 2026-10-06
- **The learning loop runs itself.** Learning and routing are on by default (no change without
  evidence or rules). Every review verdict is settled by what happened next (the CTO's call on an
  escalation, failing release checks, an accepted release) and scores reviewers and QA: per ticket
  for escalations, once per reviewer for release-level results so one failed release cannot get a
  reviewer fired. After repeated failed reviews of the same kind of work across tickets, an
  architect proposes an approach (`submit_strategy`); once the CTO approves it, it competes with
  the current one on reviewed results. New: `orgforge learning`, Reviewer accuracy and learned
  approaches under Company knowledge, `learning.propose_after`, `learning.score_reviewers`.
- **Production stage.** A project with a `production:` entry in `org.yaml` is deployed after the
  CEO signs off: environment by environment, each with a deploy command, a health check with
  retries, an optional CEO/CTO go-ahead and automatic rollback to the last healthy version. Failures
  file an urgent incident and go to the CTO (retry, or send back with guidance). When every
  environment is healthy the project is *Live in production*, optionally monitored by a scheduled
  health check whose outages become incident tickets. Deploy commands are set by people only, get
  only the secrets listed under `env:`, and never run on a workspace that changed after sign-off.
  New: `orgforge deployments`, a Production card on each project, `deployments` table.
- **Engine failover.** With `failover.enabled`, an engine that hits its usage limit rests until
  its stated reset time (or `cooldown_minutes`) and the work continues on the next ready model in
  `failover.models`; the project pauses only when every option is resting. Switches are logged,
  recorded in routing decisions, and shown under Company knowledge and in `orgforge engines`;
  `orgforge engines --wake` tries a resting engine again. Off by default.
- Anthropic API rate limits and overloads (after the client's retries), HTTP 429/503 from
  OpenAI-compatible endpoints, and an unreachable local model server now count as usage limits:
  the project pauses (or fails over) instead of logging an error.
- **Codex tested.** Verified against Codex CLI 0.160.1 on a ChatGPT plan with a full task (build,
  code review, QA, checks). Fixed: builders used `--full-auto`, which Codex removed (now
  `--sandbox workspace-write`); prompts go on stdin instead of the command line; usage limits are
  found after Codex's echoed prompt, with their "try again in/at" time; token totals are recorded.

## 0.13.0 — 2026-10-06
- Reviewed strategy trajectories, task-specific routing evidence and cost per successful run.
- Persistent scheduled employees with leases, heartbeats, retries and dashboard lifecycle controls.
- Immutable benchmark competitions with separate candidate artifacts and no automatic promotion.
- Scoped production observations, deduplicated incident tickets, local credential scans, optional OSV and executable red-team checks.
- Model-planned customer personas verified in Chromium; independent eight-dimension board reviews with CEO decisions and stale-revision checks.
- SHA256-pinned local agent/skill catalog and signed, scoped, replay-safe federation proposals/results.
- Nonroot Docker hosting, persistent company volume, health checks, SQLite backups and Caddy HTTPS deployment files.
- Adaptive project teams with persisted assignments, configured capability matching,
  bottleneck visibility, and opt-in staffing bounded by existing role caps.
- Nine-category persistent memory with evidence references, SQLite FTS5 retrieval,
  migration of old memories, cross-project search, and failed-review lessons.
- Opt-in model selection from reviewed success/quality, latency and estimated costs;
  selected-model usage attribution and optional independent review models.
- Bounded `work` cycles that resume project state while preserving approval gates.
- Optional role-scoped stdio MCP tools and native Chromium journeys with origin
  restrictions, executable assertions and workspace screenshots.
- Company knowledge dashboard for memory, teams and model performance, with
  authenticated APIs and setup documentation in `docs/PHASE1.md`.


## 0.12.0
- **Skills.** Guidelines agents work by, by kind of role and department, on every engine. Built
  in: the Karpathy coding guidelines (andrej-karpathy-skills, MIT), on for technical roles. Add
  your own in the company's `skills/` folder or with `orgforge skills add <file-or-url>`.
- **Router endpoints.** `omniroute:auto` (OmniRoute) and `freellmapi:auto` (FreeLLMAPI), local
  OpenAI-compatible routers to many free and paid providers.

## 0.11.0
- **Quick tasks** (`orgforge task`, New task): one change straight to build, optionally on an
  existing repository or a GitHub issue, on an `orgforge/task-N` branch, with your checks and a
  CTO review of the changes; delivered as a patch or branch. Agents never push.
- **Watch and steer agents.** Every run is logged live; the agent console streams it and the CEO
  or CTO can message an agent mid-task. Diffs per ticket, commit and task.
- **More engines.** Codex, Gemini CLI, GitHub Copilot CLI, Cursor, OpenCode and Qwen Code presets
  (from their docs, marked untested). Local models through Ollama and LM Studio, and OpenAI,
  OpenRouter and Groq keys, through any OpenAI-compatible endpoint, per agent.
- **MIT licence.**
- Fix: product repositories ignore caches and build output; on most machines committed
  `__pycache__` files made parallel merges conflict.

## 0.10.0
- **CLI engines.** Agents can work through coding CLIs on their own logins instead of the
  pay-per-token API. Claude Code is built in (uses your Claude subscription; OrgForge removes
  `ANTHROPIC_API_KEY` so the CLI bills its own login). Add Codex, Gemini or any CLI under
  `engines:` in `org.yaml`. Read-only roles get read-only tools; reviewers may run tests but not
  edit. `orgforge engines --test` checks an engine; `orgforge org set-model --all cli:claude-code`
  moves the team.
- **Cheaper reviews.** `pipeline.review_mode`: `standard` (default; code review and QA per
  ticket), `thorough` (every reviewer role) or `light` (one reviewer). Release QA and audits
  always run.
- **Shared memory.** Agents `remember` lasting facts and decisions; the most relevant ones are
  given to later agents on the project and company-wide.
- **Office.** A live floor of departments and desks showing who is working, active or idle and
  on what, with live telemetry (calls, tokens, cost today, a 12-hour activity chart).
- **Installable app.** The dashboard installs as an app (manifest, icons, service worker);
  `orgforge app` starts it in its own window.
- **Project health.** Continuous integration on GitHub, issue and pull request templates,
  `CONTRIBUTING.md`, `SECURITY.md` and this changelog.

## 0.9.0
- Redesigned dashboard: sidebar navigation, Home overview, a page per project, project cards,
  team cards, collapsible decisions, toasts, links that survive refresh, light and dark, phones.

## 0.8.x
- Status questions in chat are answered from the company's records; ticket owners reply when the
  CEO or CTO files or comments; question tickets are answered and closed, never built.
- Costs and budgets, status reports, product review page with release download, customer
  feedback triage and numbered versions (`v1`, `v2`, ...).

## 0.7.0
- Ideas are assessed by product (with engineering, marketing and legal input), signed off by the
  CTO, decided by the CEO, and planned across departments before they are built.

## 0.6.0
- The CEO and CTO can chat with any agent; requests become tickets.

## 0.5.0
- Parallel tickets in git worktrees; workload-based hiring requests; teammates name new hires.

## 0.4.0
- Jira-style ticket tracker used by every agent and department, with handoffs and transfers.

## 0.3.x
- Executable acceptance checks before release; pinned CTO-approved `product.json`.

## 0.2.0
- Full company: design, security, data, reliability, compliance, marketing, support; audits.

## 0.1.0
- AI-staffed software company with a human CEO and CTO.
