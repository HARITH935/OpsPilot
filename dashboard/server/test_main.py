"""The page server on a made-up page: what it hands out, with which headers, and what it doesn't."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from main import create_app


@pytest.fixture
def browser(tmp_path: Path) -> TestClient:
    page = tmp_path / "page"
    (page / "assets").mkdir(parents=True)
    (page / "recorded").mkdir()
    (page / "index.html").write_text("<title>OpsPilot Command Center</title>")
    (page / "assets" / "index-1a2b3c.js").write_text("console.log(1)")
    (page / "recorded" / "evals.json").write_text("{}")
    (tmp_path / "main.py").write_text("not for visitors")
    return TestClient(create_app(page))


def test_the_page_is_asked_for_again_each_time(browser: TestClient) -> None:
    answer = browser.get("/")
    assert answer.status_code == 200
    assert "OpsPilot Command Center" in answer.text
    assert answer.headers["cache-control"] == "no-cache"
    again = browser.get("/", headers={"If-None-Match": answer.headers["etag"]})
    assert (again.status_code, again.text) == (304, "")


def test_its_scripts_are_kept(browser: TestClient) -> None:
    answer = browser.get("/assets/index-1a2b3c.js")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/javascript")
    assert answer.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_the_recordings_can_change(browser: TestClient) -> None:
    assert browser.get("/recorded/evals.json").headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/", "/assets/index-1a2b3c.js", "/recorded/evals.json"])
def test_no_other_site_may_run_scripts_in_it_or_frame_it(browser: TestClient, path: str) -> None:
    headers = browser.get(path).headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/nope", "/assets", "/assets/", "/%2e%2e/main.py", "/assets/..%2f..%2fmain.py"])
def test_nothing_else_is_there(browser: TestClient, path: str) -> None:
    assert browser.get(path, follow_redirects=False).status_code == 404


def test_it_only_hands_out(browser: TestClient) -> None:
    assert browser.post("/").status_code == 405
