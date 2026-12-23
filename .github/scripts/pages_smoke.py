#!/usr/bin/env python3
"""Smoke check of the published Command Center (Phase 5.5, ADR 0016).

    python3 .github/scripts/pages_smoke.py https://harith935.github.io/OpsPilot/

The same script runs twice (.github/workflows/pages.yml): on every pull request against the build served from a
sub-folder on this runner (a sub-path like /OpsPilot/ is what breaks absolute asset links), and after each deploy
against the real URL. It checks what ADR 0016's acceptance promises about the public page:

- the page and the files it loads (script, stylesheet) answer 200;
- the four recordings answer, are JSON, and each one says it is a recording and names the CI run and commit it came
  from, as a link to github.com;
- every recorded incident carries its label (which scenario was injected, what the grader said) and a link to the
  CI run it was recorded in (the graded run, or the remediation run);
- the Chaos Lab lists only scenarios whose `public` is a real boolean true/false (a visitor can never be offered a
  non-public one: the dashboard filters on it, this checks the data it filters).

Standard library only. Exit 0 = all good, 1 = something failed (each failure printed).
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

RUN_URL = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/actions/runs/\d+$")
RECORDINGS = ("health", "incidents", "scenarios", "evals")
RETRIES = int(os.environ.get("SMOKE_RETRIES", "6"))  # a fresh deploy can take a moment to reach the CDN
WAIT_SECONDS = int(os.environ.get("SMOKE_WAIT_SECONDS", "10"))


def get(url: str) -> tuple[int, bytes]:
    """(status, body), trying again while the page is not there yet. An HTTP error status is an answer, not a crash."""
    last: tuple[int, bytes] = (0, b"")
    for attempt in range(RETRIES):
        request = urllib.request.Request(url, headers={"User-Agent": "opspilot-pages-smoke"})
        try:
            with urllib.request.urlopen(request, timeout=20) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as e:
            last = (e.code, b"")
        except (urllib.error.URLError, TimeoutError) as e:
            last = (0, str(e).encode())
        if attempt < RETRIES - 1:
            time.sleep(WAIT_SECONDS)
    return last


def check_provenance(name: str, provenance: object) -> list[str]:
    """What every recording must say about itself: that it is one, and the run it came from."""
    if not isinstance(provenance, dict):
        return [f"{name}: no provenance"]
    problems = []
    if provenance.get("kind") != "recording":
        problems.append(f"{name}: provenance.kind is {provenance.get('kind')!r}, not 'recording'")
    run = provenance.get("runUrl")
    if not isinstance(run, str) or not RUN_URL.match(run):
        problems.append(f"{name}: provenance.runUrl is {run!r}, not a link to a GitHub Actions run")
    for key in ("commit", "note", "capturedAt"):
        if not isinstance(provenance.get(key), str) or not provenance[key]:
            problems.append(f"{name}: provenance.{key} is missing")
    return problems


def check_content(name: str, data: object) -> list[str]:
    if not isinstance(data, dict):
        return [f"{name}: not a JSON object"]
    problems = check_provenance(name, data.get("provenance"))
    if name == "incidents":
        incidents = data.get("incidents")
        if not isinstance(incidents, list) or not incidents:
            problems.append("incidents: the list is empty")
        else:
            for item in incidents:
                label = item.get("recorded") if isinstance(item, dict) else None
                name_of = item.get("id") if isinstance(item, dict) else item
                if not isinstance(label, dict):
                    problems.append(f"incidents: {name_of!r} has no recorded label")
                    continue
                # each incident links to the CI run it was recorded in (the graded run, or the remediation run)
                run = label.get("run")
                if not isinstance(run, dict) or not isinstance(run.get("url"), str) or not RUN_URL.match(run["url"]):
                    problems.append(f"incidents: {name_of!r} does not link to the CI run it was recorded in")
    if name == "scenarios":
        cards = data.get("scenarios")
        if not isinstance(cards, list) or not cards:
            problems.append("scenarios: the list is empty")
        else:
            for card in cards:
                if not isinstance(card, dict) or not isinstance(card.get("public"), bool):
                    problems.append(f"scenarios: {card.get('id') if isinstance(card, dict) else card!r}: public is not a boolean")
    return problems


def run(base: str) -> list[str]:
    base = base if base.endswith("/") else base + "/"
    problems: list[str] = []

    status, body = get(base)
    if status != 200:
        return [f"{base}: answered {status}"]
    html = body.decode("utf-8", "replace")
    if 'id="root"' not in html:
        problems.append(f"{base}: no <div id=\"root\"> in the page")
    assets = re.findall(r'(?:src|href)="(\./assets/[^"]+\.(?:js|css))"', html)
    if not any(a.endswith(".js") for a in assets):
        problems.append(f"{base}: the page loads no script (asset links broken under a sub-path?)")
    if not any(a.endswith(".css") for a in assets):
        problems.append(f"{base}: the page loads no stylesheet")
    for asset in assets:
        got, _ = get(urljoin(base, asset))
        if got != 200:
            problems.append(f"{urljoin(base, asset)}: answered {got}")

    for name in RECORDINGS:
        url = urljoin(base, f"recorded/{name}.json")
        got, raw = get(url)
        if got != 200:
            problems.append(f"{url}: answered {got}")
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            problems.append(f"{url}: not JSON")
            continue
        problems += check_content(name, data)
    return problems


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    problems = run(sys.argv[1])
    for problem in problems:
        print(f"FAIL  {problem}")
    if problems:
        print(f"{len(problems)} problem(s)")
        return 1
    print(f"OK  {sys.argv[1]}: the page, its assets and the {len(RECORDINGS)} recordings are as ADR 0016 promises")
    return 0


if __name__ == "__main__":
    sys.exit(main())
