import argparse
import csv
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

from src.settings import load_config

_CFG = load_config()


PROJECT_ROOT = Path(__file__).resolve().parents[2]

COURSE_REGISTRY = PROJECT_ROOT / "data" / "course_sources.csv"
RAW_PAGES_DIR = PROJECT_ROOT / "data" / "raw" / "mit_pages"
ROBOTS_DIR = PROJECT_ROOT / "data" / "raw" / "robots"
ROBOTS_LOG_PATH = ROBOTS_DIR / "ROBOTS_LOG.csv"
MANIFEST_PATH = PROJECT_ROOT / "data" / "MANIFEST.csv"

USER_AGENT = _CFG["scraper"]["user_agent"]

REQUEST_DELAY_SECONDS = float(_CFG["scraper"]["delay_seconds"])
TIMEOUT_SECONDS = _CFG["api"]["timeout_seconds"]
MAX_REDIRECTS = 10

MANIFEST_FIELDS = [
    "course_id",
    "course_title",
    "source_url",
    "final_url",
    "retrieved_at_utc",
    "local_path",
    "sha256",
    "row_count",
    "http_status",
    "notes",
]

ROBOTS_LOG_FIELDS = [
    "host",
    "robots_url",
    "retrieved_at_utc",
    "http_status",
    "sha256",
]


class OfflineModeError(RuntimeError):
    """Raised when offline mode would otherwise make a network request."""


def original_sha256(raw_bytes):
    """SHA-256 of the exact bytes received from the server (no decoding,
    no line-ending normalization). This is the provenance hash."""
    return hashlib.sha256(raw_bytes).hexdigest()


def robots_rule_lines(raw_bytes):
    """Normalized text view of robots.txt used only for rule parsing.

    robots.txt is UTF-8 (RFC 9309). str.splitlines() treats CRLF, LF and CR
    the same way, so the parsed rules do not depend on line endings. This
    view is never hashed or written to disk.
    """
    return raw_bytes.decode("utf-8", errors="replace").splitlines()


def build_robots_parser(robots_url, status_code, raw_bytes):
    """Build a RobotFileParser from one robots.txt response.

    404 means no published rules. Any other 4xx/5xx returns None so the
    caller fails closed.
    """
    parser = RobotFileParser()
    parser.set_url(robots_url)

    if status_code == 404:
        parser.parse([])
    elif 200 <= status_code < 300:
        parser.parse(robots_rule_lines(raw_bytes))
    else:
        return None

    return parser


