# Schedule and retry plan

The pipeline runs offline from the saved raw snapshots in `data/raw/`, so a scheduled run needs no network.
One command (from the project root, with the virtual environment active):

```
python -m src.pipeline
```

Exit code 0 means every stage ran and the validation checks passed. The run writes `logs/pipeline.log` (UTC timestamps).

## Frequency

| Run | When | Why |
|---|---|---|
| Offline rebuild | weekly, Sunday 03:00 UTC | re-creates final tables, validation report and figures from the stored raw data |
| Fresh collection (online) | once per term, manually | the course reading lists and API records change rarely; new snapshots are saved with dates and added to `MANIFEST.csv` |

## Windows (Task Scheduler)

```
schtasks /Create /TN "LibraryBookPipeline" /SC WEEKLY /D SUN /ST 05:00 ^
  /TR "cmd /c cd /d C:\Users\DEL\Documents\library-book-metadata-dataset && .venv\Scripts\python.exe -m src.pipeline"
```

Task Scheduler uses the local time of the machine; 05:00 in Cairo (UTC+2) is 03:00 UTC.

## Linux / macOS (cron)

```
0 3 * * 0  cd /path/to/library-book-metadata-dataset && .venv/bin/python -m src.pipeline >> logs/cron.out 2>&1
```

## Retry plan

1. **Network calls (online collection only).** Each uncached API request uses a 30-second timeout and up to 3 attempts. Exponential backoff waits 2 and 4 seconds between retries, in addition to the 1-second delay before each attempt. Numeric `Retry-After` response headers are respected. Retriable HTTP statuses include 408, 429 and selected 5xx responses.

2. **Failed stage.** `src/pipeline.py` stops at the first failing stage, logs `FAILED <stage>` and exits with a non-zero status. The scheduled task runs weekly but does not currently configure automatic retries. If a run fails, inspect `logs/pipeline.log`, fix the cause and rerun manually.

3. **Cache behavior.** Previously saved cacheable responses are reused after their SHA256 hashes are verified. Failed requests may be retried; cached successful responses are not downloaded again.

4. **Raw data changed.** The first step compares every raw file with its SHA256 in `data/raw/MANIFEST.csv`. If a file differs, the run stops with `raw data does not match MANIFEST.csv`. Raw files must not be modified; restore them from a trusted original snapshot or backup.
## Monitoring

After each run check that `logs/pipeline.log` ends with `pipeline finished OK` and that `reports/validation_report.md` shows no failed check.