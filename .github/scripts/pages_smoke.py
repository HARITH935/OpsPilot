#!/usr/bin/env python3
"""Smoke check of the public site: the first page, the shop and the Command Center (Phases 5.5 and 20, ADRs 0016, 0042).

    python3 .github/scripts/pages_smoke.py https://harith935.github.io/OpsPilot/

The same script runs twice (.github/workflows/pages.yml): on every pull request against the build served from a
sub-folder on this runner (a sub-path like /OpsPilot/ is what breaks absolute asset links), and after each deploy
against the real URL. There, SMOKE_PAGES_SHA256 says which three pages the run built: an old copy that still answers is
waited out, not checked. It looks at files only; what needs a browser (the story, OpsPilot's old links) is played
afterwards by deskbasket/tests/together.spec.ts. What it checks:

- the three pages are the right ones, and the files they load (scripts, stylesheet, icon, preview picture) answer 200;
- the four recordings answer, are JSON, and each one says it is a recording and names the CI run and commit it came
  from, as a link to github.com (what ADR 0016 promises);
- every recorded incident carries its label (which scenario was injected, what the grader said) and a link to the
  CI run it was recorded in (the graded run, or the remediation run);
- the Chaos Lab lists only scenarios whose `public` is a real boolean true/false (a visitor can never be offered a
  non-public one: the dashboard filters on it, this checks the data it filters).

Standard library only. Exit 0 = all good, 1 = something failed (each failure printed).
"""

import hashlib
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
# Each page's folder and title. The title, because a page in the wrong folder answers 200 too
PAGES = {"": "DeskBasket + OpsPilot", "shop/": "DeskBasket", "opspilot/": "OpsPilot Command Center"}
RETRIES = int(os.environ.get("SMOKE_RETRIES", "6"))  # a fresh deploy can take a moment to reach the CDN
WAIT_SECONDS = int(os.environ.get("SMOKE_WAIT_SECONDS", "10"))
OLD_COPY_SECONDS = 11 * 60  # GitHub allows a copy of a page to live for ten minutes (cache-control: max-age=600)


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


def wait_for_this_build(base: str, built: str) -> list[str]:
    """After a deploy the old pages may still answer for a while, and they would pass every check below."""
    end = time.monotonic() + OLD_COPY_SECONDS
    while True:
        pages = b"".join(get(base + folder)[1] for folder in PAGES)
        if hashlib.sha256(pages).hexdigest() == built:
            return []
        if time.monotonic() > end:
            return [f"{base}: still not the pages this run built"]
        time.sleep(WAIT_SECONDS)


def check_page(address: str, title: str) -> list[str]:
    """The page at this address is the one that belongs there, and every file it names is there too."""
    status, body = get(address)
    if status != 200:
        return [f"{address}: answered {status}"]
    html = body.decode("utf-8", "replace")
    problems = []
    if f"<title>{title}</title>" not in html:
        problems.append(f"{address}: not the page {title!r}")
    if 'id="root"' not in html:
        problems.append(f'{address}: no <div id="root"> in the page')
    links = re.findall(r'(?:src|href)="(\.\.?/[^"]+)"', html)
    # The picture for links to the page is named with the public address: here, look for it beside this page
    links += re.findall(r'property="og:image" content="https://harith935\.github\.io/OpsPilot/([^"]+)"', html)
    if not any(link.endswith(".js") for link in links):
        problems.append(f"{address}: the page loads no script (asset links broken under a sub-path?)")
    if not any(link.endswith(".css") for link in links):
        problems.append(f"{address}: the page loads no stylesheet")
    for link in links:
        got, _ = get(urljoin(address, link))
        if got != 200:
            problems.append(f"{urljoin(address, link)}: answered {got}")
    return problems


def run(base: str) -> list[str]:
    base = base if base.endswith("/") else base + "/"
    built = os.environ.get("SMOKE_PAGES_SHA256")
    problems = wait_for_this_build(base, built) if built else []

    for folder, title in PAGES.items():
        problems += check_page(base + folder, title)

    for name in RECORDINGS:
        url = urljoin(base, f"opspilot/recorded/{name}.json")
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
    print(f"OK  {sys.argv[1]}: the {len(PAGES)} pages with their files, and the {len(RECORDINGS)} recordings, are as promised")
    return 0


if __name__ == "__main__":
    sys.exit(main())