class EthicalMITScraper:
    """Download and cache MIT OCW reading-list pages responsibly.

    offline=True never touches the network: cached pages are verified against
    data/MANIFEST.csv, robots.txt is not fetched, and uncached pages are
    reported as missing instead of being downloaded.
    """

    def __init__(self, offline=False):
        self.offline = offline
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

        self.last_request_time = None

        self.robots_cache = {}

        RAW_PAGES_DIR.mkdir(parents=True, exist_ok=True)
        MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)

    def _require_online(self, action):
        """Guard every network entry point."""
        if self.offline:
            raise OfflineModeError(
                f"Offline mode: refusing network request ({action})"
            )

    def wait_before_request(self, host=None, delay_seconds=None):
        """Enforce a global minimum delay and optional crawl-delay."""
        required_delay = REQUEST_DELAY_SECONDS

        if delay_seconds is not None:
            required_delay = max(
                required_delay,
                float(delay_seconds),
            )

        previous_time = self.last_request_time

        if previous_time is not None:
            elapsed = time.monotonic() - previous_time
            remaining = required_delay - elapsed

            if remaining > 0:
                time.sleep(remaining)

        self.last_request_time = time.monotonic()


    def get_robots_parser(self, url):
        """Retrieve and cache robots.txt rules for a (scheme, hostname)."""
        parsed_url = urlparse(url)
        scheme = parsed_url.scheme.lower()
        host = parsed_url.netloc
        cache_key = (scheme, host.lower())

        if cache_key in self.robots_cache:
            return self.robots_cache[cache_key]

        robots_url = f"{scheme}://{host}/robots.txt"

        self._require_online(robots_url)
        self.wait_before_request(host)

        try:
            response = self.session.get(
                robots_url,
                timeout=TIMEOUT_SECONDS,
            )
        finally:
            self.last_request_time = time.monotonic()

        parser = build_robots_parser(
            robots_url,
            response.status_code,
            response.content,
        )

        if parser is None:
            response.raise_for_status()
            raise requests.HTTPError(
                f"Unexpected robots.txt status {response.status_code}"
            )

        self.robots_cache[cache_key] = parser

        return parser

    def is_allowed(self, url):
        """Check whether robots.txt permits this URL."""
        parser = self.get_robots_parser(url)
        return parser.can_fetch(USER_AGENT, url)

    def get_crawl_delay(self, url):
        """Return the published crawl-delay, if one exists."""
        parser = self.get_robots_parser(url)
        delay = parser.crawl_delay(USER_AGENT)

        if delay is None:
            delay = parser.crawl_delay("*")

        return delay


    def load_courses(self):
        """Read and validate the course registry."""
        with COURSE_REGISTRY.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as file:
            courses = list(csv.DictReader(file))

        seen_ids = set()
        seen_urls = set()

        for index, course in enumerate(courses, start=1):
            course_id = (course.get("course_id") or "").strip()
            source_url = (course.get("source_url") or "").strip()

            if not course_id:
                raise ValueError(f"Row {index}: course_id is empty.")

            if course_id in seen_ids:
                raise ValueError(f"Duplicate course_id in registry: {course_id}")

            parsed = urlparse(source_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(
                    f"Invalid source_url for {course_id}: {source_url!r}"
                )

            if source_url in seen_urls:
                raise ValueError(f"Duplicate source_url in registry: {source_url}")

            seen_ids.add(course_id)
            seen_urls.add(source_url)

        return courses


    def load_manifest(self):
        """Read existing manifest records and normalize local_path separators."""
        if not MANIFEST_PATH.exists():
            return []

        with MANIFEST_PATH.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as file:
            records = list(csv.DictReader(file))

        for record in records:
            if record.get("local_path"):
                record["local_path"] = record["local_path"].replace("\\", "/")

        return records

    def get_manifest_record(self, course_id):
        """Find the manifest record for one course."""
        for record in self.load_manifest():
            if record["course_id"] == course_id:
                return record

        return None

    def save_manifest_record(self, record):
        """Add or update one course record in the manifest."""
        records = [
            item
            for item in self.load_manifest()
            if item["course_id"] != record["course_id"]
        ]
        records.append(record)

        with MANIFEST_PATH.open(
            "w",
            encoding="utf-8",
            newline="",
        ) as file:
            writer = csv.DictWriter(file, fieldnames=MANIFEST_FIELDS)
            writer.writeheader()
            writer.writerows(records)


    def validate_cached_page(self, course_id, cache_path, source_url=None):
        """Verify cached HTML against its manifest SHA-256 and source_url."""
        record = self.get_manifest_record(course_id)

        if record is None:
            print(
                f"[CACHE ERROR] {course_id}: "
                "no manifest record; refusing unverified cache"
            )
            return False

        if source_url is not None:
            recorded_url = record.get("source_url", "").strip()
            if recorded_url != source_url.strip():
                print(
                    f"[CACHE ERROR] {course_id}: "
                    "source_url mismatch; refusing stale cache"
                )
                return False

        expected_hash = record.get("sha256", "").strip()

        if not expected_hash:
            print(
                f"[CACHE ERROR] {course_id}: "
                "manifest SHA-256 is missing"
            )
            return False

        actual_hash = hashlib.sha256(cache_path.read_bytes()).hexdigest()

        if actual_hash != expected_hash:
            print(
                f"[CACHE ERROR] {course_id}: "
                "SHA-256 mismatch; cached file may have changed"
            )
            return False

        print(f"[CACHE VERIFIED] {course_id}: SHA-256 matches")

        return True


    def _fetch_with_robots(self, start_url):
        """Fetch a URL while validating robots.txt and rate limits on every hop."""
        current_url = start_url

        for _ in range(MAX_REDIRECTS + 1):
            parser = self.get_robots_parser(current_url)

            if not parser.can_fetch(USER_AGENT, current_url):
                print(f"[BLOCKED] Robots.txt disallows {current_url}")
                return None

            crawl_delay = self.get_crawl_delay(current_url)
            host = urlparse(current_url).netloc

            self.wait_before_request(host, delay_seconds=crawl_delay)

            try:
                response = self.session.get(
                    current_url,
                    timeout=TIMEOUT_SECONDS,
                    allow_redirects=False,
                )
            finally:
                self.last_request_time = time.monotonic()

            if (
                300 <= response.status_code < 400
                and response.headers.get("Location")
            ):
                current_url = urljoin(
                    current_url,
                    response.headers["Location"],
                )
                continue

            response.raise_for_status()
            return response

        raise requests.TooManyRedirects(
            f"Exceeded {MAX_REDIRECTS} redirects for {start_url}"
        )

    def download_course(self, course):
        """Use a verified cached page or download it responsibly."""
        course_id = course["course_id"]
        source_url = course["source_url"]

        cache_path = RAW_PAGES_DIR / f"{course_id}.html"
        if not cache_path.resolve().is_relative_to(RAW_PAGES_DIR.resolve()):
            raise ValueError(f"Unsafe course_id path: {course_id!r}")

        if cache_path.exists():
            if self.validate_cached_page(
                course_id,
                cache_path,
                source_url=source_url,
            ):
                return cache_path

            return None

        if self.offline:
            print(
                f"[OFFLINE MISSING] {course_id}: no cached page; "
                "run the online scraper to download it"
            )
            return None

        print(f"[CHECK] {course_id}: checking robots.txt")

        try:
            response = self._fetch_with_robots(source_url)
            if response is None:
                return None

            content = response.content
            cache_path.write_bytes(content)

            try:
                local_path = cache_path.relative_to(PROJECT_ROOT).as_posix()
            except ValueError:
                local_path = cache_path.name

            record = {
                "course_id": course_id,
                "course_title": course["course_title"],
                "source_url": source_url,
                "final_url": response.url or source_url,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "local_path": local_path,
                "sha256": hashlib.sha256(content).hexdigest(),
                "row_count": 0,
                "http_status": response.status_code,
                "notes": "Raw HTML snapshot; not yet parsed",
            }

            self.save_manifest_record(record)
            print(f"[SAVED] {course_id}: {len(content)} bytes")

            return cache_path

        except requests.RequestException as error:
            print(f"[ERROR] {course_id}: {error}")
            return None

        except OSError as error:
            print(f"[FILE ERROR] {course_id}: {error}")
            return None


    def snapshot_robots(self, courses=None):
        """Fetch and log robots.txt for each distinct host.

        By default covers every host in course_sources.csv; pass `courses`
        to limit it to the hosts that are about to be fetched.

        The file on disk and the logged sha256 are the exact response bytes.
        The same bytes seed the robots cache, so a download in this run is
        checked against the snapshot that was logged, without a second fetch.
        """
        self._require_online("robots.txt snapshot")

        if courses is None:
            courses = self.load_courses()
        hosts = {}

        for course in courses:
            parsed = urlparse(course["source_url"])
            host = parsed.netloc.lower()
            if host not in hosts:
                hosts[host] = f"{parsed.scheme.lower()}://{host}/robots.txt"

        ROBOTS_DIR.mkdir(parents=True, exist_ok=True)
        write_header = not ROBOTS_LOG_PATH.exists() or ROBOTS_LOG_PATH.stat().st_size == 0

        saved = []

        for host, robots_url in hosts.items():
            self.wait_before_request(host)

            try:
                response = self.session.get(
                    robots_url,
                    timeout=TIMEOUT_SECONDS,
                )
            except requests.RequestException as error:
                print(f"[ROBOTS ERROR] {host}: {error}")
                continue
            finally:
                self.last_request_time = time.monotonic()

            raw_bytes = response.content
            file_hash = original_sha256(raw_bytes)

            robots_file = ROBOTS_DIR / f"{host}.txt"
            # Binary write: no newline translation on any platform.
            robots_file.write_bytes(raw_bytes)

            if original_sha256(robots_file.read_bytes()) != file_hash:
                raise OSError(f"robots.txt snapshot changed on write: {robots_file}")

            parser = build_robots_parser(
                robots_url,
                response.status_code,
                raw_bytes,
            )
            if parser is not None:
                scheme = urlparse(robots_url).scheme.lower()
                self.robots_cache[(scheme, host)] = parser

            log_row = {
                "host": host,
                "robots_url": robots_url,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "http_status": response.status_code,
                "sha256": file_hash,
            }

            with ROBOTS_LOG_PATH.open(
                "a",
                encoding="utf-8",
                newline="",
            ) as file:
                writer = csv.DictWriter(file, fieldnames=ROBOTS_LOG_FIELDS)
                if write_header:
                    writer.writeheader()
                    write_header = False
                writer.writerow(log_row)

            saved.append(log_row)
            print(f"[ROBOTS SAVED] {host} (HTTP {response.status_code})")

        return saved


    def courses_needing_download(self, courses):
        """Courses whose page is not cached yet."""
        return [
            course
            for course in courses
            if not (RAW_PAGES_DIR / f"{course['course_id']}.html").exists()
        ]

    def run(self):
        """Process all registered courses and report failures."""
        courses = self.load_courses()
        print(f"Courses in registry: {len(courses)}")

        pending = self.courses_needing_download(courses)

        if self.offline:
            print("[OFFLINE] Verifying cached pages only; no network requests")
        elif pending:
            self.snapshot_robots(pending)
        else:
            print(
                "[ROBOTS SKIPPED] All pages are cached; "
                "nothing to download, so robots.txt is not fetched"
            )

        successful = 0
        failed = 0

        for course in courses:
            result = self.download_course(course)
            if result is None:
                failed += 1
            else:
                successful += 1

        print("\n" + "=" * 40)
        print("SCRAPING SUMMARY")
        print("=" * 40)
        print(f"Courses registered: {len(courses)}")
        print(f"Successful: {successful}")
        print(f"Failed or blocked: {failed}")

        if failed:
            print(
                "\nScraping completed with errors. "
                "Review the messages above."
            )
        else:
            print("\nAll registered courses processed successfully.")

        return {"courses": len(courses), "successful": successful, "failed": failed}


def main(argv=None):
    arg_parser = argparse.ArgumentParser(
        description="MIT OCW reading-page scraper",
    )
    arg_parser.add_argument(
        "--offline",
        action="store_true",
        help="Verify cached pages only; never make network requests",
    )
    args = arg_parser.parse_args(argv)

    scraper = EthicalMITScraper(offline=args.offline)
    summary = scraper.run()

    if args.offline and summary["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
