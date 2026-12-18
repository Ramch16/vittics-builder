"""A bounded build path for new, offline single-page tools. No model-written host commands."""

import json
import re

from .sizing import suggest_size
from .review_policy import SENSITIVE

FILES = ("index.html", "styles.css", "app.js", "app.test.cjs")
DESIGN = """Consider two distinct visual directions internally. Pick one that matches the brief and
carry a single motif through typography, geometry, lighting and press feedback. Use system type,
responsive spacing, light/dark palettes, 44px targets, 4.5:1 text contrast, visible keyboard focus,
native controls, reduced motion and accessible announcements. Check long values and errors.
At 375x667 and 1280x800 keep the primary tool in view. No decorative clutter or remote assets."""
PREVIEW = """const http = require('node:http'), fs = require('node:fs');
const files = new Map([['/', 'index.html'],['/index.html','index.html'],['/styles.css','styles.css'],['/app.js','app.js']]);
const types = {'index.html':'text/html','styles.css':'text/css','app.js':'text/javascript'};
const server = http.createServer((req,res)=>{
 const name=files.get(req.url);
 if(!name || !fs.existsSync(name) || !fs.lstatSync(name).isFile()) return res.writeHead(404).end();
 res.writeHead(200,{'Content-Type':types[name]+'; charset=utf-8','X-Content-Type-Options':'nosniff',
 'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; base-uri 'none'; form-action 'none'"});
 res.end(fs.readFileSync(name));
});
if(require.main===module) server.listen(Number(process.env.PORT||8080),'127.0.0.1');
module.exports=server;
"""
ASSETS = r"""const test=require('node:test'), assert=require('node:assert/strict');
test('local page and assets',async t=>{
 const server=require('./preview.cjs');
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 t.after(()=>server.close());
 for (const file of ['/','/styles.css','/app.js']){
  const r=await fetch('http://127.0.0.1:'+server.address().port+file);
  assert.equal(r.status,200);
  const text=await r.text();
  assert.ok(text.trim());
  if(file==='/'){assert.match(text,/styles\.css/);assert.match(text,/app\.js/)}
 }
});
"""


def eligible(brief):
    if suggest_size(brief)[0] != "small":
        return False
    text = re.sub(
        r"\bno (?:external dependencies,? )?(?:backend|deployment)(?: or deployment)?\b", "", brief, flags=re.I
    )
    return bool(
        re.search(r"\b(?:web app|html|webpage)\b", text, re.I)
        and re.search(r"\b(?:offline|local|single.page)\b", text, re.I)
        and re.search(r"\b(?:vanilla|no external dependencies|plain html)\b", text, re.I)
        and not re.search(
            r"auth|log.?in|payment|finance|medical|health|sensitive|storage|persist|upload|"
            r"backend|deploy|server|database|account|\bapi\b|cloud|remote|network|password|"
            r"bank|encrypt|secret|token|permission|oauth|shared|tracking|crypto|third.party",
            text,
            re.I,
        )
    )


def arithmetic(brief):
    """Only enable this profile for conventional four-function decimal calculators."""
    return (
        bool(re.search(r"\bcalculator\b", brief, re.I))
        and all(
            re.search(pattern, brief, re.I)
            for pattern in ("percent", "decimal", "sign", "keyboard", "divide by 100", "clear")
        )
        and not re.search(r"scientific|mortgage|tax|currency|loan|financial", brief, re.I)
    )


ARITHMETIC_TESTS = """
const test=require('node:test'),assert=require('node:assert/strict');
const {step,initial}=require('./app.js');
for(const [keys,expected] of [
 ['12+7=','19'],['9-4=','5'],['6*3=','18'],['8/2=','4'],['0.1+0.2=','0.3'],
 ['10.1-10=','0.1'],['100.01-100=','0.01'],['1..2','1.2'],['50%','0.5'],
 ['0.00001%2','2'],['0.00001%.','0.'],[['5','sign','sign'],'5'],
 [['8','/','0','=','clear','1','2','+','7','='],'19']
]) test(String(keys),()=>assert.equal([...keys].reduce(step,initial()).value,expected));
test('error',()=>assert.ok([...'8/0='].reduce(step,initial()).error));
"""


def requirements(brief):
    criteria = [
        brief,
        "Launch offline and via the local preview. No external requests or persistence.",
        "Verify both viewport sizes and themes, click, touch, Tab/Shift+Tab, Space, feedback, "
        "contrast, long input, reduced motion and error recovery. Verify actual screen reader announcements.",
    ]
    if arithmetic(brief):
        criteria.extend(
            [
                "Start and reload at zero with empty expression. Show the pending operator and second operand.",
                "Test 12+7, 9-4, 6*3, 8/2 and 0.1+0.2. Ignore a duplicate decimal.",
                "Toggle sign twice. After 0.00001% a digit or dot starts a new entry, never edits an exponent.",
                "Recover from division by zero with AC or Escape, then repeat addition. Support Enter and =.",
            ]
        )
    return criteria


