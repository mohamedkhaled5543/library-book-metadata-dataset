import csv
import hashlib

import pytest

from src.mit_collection import scraper


class FakeResponse:
    def __init__(
        self,
        text="",
        status_code=200,
        url="https://ocw.mit.edu/robots.txt",
        headers=None,
        content=None,
    ):
        self.status_code = status_code
        self.url = url
        self.headers = headers or {}
        if content is None:
            self.text = text
            self.content = text.encode("utf-8")
        else:
            # Mirror requests: for text/plain without a charset, .text is
            # decoded as ISO-8859-1, so it may differ from the raw bytes.
            self.content = content
            self.text = content.decode("iso-8859-1")

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}")


def test_user_agent_contains_project_and_contact():
    client = scraper.EthicalMITScraper()
    user_agent = client.session.headers["User-Agent"]

    assert "LibraryBookMetadataProject" in user_agent
    assert "contact:" in user_agent
    assert "@" in user_agent


def test_wait_before_request_enforces_delay(monkeypatch):
    client = scraper.EthicalMITScraper()

    times = iter([10.0, 10.2, 11.0])
    sleeps = []

    monkeypatch.setattr(scraper.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(scraper.time, "sleep", lambda seconds: sleeps.append(seconds))

    client.wait_before_request("ocw.mit.edu")
    client.wait_before_request("ocw.mit.edu")

    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.8)


def test_wait_before_request_enforces_delay_across_hosts(monkeypatch):
    client = scraper.EthicalMITScraper()

    times = iter([20.0, 20.2, 21.0])
    sleeps = []

    monkeypatch.setattr(scraper.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(scraper.time, "sleep", lambda seconds: sleeps.append(seconds))

    client.wait_before_request("ocw.mit.edu")
    client.wait_before_request("www.ocw.mit.edu")

    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.8)


def test_robots_rules_are_cached(monkeypatch):
    client = scraper.EthicalMITScraper()
    requests_made = []

    def fake_get(url, timeout):
        requests_made.append(url)
        return FakeResponse(text="User-agent: *\nDisallow: /private\n")

    monkeypatch.setattr(client, "wait_before_request", lambda host: None)
    monkeypatch.setattr(client.session, "get", fake_get)

    first = client.get_robots_parser("https://ocw.mit.edu/course")
    second = client.get_robots_parser("https://ocw.mit.edu/another-course")

    assert first is second
    assert len(requests_made) == 1


def test_cached_page_is_used_when_hash_matches(monkeypatch, tmp_path):
    cache_dir = tmp_path / "mit_pages"
    cache_dir.mkdir()
    manifest_path = tmp_path / "MANIFEST.csv"

    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)

    client = scraper.EthicalMITScraper()

    cached_file = cache_dir / "test-course.html"
    content = "<html>cached page</html>"
    cached_file.write_text(content, encoding="utf-8")

    content_hash = hashlib.sha256(cached_file.read_bytes()).hexdigest()

    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerow({
            "course_id": "test-course",
            "course_title": "Test Course",
            "source_url": "https://ocw.mit.edu/course",
            "final_url": "https://ocw.mit.edu/course",
            "retrieved_at_utc": "",
            "local_path": "test-course.html",
            "sha256": content_hash,
            "row_count": "0",
            "http_status": "200",
            "notes": "",
        })

    def unexpected_robots_check(url):
        raise AssertionError(
            "Verified cached pages should not trigger a network check"
        )

    monkeypatch.setattr(client, "is_allowed", unexpected_robots_check)

    result = client.download_course({
        "course_id": "test-course",
        "source_url": "https://ocw.mit.edu/course",
        "course_title": "Test Course",
    })

    assert result == cached_file
    assert result.read_text(encoding="utf-8") == content


