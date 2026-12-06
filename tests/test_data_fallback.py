"""Runtime regression tests for the demo-fallback contract in lib/data.js.

These execute the real module in Node with a stubbed document, because the
auth/error/demo classification is behaviour rather than code shape. Skipped
when Node is unavailable; no JS dependencies are installed.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
DATA = os.path.abspath(os.path.join(ROOT, "frontend", "js", "lib", "data.js"))
NODE = shutil.which("node")

HARNESS = r"""
import { pathToFileURL } from "node:url";

const events = [];
const logged = [];
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
globalThis.document = { dispatchEvent: (event) => { events.push(event.detail); return true; } };
const originalError = console.error;
console.error = (...args) => { logged.push(args.map((arg) => String(arg)).join(" ")); };

const { load } = await import(pathToFileURL(process.argv[2]).href);

const authError = () => { const err = new Error("Session required"); err.kind = "auth"; throw err; };
const serverError = () => { const err = new Error("Server exploded"); err.kind = "server"; throw err; };

async function capture(name, fetcher, demoFactory) {
  events.length = 0;
  logged.length = 0;
  const result = await load(fetcher, demoFactory, 7);
  return {
    name,
    source: result.source,
    reason: result.reason,
    has_data: result.data !== null && result.data !== undefined,
    events: events.map((e) => `${e.state}:${e.source === undefined ? "" : e.source}:${e.generation}`),
    logged: logged.length,
  };
}

const cases = [];
cases.push(await capture("auth_null", authError, () => null));
cases.push(await capture("auth_undefined", authError, () => undefined));
cases.push(await capture("auth_valid", authError, () => ({ ok: 1 })));
cases.push(await capture("auth_throwing", authError, () => { throw new Error("fixture broke"); }));
cases.push(await capture("auth_no_factory", authError, null));
cases.push(await capture("error_null", serverError, () => null));
cases.push(await capture("error_valid", serverError, () => ({ ok: 1 })));
cases.push(await capture("live", async () => ({ ok: 2 }), () => null));
cases.push(await capture("thrown_null", async () => { throw null; }, () => null));

console.error = originalError;
console.log(JSON.stringify(cases));
"""


@pytest.mark.skipif(NODE is None, reason="node is required to execute lib/data.js")
def test_demo_fallback_classification(tmp_path):
    harness = tmp_path / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(harness), DATA], capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    cases = {case["name"]: case for case in json.loads(proc.stdout.strip().splitlines()[-1])}

    # Every request announces exactly one pending and one result, tagged with
    # the generation the page supplied.
    for case in cases.values():
        assert len(case["events"]) == 2, case
        assert case["events"][0] == "pending::7", case
        assert case["events"][1].startswith("result:"), case
        assert case["events"][1].endswith(":7"), case

    # A null/undefined/absent fixture is not a rendered demo: the true auth
    # state survives and no fallback data is claimed.
    for name in ("auth_null", "auth_undefined", "auth_no_factory"):
        case = cases[name]
        assert case["source"] == "auth", case
        assert case["reason"] == "auth", case
        assert case["has_data"] is False, case
        assert case["events"][1] == "result:auth:7", case

    # A valid fixture is labelled demo, while still reporting why it was used.
    valid = cases["auth_valid"]
    assert valid["source"] == "demo", valid
    assert valid["reason"] == "auth", valid
    assert valid["has_data"] is True, valid
    assert valid["events"][1] == "result:demo:7", valid

    # A throwing fixture is logged and leaves the auth state intact.
    throwing = cases["auth_throwing"]
    assert throwing["source"] == "auth", throwing
    assert throwing["events"][1] == "result:auth:7", throwing
    assert throwing["logged"] >= 1, throwing

    # Non-auth failures keep the error classification without a fixture …
    null_error = cases["error_null"]
    assert null_error["source"] == "error", null_error
    assert null_error["reason"] == "error", null_error
    assert null_error["events"][1] == "result:error:7", null_error

    # … and are logged even when a valid fixture covers the section.
    valid_error = cases["error_valid"]
    assert valid_error["source"] == "demo", valid_error
    assert valid_error["reason"] == "error", valid_error
    assert valid_error["logged"] >= 1, valid_error

    # Success and primitive throws still settle exactly once.
    assert cases["live"]["source"] == "live", cases["live"]
    assert cases["live"]["reason"] is None, cases["live"]
    assert cases["live"]["events"][1] == "result:live:7", cases["live"]
    assert cases["thrown_null"]["source"] == "error", cases["thrown_null"]
    assert cases["thrown_null"]["events"][1] == "result:error:7", cases["thrown_null"]