def scaffold(ws, p):
    criteria = requirements(p["brief"])
    contract = dict(
        schema_version=2,
        name=p["name"],
        setup="Node 22+ for checks, no install.",
        run="Open index.html offline or run node preview.cjs on localhost:8080.",
        serve=dict(command="node preview.cjs", health="/"),
        checks=[
            dict(
                id="assets",
                requirement="Load the local HTML, CSS and JS over loopback.",
                command="node --test --test-timeout=10000 assets.test.cjs",
            ),
            dict(
                id="behavior",
                requirement="Exercise production logic and input transitions.",
                command="node --test --test-timeout=10000 app.test.cjs",
            ),
        ],
        requirements=[
            dict(
                id=f"FLOW-{i:03}",
                description=c,
                risk="medium",
                required_checks=["assets"] if i == 2 else ["behavior", "assets"],
            )
            for i, c in enumerate(criteria, 1)
        ],
    )
    if arithmetic(p["brief"]):
        ws.write_file("arithmetic.test.cjs", ARITHMETIC_TESTS)
        contract["checks"][1]["command"] += " arithmetic.test.cjs"
    for name, text in {
        "product.json": json.dumps(contract, indent=2),
        "preview.cjs": PREVIEW,
        "assets.test.cjs": ASSETS,
        "README.md": contract["run"] + "\nRun node --test for checks.",
        "docs/OPERATIONS.md": "Loopback only. Stop with Ctrl+C. No installation or persistent data.",
        "docs/ARCHITECTURE.md": "Local HTML, CSS and JS. Separate state transitions from rendering. "
        "Node built-in tests and fixed local preview. Browser and human checks remain required.",
    }.items():
        ws.write_file(name, text)
    return dict(
        key="static-ui",
        title="Implement and test the local interface",
        role="frontend_engineer",
        description="Build the approved offline tool and test its production behavior.",
        depends_on=[],
    )


def prompt(ws, feedback):
    arithmetic_api = ""
    if ws.resolve("arithmetic.test.cjs").is_file():
        arithmetic_api = """Use accurate decimal arithmetic (scaled integer/BigInt for +,-,*, bounded precision
division with correct signs and zero checks). Avoid precision cancellation, including 10.1-10 and 100.01-100.
Handle long values without clipping; scale to fit and bound digit entry. Use a shared pure reducer.
An independent Node suite is supplied. Match its public API exactly: export initial() returning fresh state,
step(state,action) returning state with value string (ASCII, e.g. '0.' while entering) and truthy error
on divide by zero. Actions are ASCII keys including '=' plus 'sign' and 'clear'. Enter maps to '='.
Don't copy the supplied tests. Add focused keyboard and additional edge tests.
"""
    return (
        """Generate the whole static app directly. No tools, shell, commentary or fences.
Output these four plain file sections, each starting on its own line exactly as below, then the file contents:
@@ index.html
@@ styles.css
@@ app.js
@@ app.test.cjs
Keep the response focused, roughly 3000 tokens of readable code. Keep tests concise and table driven.
Implement transient .pressed styling on pointerdown and click lasting at least 110ms for fast taps,
use filter brightness even under reduced motion. Avoid relying on :active alone.
Use relative styles.css and deferred app.js. No inline code, network, storage, third-party libraries,
eval or external assets. Export pure logic for Node via guarded module.exports. Use node:test and strict
assertions against production logic. No filesystem, DOM mocks, network or process access in tests.
Browser checks happen separately.
Use native buttons with data-action values matching literal ASCII input, clear and sign where relevant.
Use #display and #expression for calculator outputs. Provide polite result and assertive error live regions.
"""
        + arithmetic_api
        + ws.read_file("docs/PRD.md")
        + "\n"
        + ws.read_file("docs/DESIGN.md")
        + "\n"
        + feedback
    )


def unpack(text):
    parts = re.split(r"(?m)^@@ ([^\r\n]+)\r?\n", text.strip())
    if parts[0] or tuple(parts[1::2]) != FILES or not all(x.strip() for x in parts[2::2]):
        raise ValueError("Incomplete static application. Expected four ordered file sections.")
    return dict(zip(FILES, parts[2::2]))


def low_risk(ws, paths):
    if not paths or set(paths) - set(FILES):
        return False
    from .tools import MAX_OUTPUT

    if any(not ws.resolve(name).is_file() or ws.resolve(name).stat().st_size > MAX_OUTPUT for name in FILES):
        return False
    code = "\n".join(ws.read_file(f) for f in FILES)
    return not (
        SENSITIVE.search(code)
        or re.search(
            r"fetch\s*\(|XMLHttpRequest|WebSocket|https?://|\beval\b|innerHTML|child_process|"
            r"\bFunction\s*\(|document\.cookie|localStorage|sessionStorage|indexedDB|node:(?:fs|net|vm|http)",
            code,
            re.I,
        )
    )