def test_cached_page_is_rejected_when_source_url_changes(monkeypatch, tmp_path):
    cache_dir = tmp_path / "mit_pages"
    cache_dir.mkdir()
    manifest_path = tmp_path / "MANIFEST.csv"

    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)

    client = scraper.EthicalMITScraper()

    cached_file = cache_dir / "test-course.html"
    cached_file.write_text("<html>cached page</html>", encoding="utf-8")
    content_hash = hashlib.sha256(cached_file.read_bytes()).hexdigest()

    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerow({
            "course_id": "test-course",
            "course_title": "Test Course",
            "source_url": "https://ocw.mit.edu/old-course",
            "final_url": "https://ocw.mit.edu/old-course",
            "retrieved_at_utc": "",
            "local_path": "test-course.html",
            "sha256": content_hash,
            "row_count": "0",
            "http_status": "200",
            "notes": "",
        })

    result = client.download_course({
        "course_id": "test-course",
        "source_url": "https://ocw.mit.edu/new-course",
        "course_title": "Test Course",
    })

    assert result is None


def test_cached_page_is_rejected_when_hash_mismatches(monkeypatch, tmp_path):
    cache_dir = tmp_path / "mit_pages"
    cache_dir.mkdir()
    manifest_path = tmp_path / "MANIFEST.csv"

    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)

    client = scraper.EthicalMITScraper()

    cached_file = cache_dir / "test-course.html"
    cached_file.write_text("<html>modified page</html>", encoding="utf-8")

    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerow({
            "course_id": "test-course",
            "course_title": "Test Course",
            "source_url": "https://ocw.mit.edu/course",
            "final_url": "https://ocw.mit.edu/course",
            "retrieved_at_utc": "",
            "local_path": "test-course.html",
            "sha256": "incorrect-hash",
            "row_count": "0",
            "http_status": "200",
            "notes": "",
        })

    result = client.download_course({
        "course_id": "test-course",
        "source_url": "https://ocw.mit.edu/course",
        "course_title": "Test Course",
    })

    assert result is None


def test_cached_page_without_manifest_is_rejected(monkeypatch, tmp_path):
    cache_dir = tmp_path / "mit_pages"
    cache_dir.mkdir()

    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", tmp_path / "missing_manifest.csv")

    client = scraper.EthicalMITScraper()

    cached_file = cache_dir / "test-course.html"
    cached_file.write_text("<html>cached page</html>", encoding="utf-8")

    result = client.download_course({
        "course_id": "test-course",
        "source_url": "https://ocw.mit.edu/course",
        "course_title": "Test Course",
    })

    assert result is None


def test_robots_404_is_treated_as_no_published_rules(monkeypatch):
    client = scraper.EthicalMITScraper()

    def fake_get(url, timeout):
        return FakeResponse(text="", status_code=404, url=url)

    monkeypatch.setattr(client, "wait_before_request", lambda host: None)
    monkeypatch.setattr(client.session, "get", fake_get)

    assert client.is_allowed("https://ocw.mit.edu/course")


def test_robots_server_error_fails_closed(monkeypatch):
    client = scraper.EthicalMITScraper()

    def fake_get(url, timeout):
        return FakeResponse(text="", status_code=503, url=url)

    monkeypatch.setattr(client, "wait_before_request", lambda host: None)
    monkeypatch.setattr(client.session, "get", fake_get)

    with pytest.raises(Exception):
        client.is_allowed("https://ocw.mit.edu/course")


def test_crawl_delay_is_read(monkeypatch):
    client = scraper.EthicalMITScraper()

    def fake_get(url, timeout):
        return FakeResponse(
            text="User-agent: *\nCrawl-delay: 3\n",
            url=url,
        )

    monkeypatch.setattr(client, "wait_before_request", lambda host: None)
    monkeypatch.setattr(client.session, "get", fake_get)

    assert client.get_crawl_delay("https://ocw.mit.edu/course") == 3


def test_robots_rules_block_disallowed_paths(monkeypatch):
    client = scraper.EthicalMITScraper()

    def fake_get(url, timeout):
        return FakeResponse(
            text="User-agent: *\nDisallow: /private\n",
            url=url,
        )

    monkeypatch.setattr(client, "wait_before_request", lambda host: None)
    monkeypatch.setattr(client.session, "get", fake_get)

    assert client.is_allowed("https://ocw.mit.edu/public/page")
    assert not client.is_allowed("https://ocw.mit.edu/private/page")


