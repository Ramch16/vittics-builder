"""Cheap pre-review checks. Never execute unapproved dependency scripts."""
import json
import re


def foundation_error(ws):
    manifest = ws.resolve("package.json")
    contract = ws.resolve("product.json")
    if not manifest.is_file() or not contract.is_file():
        return ""
    repair = ("Regenerate and commit the full npm lockfile with npm install "
              "--package-lock-only --ignore-scripts, then verify npm ci and the build.")
    try:
        data = json.loads(contract.read_text(encoding="utf-8"))
        commands = [data.get("setup"), (data.get("serve") or {}).get("setup")]
        commands.extend(c.get("command") for c in data.get("checks", []))
        if not any(re.match(r"^\s*npm\s+ci(?:\s|$)", str(c)) for c in commands):
            return ""
        package = json.loads(manifest.read_text(encoding="utf-8"))
        lock = ws.resolve("npm-shrinkwrap.json")
        if not lock.is_file():
            lock = ws.resolve("package-lock.json")
        if not lock.is_file():
            return "npm ci requires a lockfile. " + repair
        resolved = json.loads(lock.read_text(encoding="utf-8"))
        entries = resolved.get("packages")
        if entries is None and resolved.get("lockfileVersion") == 1:
            entries = resolved.get("dependencies", {})
            prefix = ""
        else:
            prefix = "node_modules/"
        if not isinstance(entries, dict):
            return "Invalid npm lockfile. " + repair
        missing = sorted(name for group in ("dependencies", "devDependencies")
                         for name in package.get(group, {}) if prefix + name not in entries)
        if missing:
            return "Lockfile missing " + ", ".join(missing[:8]) + ". " + repair
    except (ValueError, OSError, TypeError, AttributeError):
        return "Correct malformed product.json, package.json or npm lockfile before review."
    return ""
