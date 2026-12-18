# Offline web tools

When a new small brief explicitly asks for a local, dependency-free vanilla web interface, Vittics can use a fixed plan. Auto sizing can select this path too. It requires a staffed CLI frontend engineer. Account, storage, server and other sensitive requests are excluded by a conservative text filter. Choose Standard for larger products, regulated work or ambiguous requirements. Set `micro_apps: false` in org.yaml to disable this path for new work.

## How the workflow operates

1. The brief becomes the requirements. A short visual guide covers composition, typography, keyboard use, touch and both themes. The CEO reviews those requirements under the project's normal approval settings.
2. A shared loopback preview, asset test and Node test contract replace custom infrastructure. The CTO reviews the plan. The host needs Node 22 or newer. Generated tests execute under the company's existing command policy. Treat their code as untrusted and use isolation for unfamiliar inputs.
3. The builder returns four named files in one response. The host validates the file list before writing. The four-function calculator profile adds an independently maintained arithmetic regression suite. The generated app still supplies the calculator implementation and its own tests.
4. Under adaptive review, simple known files receive code review and QA at release. Unrecognized or sensitive changes retain the normal review policy. On a confirmed defect, QA can wait for the corrected candidate. Changed acceptance commands still need approval.
5. Release QA gets the source and host evidence. When the existing browser integration allows the QA role and screenshots are enabled, Playwright also visits an offline copy at two sizes and two themes. The browser helper serves only the supplied page, CSS and JS and stores images in `.shots/`. Its observations do not demonstrate speech, physical taps or complete behavior. Verify actual spoken results and error recovery before confirming missing evidence. A changed candidate invalidates earlier evidence.

## Controls

Merge these keys into your existing org.yaml only if you want per-project limits. Zero means unlimited. Each agent and task limit applies within a project.

```yaml
micro_apps: true
token_budgets:
  project: 40000
  task: 35000
  agent: 25000
```

Vittics checks recorded usage before each new model call. In-flight calls, concurrent work, and engines with incomplete usage data can exceed the target. These limits cannot guarantee a subscription quota or a monetary ceiling. When work stops, inspect usage, adjust the configuration if appropriate, restart and resolve the pending attention item.

Use existing `routing.rules` lists for `micro_build`, `micro_review`, `micro_qa`, `routine`, and `sensitive`. Only configure engines you intend to use. For routine work with comparable histories, candidates with lower known prices go first. Unknown subscription prices preserve configured order. Without an applicable rule, the agent keeps its assigned model.

Independent tickets with the same priority are ordered by how many waiting tickets directly depend on each. The existing parallelism setting still bounds simultaneous work. Matching unstarted agent suggestions can be promoted into the plan when title, role and description match. Different scopes stay separate.