def test_download_course_fetches_saves_raw_html_and_manifest(monkeypatch, tmp_path):
    cache_dir = tmp_path / "data" / "raw" / "mit_pages"
    manifest_path = tmp_path / "data" / "MANIFEST.csv"

    monkeypatch.setattr(scraper, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)

    client = scraper.EthicalMITScraper()
    calls = []
    sleeps = []
    clock = [0.0]

    def fake_monotonic():
        return clock[0]

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    def fake_get(url, timeout, **kwargs):
        calls.append(url)
        clock[0] += 0.4
        if url.endswith("/robots.txt"):
            return FakeResponse(
                text="User-agent: *\nDisallow: /private\n",
                status_code=200,
                url=url,
            )
        return FakeResponse(
            text="<html><body><article class='content'><p>Readings</p></article></body></html>",
            status_code=200,
            url=url,
        )

    monkeypatch.setattr(scraper.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(scraper.time, "sleep", fake_sleep)
    monkeypatch.setattr(client.session, "get", fake_get)

    result = client.download_course({
        "course_id": "6.006-fall-2011",
        "course_title": "Introduction to Algorithms",
        "source_url": "https://ocw.mit.edu/courses/6-006/pages/readings/",
    })

    assert result == cache_dir / "6.006-fall-2011.html"
    assert result.exists()
    assert len(calls) == 2
    assert calls[0] == "https://ocw.mit.edu/robots.txt"
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(1.0)

    records = client.load_manifest()
    assert len(records) == 1
    assert records[0]["local_path"] == "data/raw/mit_pages/6.006-fall-2011.html"
    assert records[0]["sha256"] == hashlib.sha256(result.read_bytes()).hexdigest()


def test_download_course_blocks_redirect_to_disallowed_target(monkeypatch, tmp_path):
    cache_dir = tmp_path / "data" / "raw" / "mit_pages"
    manifest_path = tmp_path / "data" / "MANIFEST.csv"

    monkeypatch.setattr(scraper, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", cache_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)

    client = scraper.EthicalMITScraper()
    monkeypatch.setattr(client, "wait_before_request", lambda *a, **kw: None)

    def fake_get(url, timeout, **kwargs):
        if url == "https://ocw.mit.edu/robots.txt":
            return FakeResponse(
                text="User-agent: *\nDisallow: /private\n",
                status_code=200,
                url=url,
            )
        if url == "https://ocw.mit.edu/public":
            return FakeResponse(
                text="",
                status_code=302,
                url=url,
                headers={"Location": "https://ocw.mit.edu/private/secret"},
            )
        raise AssertionError(f"Should not fetch disallowed redirect target: {url}")

    monkeypatch.setattr(client.session, "get", fake_get)

    result = client.download_course({
        "course_id": "redirect-course",
        "course_title": "Redirect Course",
        "source_url": "https://ocw.mit.edu/public",
    })

    assert result is None
    assert not (cache_dir / "redirect-course.html").exists()


def test_load_courses_rejects_duplicates_and_invalid_urls(monkeypatch, tmp_path):
    registry = tmp_path / "course_sources.csv"
    registry.write_text(
        "course_id,course_title,source_url\n"
        "6.006,Algo,https://ocw.mit.edu/a\n"
        "6.006,Algo Dup,https://ocw.mit.edu/b\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(scraper, "COURSE_REGISTRY", registry)

    client = scraper.EthicalMITScraper()
    with pytest.raises(ValueError, match="Duplicate course_id"):
        client.load_courses()

    registry.write_text(
        "course_id,course_title,source_url\n"
        "6.006,Algo,ftp://ocw.mit.edu/a\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid source_url"):
        client.load_courses()


def test_snapshot_robots_writes_file_and_log(monkeypatch, tmp_path):
    registry = tmp_path / "data" / "course_sources.csv"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(
        "course_id,course_title,source_url\n"
        "6.006,Algo,https://ocw.mit.edu/courses/6-006/pages/readings/\n"
        "6.003,Signals,https://live.ocw.mit.edu/courses/6-003/pages/readings/\n"
        "6.046j,Algo2,https://ocw.mit.edu/courses/6-046j/pages/readings/\n",
        encoding="utf-8",
    )

    raw_dir = tmp_path / "data" / "raw" / "mit_pages"
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = tmp_path / "data" / "MANIFEST.csv"
    robots_dir = tmp_path / "data" / "raw" / "robots"
    robots_log = robots_dir / "ROBOTS_LOG.csv"

    monkeypatch.setattr(scraper, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(scraper, "COURSE_REGISTRY", registry)
    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", raw_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(scraper, "ROBOTS_DIR", robots_dir)
    monkeypatch.setattr(scraper, "ROBOTS_LOG_PATH", robots_log)

    client = scraper.EthicalMITScraper()
    monkeypatch.setattr(client, "wait_before_request", lambda *a, **kw: None)

    manifest_rows = []
    for cid, title, url in [
        ("6.006", "Algo", "https://ocw.mit.edu/courses/6-006/pages/readings/"),
        ("6.003", "Signals", "https://live.ocw.mit.edu/courses/6-003/pages/readings/"),
        ("6.046j", "Algo2", "https://ocw.mit.edu/courses/6-046j/pages/readings/"),
    ]:
        html_file = raw_dir / f"{cid}.html"
        html_file.write_text("<html>cached</html>", encoding="utf-8")
        manifest_rows.append({
            "course_id": cid,
            "course_title": title,
            "source_url": url,
            "final_url": url,
            "retrieved_at_utc": "2026-11-26T00:00:00+00:00",
            "local_path": f"data/raw/mit_pages/{cid}.html",
            "sha256": hashlib.sha256(html_file.read_bytes()).hexdigest(),
            "row_count": "0",
            "http_status": "200",
            "notes": "",
        })

    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(manifest_rows)

    fetched_urls = []

    def fake_get(url, timeout, **kwargs):
        fetched_urls.append(url)
        return FakeResponse(
            text=f"User-agent: *\nDisallow: /private\n# {url}\n",
            status_code=200,
            url=url,
        )

    monkeypatch.setattr(client.session, "get", fake_get)

    client.snapshot_robots()

    assert fetched_urls == [
        "https://ocw.mit.edu/robots.txt",
        "https://live.ocw.mit.edu/robots.txt",
    ]

    ocw_txt = robots_dir / "ocw.mit.edu.txt"
    live_txt = robots_dir / "live.ocw.mit.edu.txt"
    assert ocw_txt.exists()
    assert live_txt.exists()
    assert "Disallow: /private" in ocw_txt.read_text(encoding="utf-8")

    assert robots_log.exists()
    with robots_log.open("r", encoding="utf-8", newline="") as file:
        log_rows = list(csv.DictReader(file))

    assert len(log_rows) == 2
    assert [row["host"] for row in log_rows] == ["ocw.mit.edu", "live.ocw.mit.edu"]
    assert log_rows[0]["robots_url"] == "https://ocw.mit.edu/robots.txt"
    assert log_rows[0]["http_status"] == "200"
    assert log_rows[0]["retrieved_at_utc"] != ""
    assert log_rows[0]["sha256"] == hashlib.sha256(ocw_txt.read_bytes()).hexdigest()


def test_load_manifest_normalizes_backslashes_to_posix(monkeypatch, tmp_path):
    manifest_path = tmp_path / "MANIFEST.csv"
    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerow({
            "course_id": "6.006",
            "course_title": "Algo",
            "source_url": "https://ocw.mit.edu/a",
            "final_url": "https://ocw.mit.edu/a",
            "retrieved_at_utc": "",
            "local_path": r"data\raw\mit_pages\6.006.html",
            "sha256": "abc",
            "row_count": "1",
            "http_status": "200",
            "notes": "",
        })

    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)
    client = scraper.EthicalMITScraper()
    records = client.load_manifest()

    assert len(records) == 1
    assert "\\" not in records[0]["local_path"]
    assert records[0]["local_path"] == "data/raw/mit_pages/6.006.html"


# ---------------------------------------------------------------------------
# Regression tests: cached runs, offline mode, robots.txt original bytes
# ---------------------------------------------------------------------------

COURSES = [
    ("6.006", "Algo", "https://ocw.mit.edu/courses/6-006/pages/readings/"),
    ("6.003", "Signals", "https://live.ocw.mit.edu/courses/6-003/pages/readings/"),
]


def _project(monkeypatch, tmp_path, cached_ids):
    """Temporary project with a registry, MANIFEST and selected cached pages."""
    data = tmp_path / "data"
    raw_dir = data / "raw" / "mit_pages"
    robots_dir = data / "raw" / "robots"
    raw_dir.mkdir(parents=True)
    registry = data / "course_sources.csv"
    manifest_path = data / "MANIFEST.csv"

    with registry.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["course_id", "course_title", "source_url"])
        writer.writerows(COURSES)

    rows = []
    for cid, title, url in COURSES:
        if cid not in cached_ids:
            continue
        html_file = raw_dir / f"{cid}.html"
        html_file.write_bytes(b"<html>cached</html>")
        rows.append({
            "course_id": cid, "course_title": title, "source_url": url,
            "final_url": url, "retrieved_at_utc": "",
            "local_path": f"data/raw/mit_pages/{cid}.html",
            "sha256": hashlib.sha256(html_file.read_bytes()).hexdigest(),
            "row_count": "0", "http_status": "200", "notes": "",
        })
    with manifest_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=scraper.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    monkeypatch.setattr(scraper, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(scraper, "COURSE_REGISTRY", registry)
    monkeypatch.setattr(scraper, "RAW_PAGES_DIR", raw_dir)
    monkeypatch.setattr(scraper, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(scraper, "ROBOTS_DIR", robots_dir)
    monkeypatch.setattr(scraper, "ROBOTS_LOG_PATH", robots_dir / "ROBOTS_LOG.csv")
    return raw_dir, robots_dir


def _no_network(*args, **kwargs):
    raise AssertionError(f"Unexpected network request: {args} {kwargs}")


def test_online_run_with_all_pages_cached_makes_no_requests(monkeypatch, tmp_path):
    _, robots_dir = _project(monkeypatch, tmp_path, {"6.006", "6.003"})
    client = scraper.EthicalMITScraper()
    monkeypatch.setattr(client.session, "get", _no_network)

    summary = client.run()

    assert summary == {"courses": 2, "successful": 2, "failed": 0}
    assert not robots_dir.exists()


def test_online_run_fetches_robots_once_only_for_hosts_needing_download(monkeypatch, tmp_path):
    raw_dir, robots_dir = _project(monkeypatch, tmp_path, {"6.006"})
    client = scraper.EthicalMITScraper()
    monkeypatch.setattr(client, "wait_before_request", lambda *a, **kw: None)
    fetched = []

    def fake_get(url, timeout, **kwargs):
        fetched.append(url)
        if url.endswith("/robots.txt"):
            return FakeResponse(text="User-agent: *\nAllow: /\n", url=url)
        return FakeResponse(text="<html>new page</html>", url=url)

    monkeypatch.setattr(client.session, "get", fake_get)
    summary = client.run()

    # ocw.mit.edu (cached course) is not contacted; live.ocw.mit.edu robots.txt
    # is fetched once and reused for the permission check.
    assert fetched == [
        "https://live.ocw.mit.edu/robots.txt",
        "https://live.ocw.mit.edu/courses/6-003/pages/readings/",
    ]
    assert summary["failed"] == 0
    assert (raw_dir / "6.003.html").exists()
    assert sorted(p.name for p in robots_dir.iterdir()) == [
        "ROBOTS_LOG.csv", "live.ocw.mit.edu.txt",
    ]


def test_offline_run_verifies_cache_without_network(monkeypatch, tmp_path):
    _, robots_dir = _project(monkeypatch, tmp_path, {"6.006", "6.003"})
    client = scraper.EthicalMITScraper(offline=True)
    monkeypatch.setattr(client.session, "get", _no_network)
    monkeypatch.setattr(scraper.requests, "get", _no_network)

    summary = client.run()

    assert summary == {"courses": 2, "successful": 2, "failed": 0}
    assert not robots_dir.exists()


def test_offline_run_reports_missing_page_instead_of_downloading(monkeypatch, tmp_path, capsys):
    raw_dir, _ = _project(monkeypatch, tmp_path, {"6.006"})
    client = scraper.EthicalMITScraper(offline=True)
    monkeypatch.setattr(client.session, "get", _no_network)

    summary = client.run()

    assert summary["failed"] == 1
    assert not (raw_dir / "6.003.html").exists()
    assert "[OFFLINE MISSING] 6.003" in capsys.readouterr().out


def test_offline_mode_refuses_every_network_entry_point(monkeypatch, tmp_path):
    _project(monkeypatch, tmp_path, set())
    client = scraper.EthicalMITScraper(offline=True)
    monkeypatch.setattr(client.session, "get", _no_network)

    with pytest.raises(scraper.OfflineModeError):
        client.get_robots_parser("https://ocw.mit.edu/x")
    with pytest.raises(scraper.OfflineModeError):
        client.is_allowed("https://ocw.mit.edu/x")
    with pytest.raises(scraper.OfflineModeError):
        client.snapshot_robots()


def test_main_offline_flag_exits_nonzero_when_cache_incomplete(monkeypatch, tmp_path):
    _project(monkeypatch, tmp_path, {"6.006"})
    monkeypatch.setattr(scraper.requests.Session, "get", _no_network)

    with pytest.raises(SystemExit) as exit_info:
        scraper.main(["--offline"])
    assert exit_info.value.code == 1


def test_main_offline_flag_succeeds_with_complete_cache(monkeypatch, tmp_path):
    _project(monkeypatch, tmp_path, {"6.006", "6.003"})
    monkeypatch.setattr(scraper.requests.Session, "get", _no_network)

    scraper.main(["--offline"])  # must not raise


ROBOTS_VARIANTS = {
    "lf": b"User-Agent: *\nDisallow: /private\n# caf\xc3\xa9\n",
    "crlf": b"User-Agent: *\r\nDisallow: /private\r\n# caf\xc3\xa9\r\n",
    "cr": b"User-Agent: *\rDisallow: /private\r# caf\xc3\xa9\r",
    "mixed_no_trailing_newline": b"User-Agent: *\r\nDisallow: /private\n# caf\xc3\xa9",
}


@pytest.mark.parametrize("variant", sorted(ROBOTS_VARIANTS))
def test_robots_snapshot_preserves_original_bytes_and_hash(monkeypatch, tmp_path, variant):
    raw = ROBOTS_VARIANTS[variant]
    _, robots_dir = _project(monkeypatch, tmp_path, set())
    client = scraper.EthicalMITScraper()
    monkeypatch.setattr(client, "wait_before_request", lambda *a, **kw: None)
    monkeypatch.setattr(
        client.session, "get",
        lambda url, timeout, **kw: FakeResponse(content=raw, url=url),
    )

    client.snapshot_robots()

    saved = (robots_dir / "ocw.mit.edu.txt").read_bytes()
    assert saved == raw
    with (robots_dir / "ROBOTS_LOG.csv").open(encoding="utf-8", newline="") as file:
        logged = {row["host"]: row["sha256"] for row in csv.DictReader(file)}
    assert logged["ocw.mit.edu"] == hashlib.sha256(raw).hexdigest()

    # Rules from the snapshot are reused (no second fetch) and do not depend
    # on line endings.
    monkeypatch.setattr(client.session, "get", _no_network)
    assert client.is_allowed("https://ocw.mit.edu/public")
    assert not client.is_allowed("https://ocw.mit.edu/private/page")


def test_original_hash_differs_per_line_ending_but_rules_match():
    hashes = {name: scraper.original_sha256(raw) for name, raw in ROBOTS_VARIANTS.items()}
    assert len(set(hashes.values())) == len(ROBOTS_VARIANTS)

    for name, raw in ROBOTS_VARIANTS.items():
        assert hashes[name] == hashlib.sha256(raw).hexdigest()
        assert scraper.robots_rule_lines(raw) == [
            "User-Agent: *", "Disallow: /private", "# café",
        ]


def test_committed_robots_snapshots_match_documented_hashes():
    """The committed LF files hash to bc1495...; the 8230d8... value in
    ROBOTS_LOG.csv is the CRLF form produced by the old text-mode write."""
    robots_dir = scraper.PROJECT_ROOT / "data" / "raw" / "robots"
    for host in ("ocw.mit.edu", "www.ocw.mit.edu", "live.ocw.mit.edu"):
        raw = (robots_dir / f"{host}.txt").read_bytes()
        assert scraper.original_sha256(raw) == (
            "bc14953e303dd365bbcf48ed7a552baeb0bf6d03f3c426db7310e649d137a9f6"
        )
        assert scraper.original_sha256(raw.replace(b"\n", b"\r\n")) == (
            "8230d86efa67e974355757980c050b85e584c4d3208381eeffb33f3792dde195"
        )
