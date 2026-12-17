# Technical documentation: `caiso_lmp`

This document explains how the project works and how to debug it, from setup through a multi-day cluster run to
the final output files. It is written so that a person or an AI assistant with no prior context can find the part
of the system responsible for any behavior, confirm what went wrong, and fix it.

*Last updated 2026-12-17. Companion documents:*
- `README.md`: usage
- `reports/CAISO day ahead LMP pipeline.md`: sourced research on the data sources

---

## Contents

1. [How to use this document](#1-how-to-use-this-document)
2. [System overview](#2-system-overview)
3. [Repository layout](#3-repository-layout)
4. [Run-time data layout](#4-run-time-data-layout)
5. [Execution lifecycle, end to end](#5-execution-lifecycle-end-to-end)
6. [Module reference](#6-module-reference)
7. [Configuration reference](#7-configuration-reference)
8. [SLURM integration](#8-slurm-integration)
9. [Data formats and schemas](#9-data-formats-and-schemas)
10. [Logs: where they are and how to read them](#10-logs-where-they-are-and-how-to-read-them)
11. [Troubleshooting catalogue](#11-troubleshooting-catalogue)
12. [Known issues found in code review](#12-known-issues-found-in-code-review)
13. [Recovery recipes](#13-recovery-recipes)
14. [Tests](#14-tests)
15. [Extending the project](#15-extending-the-project)

---

## 1. How to use this document

- **Something failed:** search for the exact error text in [section 11](#11-troubleshooting-catalogue). Every
  error the code raises or logs is listed with its cause, how to confirm it, and how to fix it.
- **Not sure where it failed:** start with the logs. [Section 10](#10-logs-where-they-are-and-how-to-read-them)
  says which file to open for each situation.
- **Changing behavior:** find the responsible module in [section 6](#6-module-reference) and the setting in
  [section 7](#7-configuration-reference).
- **Data looks wrong but nothing failed:** see [11.12](#1112-data-quality-signals-not-errors) and
  [section 12](#12-known-issues-found-in-code-review).

Conventions: paths like `data/...` are relative to the repository root, and `data/` is set by `project.data_dir`.
Commands assume the repository root as the working directory and an activated `.venv`; otherwise prefix them with
`uv run`.

---

## 2. System overview

**Goal.** Build a dataset for model training:
- **Hourly CAISO Day-Ahead Market (DAM) LMPs** for every in-scope pricing node, over configurable years (default
  2016–2025).
- **Load matched to each node:** actual and day-ahead forecast.
- **A node mapping file:** identity, type, area, load share, coordinates and active dates.

**Data sources.**

| Source | What | Code |
|---|---|---|
| CAISO Historical OASIS Data Downloader: S3 bucket `caiso-oasis-s3-prod-groupzips` (us-west-1, requester-pays) | One all-node DAM LMP zip per operating day, 2016 onward | `s3_bulk.py` |
| CAISO archive search page `https://oasis-bulk.caiso.com/prod/search` (public) | Which S3 file holds each day | `s3_bulk.py` |
| CAISO OASIS API `https://oasis.caiso.com/oasisapi/SingleZip` (public) | `PRC_LMP` (gap days / OASIS mode), `SLD_FCST` (load), Atlas reports (node reference) | `oasis.py` |
| CAISO price-map backend (public, undocumented) | Node coordinates | `pricemap.py` |

**Why S3:** OASIS keeps only about 39 months of DAM LMPs, so older years exist only in the archive.

**Two layers of stored data.**
- **Long data** (`data/long/`) is the source of truth: one row per hour × node (LMP) or hour × area (load), float64,
  written per day or month.
- **Wide files** (`data/output/wide/`) are derived from the long data: one row per hour, columns `<node>__<field>`,
  one file per year. They can be rebuilt at any time without downloading.

**Pipeline in one picture.**

```
 config.toml ─► caiso-lmp collect  (SLURM daily job, 08:00–18:00 ET)
                 │  seed units ─► for each pending unit (pricemap → atlas → load → lmp):
                 │      download (OASIS / S3) ─► raw/ ─► parse ─► validate ─► long/  ─► manifest: complete
                 │      failures: retry → pause → retry pass → next day's run → failed_permanent
                 ▼
               caiso-lmp build   (SLURM build job, any time)
                 build-nodes: long/lmp + long/atlas + long/pricemap ─► output/nodes/*
                 build-wide : long/lmp + long/load + output/nodes ─► output/wide/caiso_da_hourly_YYYY.parquet
```

---

## 3. Repository layout

```
lmp_data/
├── config/config.toml          all settings (section 7)
├── src/caiso_lmp/              the package (section 6)
│   ├── cli.py                  `caiso-lmp` command; sets thread limits before heavy imports
│   ├── config.py               TOML loading + pydantic validation
│   ├── storage.py              folder layout (Layout) + atomic writes
│   ├── timeutil.py             CAISO operating days, UTC keys, DST, HE labels
│   ├── window.py               run window, SLURM signals, memory guard (StopController)
│   ├── manifest.py             SQLite unit database (progress, statuses)
│   ├── oasis.py                OASIS client: pacing, retries, payload classification, query builders
│   ├── s3_bulk.py              archive listing (cached, outage-tolerant) + requester-pays download
│   ├── pricemap.py             price-map coordinates
│   ├── parse.py                zip → long polars frames
│   ├── validate.py             consistency checks
│   ├── collect.py              the collector loop (orchestrator)
│   ├── nodes.py                node registry + mapping files
│   ├── build_wide.py           yearly wide files
│   ├── logging_setup.py        log handlers + units.jsonl
│   ├── connectivity.py         reachability checks
│   └── sample.py               logic behind the two sample scripts
├── scripts/
│   ├── setup_cluster.sh        environment setup on the cluster (uv, or venv fallback) + tests
│   ├── sample_oasis.py         live sample without AWS
│   └── sample_s3.py            live sample with AWS
├── slurm/
│   ├── collect.sbatch          daily collector job (signal forwarding, self-resubmission)
│   ├── submit_collect.sh       first submission at the next window start
│   ├── build.sbatch            node + wide build job
│   └── check_env.sbatch        compute-node connectivity check
├── tests/                      pytest suite (section 14)
├── docs/                       documentation.md (this file)
├── reports/, research_notes/   sourced research
├── pyproject.toml, uv.lock     dependencies (Python >=3.12,<3.14; extra `aws` = boto3; dev group = pytest)
└── .gitignore                  excludes data/, sample_output/, logs/, .venv/, credentials
```

**Dependencies.**

| Package | Used for |
|---|---|
| `polars` | Parsing and transforms |
| `pyarrow` | Parquet/CSV writing for the wide files |
| `numpy` | Wide-array filling |
| `pydantic` | Config validation |
| `requests` | HTTP |
| `tenacity` | Retries |
| `psutil` | Memory guard |
| `boto3` (optional, `aws` extra) | S3 downloads |
| `pytest` (dev) | Tests |

---

## 4. Run-time data layout

Everything is created under `data/` (`project.data_dir`), except SLURM's own output in `logs/slurm/` at the repo
root.

| Path | Written by | Contents | Safe to delete? |
|---|---|---|---|
| `raw/lmp/YYYY/MM/YYYYMMDD_YYYYMMDD_DAM_LMP_GRP_N_N_v12_csv.zip` | `collect._do_lmp` | Daily all-node zip as downloaded | Yes, but re-collecting then costs an S3 transfer. Reused if present with the right size. |
| `raw/load/<ACTUAL or DAM>/SLD_FCST_<mr>_YYYY-MM.zip` | `_do_load` (if `keep_raw`) | Monthly load zip | Yes |
| `raw/atlas/<REPORT>/<REPORT>_YYYY-MM.zip` | `_do_atlas` (if `keep_raw`) | Atlas snapshot | Yes |
| `raw/pricemap/pricemap_YYYYMMDD.json` | `_do_pricemap` | Price-map JSON | Yes |
| `long/lmp/year=YYYY/month=MM/YYYY-MM-DD.parquet` | `_do_lmp` | One row per hour × node; all components | **No: source of truth** |
| `long/load/<ACTUAL or DAM>/YYYY-MM.parquet` | `_do_load` | One row per hour × TAC area | No |
| `long/atlas/<REPORT>/YYYY-MM.parquet` | `_do_atlas` | Raw Atlas rows as text + `snapshot_date` | No |
| `long/pricemap/pricemap.parquet` | `_do_pricemap` | node_id, lat, lon, type, area, coord_source | No |
| `output/nodes/nodes.{parquet,csv}` | `nodes.build_node_registry` | Node registry | Yes (rebuilt by `build-nodes`) |
| `output/nodes/node_load_map.{parquet,csv}`, `node_tac_map.parquet` | same | Effective-dated mappings | Yes (rebuilt) |
| `output/reports/node_scope.json` | same | Counts by membership and kind | Yes (rebuilt) |
| `output/wide/caiso_da_hourly_YYYY.parquet` (+`.csv`) | `build_wide.build_year` | The training files | Yes (rebuilt by `build-wide`) |
| `output/wide/caiso_da_hourly_YYYY_schema.json`, `_summary.json` | same | Column order; coverage and checks | Yes (rebuilt) |
| `state/manifest.sqlite` | `manifest.Manifest` | Every unit's status | **No.** Deleting it makes everything re-run (existing files are overwritten). |
| `state/s3_listing_DAM_LMP_YYYY.json` | `s3_bulk.BulkArchive` | Cached archive listing per year | Yes (re-fetched; keep them during a listing outage) |
| `logs/*.log`, `logs/units.jsonl` | `logging_setup` | Logs (section 10) | Yes |
| `*.tmp-<pid>` anywhere | atomic writes | Leftovers of an interrupted write | Yes; removed automatically at collector start |

**Space:** about 39 GB of raw zips for 2016–2025, plus the long Parquet data (estimated tens of GB), plus the wide
files (a few hundred MB per year at default scope). Plan for about 1 TB to be safe.

---

## 5. Execution lifecycle, end to end

### 5.1 Setup

1. Install the environment: `uv sync --extra aws`, or `scripts/setup_cluster.sh` on the cluster.
2. Check it works: `pytest` runs 19 offline tests.
3. Optionally run `scripts/sample_oasis.py`, a live check without AWS.
4. On the cluster, `sbatch slurm/check_env.sbatch` checks that compute nodes can reach CAISO and S3.
5. Configure AWS credentials (`aws configure`) if `lmp_source = "s3"`.

### 5.2 Collection: `caiso-lmp collect`

1. **Startup** (`cli.main`):
   - load and validate the config
   - set the thread limits
   - set up logging
   - create a `StopController` and install handlers for SIGTERM, SIGUSR1 and SIGINT
   - **outside the window, exit 3 immediately**
2. **Prepare** (`Collector.prepare`):
   - `Manifest.recover()`: units left `running` by a killed process go back to `pending`
   - `remove_stale_temp_files()` deletes `*.tmp-*` files
   - `Manifest.seed(build_seed(cfg))` inserts any missing units (idempotent)
   - if `lmp_source = "s3"`: `_init_archive()` loads the archive listing (falling back to the cache) and resets
     any day whose archive file was republished
3. **Main loop** (`Collector.run`): passes over unit kinds in the order **pricemap → atlas → load → lmp**. In each
   pass:
   - It takes the `todo()` units: `pending`, or `failed` with attempts < 3 × `max_unit_attempts`.
   - It skips units that already failed during this run.
   - It checks `should_stop()` before every unit: signal received, window ending, or memory over the guard.
   - It runs the unit (see 5.3).
   - **Circuit breaker:** after `circuit_breaker_failures` consecutive failures, it sleeps `pause` (default 600 s)
     and doubles it up to `circuit_breaker_pause_max_s` (default 3,600 s). A success resets the pause.
   - **Retry passes:** when a pass finds nothing new to attempt but some units failed this run, it sleeps and
     retries them. This happens up to 3 times per run.
4. **Finish:** log the status counts and up to 20 permanently failed units. Return **0** if every unit in the
   configured years is final (`complete`, `no_data` or `failed_permanent`), otherwise **3**.

### 5.3 Unit kinds

| kind | key | period | Source | Output | Count (2016–2025) |
|---|---|---|---|---|---|
| `pricemap` | `snapshot` | first day of range | price map | `long/pricemap/pricemap.parquet` | 1 |
| `atlas` | `<REPORT>:YYYY-MM` | first day of month | OASIS Atlas (`ATL_PNODE`, `ATL_APNODE`, `ATL_LDF`, `ATL_TAC_AREA_MAP`, `ATL_PNODE_MAP`) | `long/atlas/<REPORT>/YYYY-MM.parquet` | 600 |
| `load` | `<ACTUAL or DAM>:YYYY-MM` | whole month (≤31 days, the OASIS limit) | OASIS `SLD_FCST` | `long/load/<mr>/YYYY-MM.parquet` | 240 |
| `lmp` | `YYYY-MM-DD` | one operating day | S3 (or OASIS) | `long/lmp/year=/month=/day.parquet` | 3,653 |

At about 5 s per OASIS request, the atlas and load units take roughly 70 minutes. The time for LMP units is
dominated by parsing, at a few seconds per day.

### 5.4 Unit status state machine

```
             seed                    mark_running (attempts += 1)
 (new) ───────────► pending ─────────────────────────────► running
                      ▲  ▲                                   │
       recover() on   │  │ defer()  (listing unavailable;    │
       next start     │  │  attempts -= 1)                   │
       (if killed)    │  └───────────────────────────────────┤
                      │                                      ├─► complete          (success)
                      │                                      ├─► no_data           (OASIS error 1000)
                      │                                      ├─► failed_permanent  (RequestError; or attempts limit)
                      └────────── todo() retries ◄───────────┴─► failed            (retryable: parse/validation/network)
   reset_pending(): complete → pending when CAISO republishes an archive file (attempts reset to 0)
```

**Limits:**
- Validation and parse errors become `failed_permanent` at `max_unit_attempts` (default 8).
- Network and other errors become `failed_permanent` at 3 × `max_unit_attempts` (24).
- `RequestError` becomes `failed_permanent` immediately.

### 5.5 Exit codes

| Code | Meaning | What the SLURM wrapper does |
|---|---|---|
| 0 | Every unit in range is final | Prints "collection complete"; no resubmit |
| 3 | Work remains (window ended, signal, memory guard, retries pending, or started outside the window) | Resubmits with `--begin=<next window start>`, unless TERM arrived without USR1 (preemption or scancel) |
| 1 / other | Crash (uncaught exception) | No resubmit; see the `.out` file and the run log |
| 2 | Unknown CLI command | — |

### 5.6 Building outputs: `caiso-lmp build` (or `build-nodes`, `build-wide --year Y`)

1. **`build-nodes`** runs `nodes.build_node_registry`:
   - Scans the long LMP files for observed nodes, with first and last seen dates and hours present.
   - Unions the Atlas snapshots into effective-dated maps.
   - Joins coordinates and computes centroids for hubs and DLAPs.
   - Classifies each node's kind and applies the scope filter, recording a reason.
   - Assigns the column order.
   - Writes `nodes.*`, `node_load_map.*`, `node_tac_map.parquet` and `node_scope.json`.
2. **`build-wide`** runs `build_wide.build_year` for each year:
   - Preallocates hours × nodes arrays.
   - Fills prices one month at a time.
   - Fills load per node per day from TAC-area load.
   - Writes Parquet (one row group, no statistics or dictionary, zstd), plus CSV if configured, plus the
     `_schema.json` and `_summary.json` files.

Missing days are left empty and logged. A build can run at any time, including during collection.

---

## 6. Module reference

Each entry covers what the module is responsible for, its main functions, what it reads and writes, the
guarantees it provides (invariants), and how it fails.

### `cli.py`: the command-line entry point
- **Commands:** `init`, `collect`, `build-nodes`, `build-wide [--year Y ...]`, `build`, `status`, `next-start`,
  `check-connectivity`. Global option: `--config` (default: `$CAISO_LMP_CONFIG`, else `<repo>/config/config.toml`).
- **Startup order matters:** `_limit_threads()` sets `POLARS_MAX_THREADS`, `OMP_NUM_THREADS` and related variables
  **before** polars, pyarrow or numpy are imported. The value comes from `resources.max_threads`, else
  `SLURM_CPUS_PER_TASK`, else the process's CPU affinity. Polars ignores the variable if it was imported earlier.
- **`next-start`** prints the next window start in the **machine's local time** (`YYYY-MM-DDTHH:MM:SS`) for
  `sbatch --begin`. Its output is just that value, so it sets up no logging.
- **All other commands** set up logging (section 10) and create the `data/` folders.
- **Fails with:** config errors (11.2), and import errors when the environment is incomplete (11.1).

### `config.py`: settings
- **Main functions:** `load_config(path) -> Config`, plus pydantic models for each TOML section.
- **Validation:**
  - `2009 <= start_year <= end_year`
  - `timezone` must be a valid IANA name
  - `start` and `end` must parse as `HH:MM`
  - `scope = "list"` requires a non-empty `include_list`
  - `price_fields` must be a non-empty subset of `lmp, energy, congestion, loss, ghg`; it is reordered to that order
  - `load_fields` must be a subset of `load_actual, load_da_forecast`
  - `formats` must be non-empty
- **Path resolution:** `cfg.data_dir` resolves relative `data_dir` values against the repository root, which is the
  parent of `config/`.

### `storage.py`: layout and atomic writes
- **`Layout(root)`:** every path the program uses (section 4). `ensure()` creates the top-level folders.
- **Atomic writes:**
  - `atomic_write_bytes`, `write_parquet_atomic` and `commit_tmp` all write `<name>.tmp-<pid>`, fsync it,
    `os.replace` it into place, then fsync the directory.
  - **Invariant:** a final file is either the complete old version or the complete new one, never partial.
  - `remove_stale_temp_files(root)` deletes leftovers of interrupted writes.

### `timeutil.py`: CAISO time
- **The time model:** an operating day is a Pacific-time calendar day, and rows are keyed on the UTC hour start.
  `day_bounds_utc(day)` gives the UTC start and end; local midnight is 07:00Z under PDT and 08:00Z under PST.
- **Hour lists:** `hour_starts_utc(day)` returns 23, 24 or 25 UTC hour starts.
- **CAISO hour labels:** `caiso_hour_label(ts)` returns `(opr_date, OPR_HR)`. HE3 does not exist on the
  spring-forward day. On the fall-back day, the repeated 01:00 hour (`fold=1`) is labelled **25**.
- **Helpers:**
  - `month_periods()`: (first, last) day of each month
  - `oasis_dt()`: the `YYYYMMDDTHH:MM-0000` format OASIS expects
  - `utc_hour_id()`: the integer `YYYYMMDDHH` id

### `window.py`: when to stop
- **`window_bounds` / `in_window`:** handle same-day windows (e.g. 08:00–18:00), overnight windows (20:00–06:00) and
  24-hour windows (start == end). `in_window` subtracts `stop_margin_minutes` from the end. With `enabled = false`
  it is always True.
- **`next_window_start(now)`:** returns `now` if inside a usable window; otherwise the next start in the window's
  time zone.
- **`StopController`:**
  - `install_signal_handlers()` catches SIGTERM, SIGUSR1 and SIGINT; each one only sets a flag.
  - `should_stop()` is True when a signal arrived, the window is no longer usable, or RSS exceeds the memory guard.
    The guard is `memory_limit_fraction` × `SLURM_MEM_PER_NODE` (or `SLURM_MEM_PER_CPU × SLURM_CPUS_PER_TASK`),
    else `memory_limit_mb`.
  - `sleep(s)` is an interruptible sleep that checks every 30 s or so.
- **Invariant:** stopping never interrupts a unit; the current unit finishes first (latency limits in 12, K3).

### `manifest.py`: the progress database
- **Table:** `units(kind, key, period_start, period_end, status, attempts, source, last_error, rows, out_path,
  raw_path, remote_key, remote_size, remote_last_modified, stats JSON, updated_at)`, primary key `(kind, key)`.
- **SQLite settings:** `journal_mode=DELETE` and `synchronous=FULL`. **WAL is deliberately not used**, because WAL
  does not work on network filesystems. Every change runs in a `BEGIN IMMEDIATE` transaction.
- **API:**
  - `seed`: `INSERT OR IGNORE`
  - `recover`
  - `todo(kind, limit, start, end)`
  - `mark_running`: attempts += 1
  - `mark_done`
  - `mark_failed(..., max_unit_attempts, permanent)`: returns the new status
  - `defer`: back to pending, attempts -= 1
  - `reset_pending`: attempts reset to 0
  - `remaining(start, end)`, `counts()`, `failures()`, `completed_lmp_remote()`
- **Invariant:** a unit is `complete` only after its output file has been atomically committed.

### `oasis.py`: the OASIS client
- **`OasisClient.fetch(params)`:**
  - **Pacing:** `_pace()` enforces `oasis_min_interval_s` between requests.
  - **Retries:** tenacity retries `RetryableError` and the requests exceptions `ConnectionError`, `Timeout` and
    `ChunkedEncodingError`, with `wait_random_exponential(multiplier=backoff_multiplier_s, max=backoff_max_s)`, up
    to `max_attempts` attempts. Each retry is logged at WARNING ("Retrying ... in N seconds").
  - **Redirects:** followed automatically. All-node (`grp_type=ALL`) requests redirect to `GroupZip`.
  - **HTTP 429:** a `Retry-After` header is honored (up to 600 s).
- **`classify_payload(status, content)`** decides what every response means. **A 200 status does not mean success.**

  | Response | Result |
  |---|---|
  | HTTP 429 or 5xx | `RetryableError("HTTP …")` |
  | Other 4xx | `RequestError` |
  | Empty body | `RetryableError("empty response body")` |
  | HTML, or "Acceptable Use Policy" text | `RetryableError("rate limited (Acceptable Use Policy page)")` |
  | Not starting with `PK` | `RetryableError("response is not a zip: …")` |
  | Bad zip or CRC failure | `RetryableError("corrupt zip" / "zip CRC error in …")` |
  | Zip holding only XML | Parse `ERR_CODE`: **1000** → `NoDataError`; **1003, 1010, 1012, 1013, 1015** → `RetryableError`; any other code (e.g. 1004 range too long, 1017 too many nodes, 1001/1002 bad parameters) → `RequestError` |
  | Zip with CSV | Returned as bytes |
- **Query builders:**
  - `prc_lmp_all_nodes_params(day)`: one day only, the OASIS limit for ALL
  - `prc_lmp_nodes_params(first, last, nodes)`: 1–10 nodes, ≤31 days
  - `sld_fcst_params(first, last, market_run_id)`: ≤31 days; exactly 31 days was confirmed to work
  - `atlas_params(report, day)`, with `ATLAS_REPORTS` holding each report's extra parameters

### `s3_bulk.py`: the CAISO archive
- **`BulkArchive.load_listing(start_year, end_year)`:**
  - Loads each year's listing (`_load_year`).
  - Re-queries the search page when the cache file is missing, or when it is more than a day old for the two most
    recent years.
  - **If the page is down, it falls back to the cached file** (logs "Archive listing page unavailable … using the
    cached listing").
  - It never raises. Years that can't be loaded go into `failed_years`.
- **`ensure_year(year, min_interval_s)`:** retries a missing year at most once per `min_interval_s` (300 s in
  `collect.LISTING_RETRY_S`).
- **`parse_listing(items)`:**
  - Maps operating day → `BulkFile(day, key, size, last_modified, file_name)`.
  - **Only file names matching `YYYYMMDD_YYYYMMDD_…_v12_csv…` count** (see K4).
  - If a day has two files, the newest `lastModified` wins.
- **`download(f, dest)`:**
  - boto3 `download_file` with `RequestPayer=requester`, into a temp file.
  - Checks that the size matches the listing (`OSError("size mismatch …")`), then commits.
  - boto3 runs its own retries (standard mode, `max_attempts`).
- **The client** is created lazily. A missing boto3 raises `RuntimeError("boto3 is not installed; install the
  'aws' extra …")`.

### `pricemap.py`: coordinates
- **`fetch_pricemap(url)`:** a GET with a browser-like User-Agent; the response is validated by parsing it.
- **`parse_pricemap(data)`:**
  - Reads every layer `l[*].m[*]`: `n` → node_id, `c` → [lat, lon], `p` → GEN/LOAD, `a` → area.
  - Raises `ValueError("price map JSON contained no nodes…")` if the JSON is empty or its structure has changed.

### `parse.py`: zip to tables
- **`parse_lmp_zip(src)`:**
  - **Reading:** each inner CSV is read one at a time, keeping only `INTERVALSTARTTIME_GMT, INTERVALENDTIME_GMT,
    OPR_DT, OPR_HR, NODE, LMP_TYPE, GRP_TYPE, MW`. `MW` holds the price.
  - **Layouts:** handles both the all-node layout (one CSV per component) and the named-node layout (one CSV with
    every component).
  - **Duplicates:** exact duplicate rows are dropped and counted. Conflicting values for the same `(hour, node,
    component)` raise `ParseError`.
  - **Pivot:** components become columns: `LMP→lmp, MCE→energy, MCC→congestion, MCL→loss, MGHG→ghg`. A component
    whose file is missing becomes a null column and is reported in `components_present`.
  - **Output:** sorted by `(interval_start_utc, node)`, with the schema in 9.2.
- **`parse_load_zip(src)`:** `SLD_FCST` → `(interval_start_utc, …, market_run_id, tac_area, mw)`. Exact duplicates
  are dropped. Conflicting keys keep the smallest value, and the count is recorded in the stats (see K-list).
- **`parse_atlas_zip(src, snapshot)`:** all columns as text, plus a `snapshot_date` column.

### `validate.py`: consistency checks
- **`validate_lmp_day(df, day, components_present)` raises `ValidationError` when:**
  - there are no rows
  - rows belong to another operating date
  - rows fall outside the day's UTC bounds
  - the number of distinct hours is not 23, 24 or 25 as expected
  - an hour's `OPR_HR` label doesn't match the expected label
  - the LMP component is missing
  - more than 1% of rows have |LMP − (energy+congestion+loss+ghg)| > $0.001
- **Recorded but not fatal:**
  - `partial_nodes`: nodes with fewer hours than the day
  - `extreme_price_rows`: LMP below −$2,500 or above $5,000
  - `null_lmp_rows`
  - `all_zero_nodes`: external nodes priced at 0
  - `identity_max_abs_resid`
- **`validate_load_period(df, first, last, areas)`:**
  - Raises when there are no rows, or when `CA ISO-TAC` is missing.
  - Records the hours per whitelisted area, and `short_areas` (areas with fewer hours than expected).

### `collect.py`: the orchestrator
- **`build_seed(cfg)`:** the list of units (5.3).
- **`Collector`:** `prepare()`, then `run()` (5.2), then `_run_unit(u)`, which dispatches to `_do_<kind>` and turns
  exceptions into statuses:

  | Exception | Status | Counts toward the circuit breaker? |
  |---|---|---|
  | `ListingUnavailable` | `pending` via `defer()`, attempt not counted | Yes |
  | `NoDataError` | `no_data` (final) | No (counts as success) |
  | `RequestError` | `failed_permanent` | Yes |
  | `ValidationError`, `ParseError` | `failed`; `failed_permanent` at 8 attempts | Yes |
  | Anything else | `failed`; `failed_permanent` at 24 attempts | Yes |

- **`_do_lmp`:**
  - In S3 mode: make sure the year's listing is available (or defer the day). If the day is in the archive, reuse
    the raw zip when its size matches, otherwise download it.
  - If the day is not in the archive and `oasis_fallback` is on, fetch an OASIS GroupZip instead. If the fallback
    is off, raise `RequestError`.
  - Then parse, validate, write the long file, and delete the raw zip if `keep_raw = false`.
- **`write_polars_atomic(df, path)`:** writes Parquet with zstd compression, atomically.

### `nodes.py`: the node registry
- **`observed_nodes()`:** streams over every long LMP file in range to get `grp_type`, `first_seen_dam`,
  `last_seen_dam` and `hours_present` per node.
- **`build_maps()`:**
  - `node_load_map`: rows from `ATL_LDF` restricted to the configured DLAPs, giving node → DLAP → `load_area` with
    `ldf_pct` and effective dates. Each DLAP itself is added at 100% from 2009 to 2030.
  - `node_tac_map`: from `ATL_TAC_AREA_MAP`.
  - Both are unions of every monthly snapshot (see K1).
- **`build_node_registry()`:**
  - **Universe:** observed nodes ∪ `include_list` ∪ hubs ∪ DLAPs.
  - **Joins:** Atlas types and dates, the latest DLAP and TAC assignment, and price-map coordinates. Hubs and DLAPs
    without coordinates get a member centroid.
  - **`node_kind`** (first match wins): configured hub → `trading_hub`; configured DLAP → `dlap`; then the APnode
    type (TH, DPZ, SPZ, CPZ, AG, …); then `ALL_APNODES` → `apnode`; has a DLAP → `load_pnode`; price-map LOAD →
    `load_pnode`; price-map GEN → `gen_pnode`; has a TAC region → `gen_or_branch_pnode`; otherwise `pnode`.
  - **`membership`:** `caiso_dlap_load_factor`, `caiso_tac_region`, `configured_trading_hub`, `configured_dlap`, or
    `not_caiso_ba_member`.
  - **`in_wide`** depends on `scope`. The default `caiso_ba_plus_aggregates` takes members and aggregates that have
    at least one priced hour in range. `exclude` always removes a node.
  - **`demand_area`** is the node's latest DLAP's load area. Generator nodes and hubs get null.
  - **Column order:** hubs, then DLAPs, then the rest alphabetically (`wide_order`).

### `build_wide.py`: the wide files
- **`build_wide(cfg, days, out_stem, nodes=…, formats=…)`:**
  - **Allocation:** one `np.full((hours, nodes), NaN, order="F")` array per field.
  - **Prices:** one month at a time: read the long files' needed columns, inner-join the in-scope node index, map
    each timestamp to a row with `searchsorted`, and assign. If a timestamp is not in the expected hourly index,
    it raises `ValueError("… long data has hours outside the expected hourly index")`.
  - **Load:** `_load_area_values` builds an hours × areas array per market from `long/load`.
  - **Node load:** `_fill_node_load` assigns each node, day by day, its area's load for the mapping row in effect
    that day (`area_repeated`), or area load × `ldf_pct/100` (`ldf_share`). On overlapping rows, the latest start
    wins and the overlap is counted in the log.
  - **Assembly:** reference columns, then `<node>__<field>` in node order. NaN becomes **null**.
  - **Output:** Parquet with one row group, `use_dictionary=False`, `write_statistics=False`, plus optional CSV,
    `_schema.json` and `_summary.json`. The summary includes coverage per field and the area-sum check (parts vs.
    the CAISO total).
- **`build_year(cfg, year)`:** writes `output/wide/caiso_da_hourly_<year>`.

### `logging_setup.py`
- **`setup_logging(cfg, logs_dir, run_name)`:** console output, a per-run file and a rotating file (section 10).
  Every line carries the SLURM job ID and restart count.
- **`UnitLog`:** appends one JSON line per finished unit to `logs/units.jsonl`.

### `connectivity.py`
- **`check_all(cfg)`:** prints OK or FAIL for:
  - an OASIS `PRC_LMP` request (7 days ago, one hub)
  - the archive search page
  - the price map
  - AWS credentials, plus a `head_object` request on a 2016 file with `RequestPayer`

  It returns 1 if any required check fails. Missing AWS only counts as a failure in S3 mode.

### `sample.py` (used by `scripts/sample_oasis.py` and `scripts/sample_s3.py`)
- **`sample_oasis(cfg, days)`:**
  - Fetches Atlas snapshots, load and the price map for the sample days.
  - Picks 10 nodes: 3 hubs, 4 DLAPs, the largest-share PG&E and SCE load nodes, and a TAC_NORTH generator.
  - Pulls their LMPs with named-node queries.
  - Builds nodes with `scope = "list"`, then builds the wide file and checks it.
- **`sample_s3(cfg, days)`:** downloads full days from S3, parses and validates them, then does the same with the
  default scope.
- **`build_and_check`** asserts:
  - the row count equals the sum of hours per day
  - ids are unique
  - the UTC column is sorted
  - each day has the right number of hours
  - the column order matches the registry

  It also prints coverage and the area-sum check.

---

## 7. Configuration reference

The file is `config/config.toml`. Use a different one with `--config path` or `CAISO_LMP_CONFIG=path`. Every value is
checked at startup.

| Key | Default | Effect | Notes / pitfalls |
|---|---|---|---|
| `project.data_dir` | `"data"` | Root of all data, state and logs | Relative to the repo root. On the cluster it must be on shared storage (NFS) with room for about 1 TB, not node-local `/tmp` or `/scratch`. |
| `project.start_year`, `end_year` | 2016, 2025 | Units are seeded for these years | Widening the range adds units. Narrowing it hides the other units from `todo()` and `remaining()` without deleting them. |
| `collection.lmp_source` | `"s3"` | `"s3"` or `"oasis"` | `"oasis"` can't reach dates older than about 39 months; those days end as `no_data`. |
| `collection.oasis_fallback` | true | Days missing from the archive are fetched from OASIS | With false, missing days become `failed_permanent`. |
| `collection.keep_raw` | true | Keep downloaded zips | false saves about 39 GB but makes re-parsing require a new download. |
| `collection.oasis_min_interval_s` | 5.0 | Minimum gap between OASIS requests | Lowering it risks the rate-limit page. |
| `collection.request_timeout_s` | 300 | Per request | Also limits how fast a stop takes effect (K3). |
| `collection.max_attempts` | 6 | Retries per request (OASIS and boto3) | |
| `collection.backoff_multiplier_s`, `backoff_max_s` | 5, 300 | Randomized exponential backoff | |
| `collection.max_unit_attempts` | 8 | Validation/parse failures before `failed_permanent` | Network failures get 3× this. |
| `collection.circuit_breaker_failures` | 5 | Consecutive failures that trigger a pause | |
| `collection.circuit_breaker_pause_s`, `_max_s` | 600, 3600 | First pause and maximum pause | |
| `window.enabled` | true | Use the window | false runs whenever started (e.g. for tests). |
| `window.timezone` | `America/New_York` | Time zone of start and end | IANA name. |
| `window.start`, `window.end` | `08:00`, `18:00` | Daily window | Quote the values. Overnight (end < start) and 24 h (start == end) windows are supported. |
| `window.stop_margin_minutes` | 10 | Stop starting work this long before the end | |
| `aws.bucket`, `aws.region`, `aws.s3_prefix` | CAISO values | Archive location | Don't change unless CAISO moves it. |
| `aws.profile` | `""` | Named profile in `~/.aws` | Empty = default credential chain (env vars, `~/.aws`, instance role). |
| `aws.search_url` | CAISO search page | Listing | |
| `nodes.scope` | `caiso_ba_plus_aggregates` | Columns: `caiso_ba`, `caiso_ba_plus_aggregates`, `all`, `list` | After changing it, rerun `build-nodes` before `build-wide`. |
| `nodes.include_list`, `nodes.exclude` | `[]` | For `list` scope; always-excluded nodes | |
| `nodes.caiso_tac_regions` | NORTH, ECNTR, SOUTH, NCNTR | CAISO transmission regions | |
| `nodes.trading_hubs` | NP15, SP15, ZP26 `-APND` | Hubs included as aggregates | |
| `nodes.dlap_to_load_area` | 4 DLAPs → TAC areas | Which DLAPs count as CAISO load and their load area | Values must match `load.areas` names exactly. |
| `nodes.pricemap_url` | CAISO endpoint | Coordinates | |
| `load.method` | `area_repeated` | `area_repeated` or `ldf_share` | Rebuild the wide files after changing it. |
| `load.areas` | 6 TAC areas | Whitelist of `SLD_FCST` areas | Exact names. `PGE` (Portland General Electric) is not `PGE-TAC` (PG&E). |
| `output.formats` | `["parquet"]` | Add `"csv"` | CSV at full width is GBs per year. |
| `output.float_dtype` | `float32` | Wide-file values | The long data stays float64. |
| `output.compression` | `zstd` | Parquet codec | |
| `output.price_fields` | `["lmp"]` | Price columns per node | Uncomment parts in the file to add them. |
| `output.load_fields` | `load_actual`, `load_da_forecast` | Load columns per node | |
| `resources.max_threads` | 0 | 0 = SLURM CPUs or affinity | |
| `resources.memory_limit_fraction`, `memory_limit_mb` | 0.8, 0 | Memory guard | `memory_limit_mb` is used only outside SLURM. |
| `logging.level`, `rotate_max_mb`, `rotate_backups` | INFO, 50, 10 | Logging | Use `DEBUG` to include stack traces for failed units. |

---

## 8. SLURM integration

| Script | Purpose | Resources (UNCONFIRMED for Unicorn) |
|---|---|---|
| `slurm/check_env.sbatch` | Prints host, TZ and SLURM variables, runs raw `curl` probes, then `caiso-lmp check-connectivity` | 1 CPU, 1 GB, 10 min |
| `slurm/submit_collect.sh` | First submission: `sbatch --begin=$(caiso-lmp next-start) slurm/collect.sbatch` | — |
| `slurm/collect.sbatch` | The daily collector | 2 CPUs, 8 GB, 9h50m, `default_partition`, `--requeue`, `--signal=B:USR1@300`, `--dependency=singleton`, `--open-mode=append` |
| `slurm/build.sbatch [YEAR ...]` | `build-nodes` + `build-wide` | 4 CPUs, 16 GB, 12 h |

**What `collect.sbatch` does, step by step:**
1. `cd $SLURM_SUBMIT_DIR`. **Submit from the repo root.**
2. Activate `.venv`.
3. Start Python **in the background**. Bash postpones traps while a foreground child runs, and `exec` would leave
   nothing behind to resubmit the job.
4. `trap USR1` records the warning and forwards USR1 to Python. `trap TERM` records it and forwards TERM.
5. `wait` for Python, repeating the wait if a trap interrupted it.
6. Decide what happens next:
   - TERM arrived without USR1 (preemption or `scancel`): exit without resubmitting. SLURM requeues preempted
     jobs itself.
   - Exit code 3: resubmit with `sbatch --begin="$(caiso-lmp next-start)" slurm/collect.sbatch` and exit 0.
   - Exit code 0: print "collection complete".

**Timeline of a typical day** (window 08:00–18:00 ET, job starts at 08:00):

| Time | What happens |
|---|---|
| 08:00 | Job starts. Recovery, seeding and the listing load run, then units are processed. |
| 17:45 | The time limit approaches. SLURM sends USR1 (`@300` = 5 minutes before the 9h50m limit). The wrapper forwards it, and Python finishes its current unit. |
| ~17:50 | Python exits 3 (stopped by the signal, or by the window's stop margin). The wrapper resubmits for 08:00 the next day. |
| Late start (queue wait) | The window check still stops work at 17:50. A job that starts after 17:50 exits 3 at once and is resubmitted. |

**Check these on the cluster** (section 11.3):
- `scontrol show partition default_partition`: MaxTime, PreemptMode
- `sacctmgr show assoc user=$USER`: account / QOS
- `date` on a compute node vs. the controller's time zone (`--begin` uses the controller's)
- `quota -s`

---

## 9. Data formats and schemas

### 9.1 Raw CAISO files
- **DAM LMP** (S3 or GroupZip): a zip of 5 CSVs, `…_PRC_LMP_DAM_{LMP|MCE|MCC|MCL|MGHG}_v12.csv`, about 70 MB each
  in 2025. Columns: `INTERVALSTARTTIME_GMT, INTERVALENDTIME_GMT, OPR_DT, OPR_HR, OPR_INTERVAL, NODE_ID_XML, NODE_ID,
  NODE, MARKET_RUN_ID, LMP_TYPE, XML_DATA_ITEM, PNODE_RESMRID, GRP_TYPE, POS, MW, GROUP`. The price is in **`MW`**.
  Timestamps look like `2025-11-02T21:00:00-00:00`.
- **Named-node PRC_LMP:** the same columns in a single CSV covering all `LMP_TYPE`s.
- **`SLD_FCST`:** `INTERVALSTARTTIME_GMT, INTERVALENDTIME_GMT, LOAD_TYPE, OPR_DT, OPR_HR, OPR_INTERVAL, MARKET_RUN_ID,
  TAC_AREA_NAME, LABEL, XML_DATA_ITEM, POS, MW, EXECUTION_TYPE, GROUP`.
- **Atlas reports:**
  - `ATL_LDF`: `EFF_START_DT(_GMT), EFF_END_DT(_GMT), APNODE_ID, PNODE_ID, DIST_FACTOR (%), SEASON, TIME_OF_USE, …`
  - `ATL_TAC_AREA_MAP`: `TAC_AREA_ID, PNODE_ID, EFF_*`
  - `ATL_APNODE`: `APNODE_ID, APNODE_TYPE, EFF_*, …`
  - `ATL_PNODE`: `PNODE_ID, EFF_*, …`
  - `ATL_PNODE_MAP`: `APNODE_ID, PNODE_ID, …`

  An end date of `2030-12-31T23:59:59` means "no end".
- **OASIS error file:** a zip holding XML with `<m:ERR_CODE>` and `<m:ERR_DESC>`.

### 9.2 Long LMP (`long/lmp/.../YYYY-MM-DD.parquet`)

| Column | Type | Notes |
|---|---|---|
| interval_start_utc, interval_end_utc | timestamp[us, UTC] | **Key: (interval_start_utc, node)** |
| opr_date | date | CAISO operating date (Pacific) |
| opr_hour | int8 | As published, 1–25 |
| node | string | Node ID |
| grp_type | string | `ALL` (Pnode) or `ALL_APNODES` |
| lmp, energy, congestion, loss, ghg | float64 | $/MWh; null if the component is absent |

### 9.3 Long load (`long/load/<mr>/YYYY-MM.parquet`)
Columns: `interval_start_utc, interval_end_utc, opr_date, opr_hour, market_run_id (ACTUAL or DAM), tac_area, mw`.
Every area OASIS returns is kept; the whitelist is applied at build time.

### 9.4 Wide file (`output/wide/caiso_da_hourly_YYYY.parquet`)
- **Rows:** 8,760 or 8,784, one per UTC hour of the Pacific operating year.
- **Reference columns:**

  | Column | Meaning |
  |---|---|
  | `id` | int64 `YYYYMMDDHH` (UTC) |
  | `interval_start_utc`, `interval_end_utc` | Time key |
  | `interval_start_local` | Same instant in America/Los_Angeles |
  | `opr_date` | CAISO operating date |
  | `opr_hour` | CAISO HE label (25 = repeated fall-back hour) |
  | `hour_index` | 1..N, in time order within the day |

- **Node columns:** `<node_id>__<field>` (float32 by default), in the order given by `_schema.json` →
  `node_order` × `fields_per_node`.
- **Null** means not available: no price that hour, or no load area. Never zero-filled.

### 9.5 Node registry (`output/nodes/nodes.parquet`)
Columns: `node_id, node_kind, apnode_type, grp_type, in_wide, wide_order, membership, tac_region, dlap, demand_area,
ldf_pct, latitude, longitude, coord_source, coord_quality (node / approx_centroid / none), pricemap_type,
pricemap_area, atlas_eff_start, atlas_eff_end, first_seen_dam, last_seen_dam, hours_present`.

---

## 10. Logs: where they are and how to read them

### 10.1 Where

| What happened | Where to look |
|---|---|
| A SLURM job (start, signals, exit code, resubmission, Python tracebacks, OOM messages) | `logs/slurm/<job-name>_<jobid>.out` at the **repo root**. Job names: `caiso-lmp-collect`, `caiso-lmp-build`, `caiso-lmp-check`. |
| One collector run, in full | `data/logs/collector_<UTCstamp>_job<jobid>.log` |
| All collector runs, rolling | `data/logs/collector.log` (rotates at 50 MB, 10 backups `.1`–`.10`) |
| One line per finished unit (machine-readable) | `data/logs/units.jsonl` |
| Builds | `data/logs/build_*.log`, `build-nodes_*.log`, `build-wide_*.log`, plus the rolling `build.log` etc. |
| `status`, `init`, `check-connectivity` | `data/logs/<command>_*.log` |
| Samples | `sample_output/<oasis or s3>/logs/sample_*.log` |
| Unit state (authoritative) | `data/state/manifest.sqlite`, or `caiso-lmp status` |
| Output checks | `data/output/wide/*_summary.json`, `data/output/reports/node_scope.json` |

The SLURM `.out` file holds only what Python prints to the console, which is the same INFO+ log lines, plus the
wrapper's own `[timestamp] ...` lines and anything SLURM writes (e.g. `slurmstepd: error: ... oom-kill`).

### 10.2 Line format

```
2026-12-17T03:30:10Z INFO    job=48213 r=0 caiso_lmp.collect: lmp 2016-03-13 complete in 4.2s (380112 rows)
└─ UTC time ──────┘ └level┘ └job id┘ └restart count┘ └module┘    └ message
```

- `job=local` means the line didn't come from SLURM.
- `r=` is `SLURM_RESTART_COUNT`; it is above 0 after a requeue.
- The module name tells you which part of the code logged the line (section 6).

### 10.3 Messages worth knowing

| Message (prefix) | Level | Meaning |
|---|---|---|
| `caiso-lmp collect \| config=… \| data_dir=… \| threads=N \| log=…` | INFO | Run started; confirms which config and data directory are in use |
| `Manifest ready: N new units, N recovered from 'running', N stale temp files removed` | INFO | Recovered > 0 means the previous run was killed mid-unit |
| `S3 archive listing: N daily files in range[; listing unavailable for [Y] (will retry)]` | INFO | Listing status |
| `Archive listing page unavailable for Y (…); using the cached listing from D days ago` | WARNING | Listing page down; cache used (fine) |
| `Archive listing for Y unavailable and not cached` / `… still unavailable` | ERROR / WARNING | That year's days are deferred |
| `<kind> <key> complete in Xs (N rows)` | INFO | Success |
| `<kind> <key> deferred: …` | WARNING | Waiting for the listing; no attempt counted |
| `<kind> <key>: no data (OASIS error 1000…)` | WARNING | Final `no_data`. **For `lmp`, this is a missing day; investigate** (12, K5). |
| `<kind> <key>: request error, not retrying` | ERROR | `failed_permanent` immediately |
| `<kind> <key>: ValidationError: …` / `ParseError: …` | ERROR | Data problem; retried up to 8 times |
| `<kind> <key> failed (failed): …` | ERROR | Network or other error; retried |
| `Retrying caiso_lmp.oasis.OasisClient._fetch_once in N seconds as it raised RetryableError: …` | WARNING | Per-request retry (tenacity) |
| `N consecutive failures: pausing S s (possible server outage)` | WARNING | Circuit breaker |
| `Retry pass K for N failed units after S s` | INFO | End-of-pass retry |
| `lmp D: not in the S3 archive, falling back to OASIS` | INFO | Expected for 2025-04-03..05 only |
| `Archive file for D was republished (A -> B); re-collecting` | WARNING | CAISO regenerated a file |
| `Stop requested: <reason>` | WARNING | Signal, window end or memory guard |
| `Not starting: outside the configured run window` | INFO | Started outside the window (exit 3) |
| `Status <kind> {…}` / `Permanently failed: …` / `Units not yet final: N (stopped: …)` | INFO / ERROR | End-of-run summary |

### 10.4 Reading the logs: useful commands

```bash
# Progress at a glance
caiso-lmp status

# Follow the live collector
tail -f data/logs/collector.log

# Every error or warning in the latest run
grep -E " (ERROR|WARNING) " "$(ls -t data/logs/collector_*.log | head -1)"

# Units that ended badly, from units.jsonl (needs jq)
jq -c 'select(.status != "complete") | {key, kind, status, error}' data/logs/units.jsonl | tail -50

# Slowest LMP days
jq -r 'select(.kind=="lmp" and .status=="complete") | "\(.seconds)\t\(.key)"' data/logs/units.jsonl | sort -rn | head

# Directly from the manifest (sqlite3 CLI; Python alternative below)
sqlite3 data/state/manifest.sqlite "SELECT kind, status, COUNT(*) FROM units GROUP BY 1,2;"
sqlite3 data/state/manifest.sqlite "SELECT key, attempts, last_error FROM units WHERE kind='lmp' AND status!='complete' ORDER BY key;"
sqlite3 data/state/manifest.sqlite "SELECT key FROM units WHERE kind='lmp' AND status='no_data';"   # missing days!
python -c "import sqlite3;c=sqlite3.connect('data/state/manifest.sqlite');print(c.execute(\"select kind,status,count(*) from units group by 1,2\").fetchall())"

# One unit's validation statistics
sqlite3 data/state/manifest.sqlite "SELECT stats FROM units WHERE kind='lmp' AND key='2016-11-06';"

# SLURM side
squeue -u $USER -o "%.10i %.20j %.8T %.10M %.20R %.20S"   # state, reason, start time
sacct -j <jobid> --format=JobID,State,ExitCode,Elapsed,MaxRSS,ReqMem,NodeList
seff <jobid>                                              # CPU / memory efficiency
grep -E "resubmitting|exited with code|TERM|USR1|oom|error" logs/slurm/caiso-lmp-collect_*.out
```

---

## 11. Troubleshooting catalogue

Each row gives the symptom (search for the quoted text), the likely cause, how to confirm it, and how to fix it.

### 11.1 Setup and installation

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `uv: command not found` | uv not installed or not on PATH | `ls ~/.local/bin/uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh`, then open a new shell or `export PATH=$HOME/.local/bin:$PATH` |
| `uv sync` fails downloading Python or packages | No internet, proxy, or firewall | `curl -I https://pypi.org` | Set `HTTPS_PROXY`; or run on a machine with access; or use the pip path with an existing Python 3.12 |
| `OSError: Readme file does not exist: README.md` during build | README removed | `ls README.md` | Restore `README.md` (hatchling needs it) |
| `ERROR: Package 'caiso-lmp' requires a different Python: 3.14… not in '<3.14,>=3.12'` | pip venv made with the wrong Python | `.venv/bin/python --version` | Recreate it with Python 3.12: `python3.12 -m venv .venv` (or let uv choose) |
| `ModuleNotFoundError: No module named 'caiso_lmp'` | venv not activated or package not installed | `which python`; `pip show caiso-lmp` | `source .venv/bin/activate`, or `uv run …`; `pip install -e ".[aws]"` |
| `RuntimeError: boto3 is not installed; install the 'aws' extra` | Installed without the aws extra | `python -c "import boto3"` | `uv sync --extra aws`, or `pip install -e ".[aws]"` |
| `pytest: command not found` (pip path) | pytest not installed | — | `pip install pytest` |
| `AttributeError: module 'signal' has no attribute 'SIGUSR1'` | Native Windows | — | Use WSL2 (Linux) |
| Thread limits seem ignored (polars uses every core) | polars imported before `cli.main` set the variables (e.g. in your own script) | `python -c "import polars;print(polars.thread_pool_size())"` | Set `POLARS_MAX_THREADS` in the environment before starting Python, or import through `caiso_lmp.cli` |

### 11.2 Configuration

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `tomllib.TOMLDecodeError: …` | TOML syntax error (missing quotes, comma, bracket) | The message gives the line and column | Fix that line. Times must be quoted: `start = "08:00"`. |
| `FileNotFoundError: …config.toml` | Wrong `--config`, or the package was installed non-editable so the default path points into site-packages | `echo $CAISO_LMP_CONFIG` | Pass `--config config/config.toml` or set `CAISO_LMP_CONFIG` |
| `pydantic ValidationError … need 2009 <= start_year <= end_year` | Bad year range | — | Fix the years |
| `… nodes.scope = "list" requires nodes.include_list` | Empty list | — | Add node IDs or change `scope` |
| `… price_fields must be a non-empty subset of (…)` | Typo or empty list | — | Use `lmp, energy, congestion, loss, ghg` |
| `… load_fields must be a subset …` / `output.formats must not be empty` | Typo | — | Fix it |
| `ZoneInfoNotFoundError` | Invalid `window.timezone` | `python -c "import zoneinfo;zoneinfo.ZoneInfo('…')"` | Use an IANA name, e.g. `America/New_York`. On minimal systems the `tzdata` package (installed as a dependency) provides them. |
| `ValueError: Invalid isoformat string` for start/end | Bad time format | — | Use `HH:MM` |
| Data written to an unexpected place | Relative `data_dir` is resolved from the repo root, not the current directory | First log line `data_dir=…` | Use an absolute path if you need a specific location |
| Load columns all empty for some DLAPs | `dlap_to_load_area` values don't match the `load.areas` names | Compare both lists | Make the names identical |

### 11.3 Cluster and SLURM

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `sbatch: error: invalid partition specified` | Partition name differs on your cluster | `sinfo -s` | Edit `#SBATCH --partition` in `slurm/*.sbatch` |
| `sbatch: error: … account` / QOS errors | Cluster requires an account | `sacctmgr show assoc user=$USER` | Uncomment `##SBATCH --account=` and set it |
| Job stays `PENDING` with reason `PartitionTimeLimit` | `--time` exceeds the partition's MaxTime | `scontrol show partition <p>` | Lower `--time` (and the window length) |
| Reason `BeginTime` | Waiting for `--begin` (normal) | `squeue -o "%S"` shows the start time | Nothing; it starts at the window |
| Reason `Dependency` | `singleton`: another `caiso-lmp-collect` job of yours exists | `squeue -u $USER -n caiso-lmp-collect` | Normal; or `scancel` the extra one |
| Reason `Priority` / `Resources` | Busy cluster (more likely in daytime) | — | Wait; or use your group's partition |
| Job fails instantly, no `.out` file | `logs/slurm/` doesn't exist (SLURM won't create it) | `ls logs/slurm` | `mkdir -p logs/slurm` (done by `submit_collect.sh` and `setup_cluster.sh`) |
| `.out`: `SLURM_SUBMIT_DIR: submit from the repository root` or files not found | Submitted from another directory | — | `cd` to the repo root before `sbatch` |
| `.out`: `.venv/bin/activate: No such file or directory` | Environment not set up, or not visible from compute nodes | `ls .venv` from a compute node (`srun ls`) | Run `scripts/setup_cluster.sh`; keep the repo on shared storage |
| Job starts at the wrong hour | Login and compute node TZ differ from the controller's (`--begin` uses the controller's) | `date` on the login node vs. `scontrol show config \| grep -i time` vs. `srun date` | Set `TZ` to the controller's zone when running `submit_collect.sh`, or adjust the window |
| `sacct` State `PREEMPTED`, then the same job ID runs again | Preemption on a low-priority partition | `sacct -j <id> --duplicates` | Normal (`--requeue`). If it happens a lot, use a higher-priority partition. |
| State `TIMEOUT` | Walltime reached before Python stopped (K3) | The `.out` ends without "collector exited" | Safe (atomic writes; the unit is redone). Lower `request_timeout_s`/`backoff_max_s` or raise `--signal` lead time. |
| State `OUT_OF_MEMORY` / `.out` has `oom-kill` | Memory above `--mem` | `sacct -j <id> --format=MaxRSS,ReqMem` | Raise `--mem` (collector 8G → 12G; build 16G → 32G+), or reduce scope/fields |
| No resubmission after a job | Exit code not 3, TERM without USR1 (scancel/preempt), or `next-start` failed | `.out` last lines: "exited with code", "not resubmitting" | Fix the error and run `bash slurm/submit_collect.sh` |
| Jobs resubmit back-to-back inside the window | Exit 3 inside the window (memory guard, retry passes exhausted during an outage) → `--begin=now` (K7) | `.out` shows repeated "resubmitting for <now>" | Find the cause in the run log; raise `--mem` or wait out the outage; `scancel` to stop the loop |

### 11.4 Network: CAISO OASIS

| Symptom (log text) | Cause | Confirm | Fix |
|---|---|---|---|
| `RetryableError: rate limited (Acceptable Use Policy page)` | Requests too fast. Other users behind the same cluster NAT address count too. | Frequency in the run log | Automatic retry. If persistent, raise `oasis_min_interval_s` (e.g. 8–10). |
| `OASIS error 1015` | GroupZip file still being built | — | Automatic retry |
| `HTTP 5xx`, `ConnectionError`, `Timeout`, `ChunkedEncodingError` | OASIS outage or maintenance | `curl -sI https://oasis.caiso.com/oasisapi/SingleZip` | Automatic: retries, breaker, next run. CAISO posts maintenance notices. |
| `response is not a zip: b'<…'` | Maintenance page, proxy page or captive portal | Save the response: `curl -s "<url>" \| head` | Wait; fix the proxy |
| `OASIS error 1000: No data returned` → `no_data` | Date outside OASIS retention (about 39 months), or genuinely no data | Check whether the date is older than about 39 months | For LMP: use `lmp_source = "s3"` and re-collect (13.2). For Atlas `ATL_PNODE_MAP`: may be harmless. |
| `OASIS error 1004` (request error) | Date range > 31 days | — | Code bug if seen; report it (load units are month-sized, 31 days was verified) |
| `OASIS error 1017` | More than 10 named nodes | — | Only in the samples; keep ≤10 |
| `OASIS error 1001/1002/…` (request error) | Parameters rejected (API change) | Re-run the URL from the log by hand | Update the query builders in `oasis.py` |
| `SSLError` / `CERTIFICATE_VERIFY_FAILED` | Intercepting proxy, or an old CA bundle | `curl -v https://oasis.caiso.com` | Set `REQUESTS_CA_BUNDLE` to your institution's CA file |
| `NameResolutionError` / `Failed to resolve` | No DNS or internet on the compute node | `sbatch slurm/check_env.sbatch` | Ask TBE IT for outbound access, or run downloads elsewhere |
| `check-connectivity`: `[FAIL] CAISO price map` | Endpoint changed or blocked | `curl -I <pricemap_url>` | Coordinates only; the rest still works. Update `nodes.pricemap_url`. |

### 11.5 AWS S3 and the archive listing

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `NoCredentialsError: Unable to locate credentials` | No AWS credentials on that machine | `aws sts get-caller-identity` | `aws configure` (writes `~/.aws/credentials`), or set `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`; or set `aws.profile` |
| `ClientError … 403 Forbidden / AccessDenied` | Missing requester-pays (shouldn't happen), wrong or expired keys, an account without billing set up, or a policy denying S3 | `aws s3api head-object --bucket caiso-oasis-s3-prod-groupzips --key DAM_LMP/2016/01/20160101_20160101_DAM_LMP_GRP_N_N_v12_csv.zip --request-payer requester` | Fix the credentials or billing; check IAM allows `s3:GetObject` |
| `ExpiredToken` | Temporary credentials (SSO, session) expired mid-run | Same command | Use long-lived IAM user keys for unattended jobs, or refresh |
| `SlowDown` / 503 from S3 | Throttling | — | Automatic (boto3 + unit retries) |
| `OSError: size mismatch for <key>` | Truncated download, or the file changed between listing and download | — | Automatic retry. If persistent, refresh the listing (delete `data/state/s3_listing_DAM_LMP_<Y>.json`). |
| `Archive listing page unavailable … using the cached listing` | Search page down | `curl -s "https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2016-01-01&endDate=2016-01-02"` | None needed |
| `deferred: archive listing for Y unavailable` (repeated) | Search page down and that year never cached | Same `curl` | Waits automatically. Keep the `state/s3_listing_*.json` files to avoid this. |
| Many `lmp … not in the S3 archive, falling back to OASIS` | Archive file naming changed (K4), or a listing for the wrong prefix | Compare `fileName` values in `state/s3_listing_*.json` with the `_v12_csv` pattern | Update `parse_listing` in `s3_bulk.py`; reset the affected `no_data` units (13.1) |
| `Archive file for D was republished` | CAISO regenerated the file | — | Automatic re-collection |
| Unexpected AWS bill | Repeated re-downloads (`keep_raw = false`, raw deleted, or a loop) | AWS Cost Explorer → S3 → `DataTransfer-Out-Bytes`; count `source":"s3"` lines in `units.jsonl` | Keep `keep_raw = true`; set an AWS Budget alarm |

### 11.6 Parsing and validation

| Symptom (log text) | Cause | Confirm | Fix |
|---|---|---|---|
| `ParseError: zip has no CSV members` | Unexpected content (e.g. XML only, but not an error XML) | `unzip -l <raw zip>` | Inspect the file; delete the raw zip and reset the unit (13.1) |
| `ParseError: unexpected LMP_TYPE values [...]` | CAISO added a component type | `unzip -p <zip> \| cut -d, -f10 \| sort \| uniq -c` | Add it to `LMP_TYPE_TO_FIELD` and `PRICE_COLS` in `parse.py` |
| `ParseError: N conflicting duplicate (hour, node, component) keys` | Corrupt or overlapping file | Look for duplicates in the CSV | Delete the raw zip and re-download; if it persists, report it to CAISO or exclude the day |
| `ParseError: inconsistent OPR_DT/OPR_HR/end time` | Malformed file | — | Same as above |
| `polars … ColumnNotFoundError` / `ComputeError: could not parse … as f64` | Header or format change | `unzip -p <zip> \| head -2` | Update the column lists or dtypes in `parse.py` |
| `ValidationError: day has 23 distinct hours, expected 24` (etc.) | Incomplete day in the source | Count distinct `INTERVALSTARTTIME_GMT` in the raw CSV | Re-download later; if the source is incomplete, the day ends `failed_permanent` after 8 attempts. Document the gap. |
| `ValidationError: hour label mismatch at … file says HE…` | DST labelling differs from expected | Look at that day's `OPR_HR` values | Check `caiso_hour_label`; update it if CAISO changed convention |
| `ValidationError: N rows belong to another operating date` / `fall outside the operating day` | Request window or time-zone bug, or a malformed file | Compare `OPR_DT` with the unit key | If systematic, check `day_bounds_utc` / `prc_lmp_*_params` |
| `ValidationError: LMP != sum of components for N of M rows` | Corrupt data or a component missing | Recompute in polars from the raw file | Re-download; if real, raise `COMPONENT_TOL` / `MAX_IDENTITY_FAIL_SHARE` in `validate.py` with a note |
| `ValidationError: LMP component missing` | No LMP CSV in the zip | `unzip -l` | Re-download |
| `ValidationError: CA ISO-TAC total missing` (load) | Load file lacks the system total | Check the `TAC_AREA_NAME` values | Retry later; if permanent, remove the requirement in `validate_load_period` |
| `load …: some areas have fewer hours than expected` (warning) | An area missing for part of the period (e.g. `MWD-TAC` before it started) | Unit `stats` → `area_hours` | Expected for MWD-TAC early on; otherwise investigate |

### 11.7 Storage, disk and SQLite

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `OSError: [Errno 28] No space left on device` | Disk full | `df -h data/` | Free space; move `data_dir` (13.5) |
| `OSError: [Errno 122] Disk quota exceeded` | Quota | `quota -s` | Ask for more quota; set `keep_raw = false` (saves ~39 GB) |
| `sqlite3.OperationalError: database is locked` | Two processes using the manifest (e.g. a manual `collect` during a SLURM run), or NFS locking issues | `squeue`; `ps aux \| grep caiso-lmp` | Run one collector at a time. If NFS locking is broken, keep `data/state/` on storage with working locks (ask IT). |
| `sqlite3.DatabaseError: database disk image is malformed` | Corruption (crash on a flaky NFS) | `sqlite3 data/state/manifest.sqlite "PRAGMA integrity_check;"` | Restore from a backup; or delete the manifest and re-run (completed files get overwritten; reuses raw zips, and with S3 costs only parse time) |
| Many `*.tmp-<pid>` files | Interrupted writes | `find data -name "*.tmp-*"` | Automatic cleanup on the next `collect` start |
| `pyarrow … Invalid: Parquet magic bytes not found` reading `nodes.parquet` | Interrupted node build (node files aren't written atomically; K2) | — | Rerun `caiso-lmp build-nodes` |
| Long-file read error in a build | Corrupt long file (shouldn't happen with atomic writes; possible after disk errors) | `python -c "import polars as pl;pl.read_parquet('<file>')"` | Delete the file and reset the unit (13.1) |

### 11.8 Resources: memory, CPU, time

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `Stop requested: memory X MB above guard Y MB` | RSS over 80% of the SLURM limit (fragmentation builds up over many days) | `sacct MaxRSS`; per-run log | Normal and safe (exit 3, resubmit). If it happens early in a run, raise `--mem`. |
| Collector very slow | Parsing dominates (~350 MB CSV per day); or throttling | Unit `seconds` in `units.jsonl` | Give `--cpus-per-task=4` (polars uses more threads) |
| Build `MemoryError` / OOM | Wide arrays: hours × nodes × fields × 4 bytes, then about 2× while converting to Arrow | `node_scope.json` → `nodes_in_wide` | Raise `--mem`; use fewer `price_fields`; float32; narrow the scope |
| `Stop requested: signal SIGUSR1` | Walltime approaching (normal) | — | Nothing |

### 11.9 Node registry build (`build-nodes`)

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `No ATL_… snapshots collected yet` | Atlas units not finished | `caiso-lmp status` (atlas row) | Wait for collection, or let it run |
| `Price map not collected yet: coordinates will be empty` | pricemap unit failed or pending | `status` | Check `pricemap` errors; retry |
| `node_scope.json` shows `nodes_in_wide` = 0 or very small | No long LMP data yet, or Atlas missing so no membership | `nodes_observed` in the JSON | Collect first; check the Atlas units |
| `nodes_in_wide` much larger than expected (~17k) | `scope = "all"`, or the membership filter is too broad | `by_membership` in the JSON | Check `nodes.scope` and the TAC/DLAP lists |
| `ColumnNotFoundError: EFF_START_DT` | Atlas report format changed | Look at a `long/atlas/...` parquet's columns | Update `_eff_dates` / `build_maps` |
| Node shows load past its retirement | Restated effective dates across snapshots (K1) | `node_load_map.csv` for that node: several rows | See K1 |

### 11.10 Wide build (`build-wide`)

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `FileNotFoundError: …/output/nodes/nodes.parquet` | `build-nodes` not run | — | `caiso-lmp build-nodes` (or `build`) |
| `ValueError: no nodes are in scope; build the node registry first` | Empty `in_wide` | `node_scope.json` | See 11.9 |
| `ValueError: YYYY-MM: long data has hours outside the expected hourly index` | A long file holds timestamps outside its operating day (validation should prevent this) | Read that month's long files and check `interval_start_utc` | Delete the bad file, reset the unit, rebuild |
| `N operating days have no long LMP data yet (left empty)` | Collection incomplete | `status` | Expected during collection |
| `Load ACTUAL missing for months [...]` | Load units incomplete | `status` | Wait |
| `node_load_map.parquet missing` / `No in-scope node has a load area` | Node build missing, or no Atlas LDF | — | `build-nodes` after the Atlas units complete |
| `Load map had N overlapping node-day assignments` | K1 | — | Informational |
| `_summary.json` `area_sum_check` gap > ~1% | Area whitelist incomplete, or CAISO data inconsistency | Compare the areas | Usually fine; MWD-TAC timing can cause small gaps |
| Columns differ between years | Node registry rebuilt with a different scope between builds | Compare `_schema.json` `node_order` | Rebuild every year after the final `build-nodes` |

### 11.11 Samples and tests

| Symptom | Cause | Confirm | Fix |
|---|---|---|---|
| `sample_oasis.py`: `NoDataError … 1000` | A `--days` date outside OASIS retention | — | Use dates within the last ~39 months |
| `sample_oasis.py`: `IndexError` in `pick_sample_nodes` | No load node present in every snapshot (Atlas fetch failed) | Log warnings `Atlas … :` | Re-run; check connectivity |
| `sample_s3.py`: `SystemExit: D is not in the S3 archive listing` | The listing page was down and nothing cached (K8), or the date really isn't in the archive | Look for `Archive listing for … unavailable` in the log | Retry later; check the date |
| `AssertionError: rows … != expected` in `build_and_check` | A day missing or partial | Sample log | Investigate the day (11.6) |
| `pytest` failures | Code or environment change | `pytest -x -vv` | See section 14 |

### 11.12 Data-quality signals (not errors)

| Signal | Meaning | Where |
|---|---|---|
| `all_zero_nodes` ≈ 325 per day (2025) | External/WEIM nodes priced at 0 in the pre-EDAM DAM | Unit stats; excluded by the default scope |
| `partial_nodes` > 0 | Some nodes priced only some hours | Unit stats; nulls in the wide file |
| HE25 load equals HE2 load on fall-back days | CAISO copies the value | Known; kept as published |
| `MWD-TAC` null in early years | The area didn't exist yet | Expected |
| GHG all zero before 2026 | GHG applied only to real-time pre-EDAM | Expected |
| Retired nodes have `coord_source = none` | The price map lists current nodes only | Expected |
| Prices from 2026 onward (if years extended) | EDAM began 2026-05-01, so non-CAISO nodes get real prices | Revisit the scope |

---

## 12. Known issues found in code review

Found while writing this document. **None has been fixed yet;** each one needs a decision. Severity reflects the
likely impact on the dataset.

| ID | Issue | Severity | How to confirm | Proposed fix |
|---|---|---|---|---|
| **K1** | **Restated Atlas effective dates.** `build_maps` unions every monthly snapshot. If CAISO later shortens a row's end date (e.g. a sentinel 2030 end becomes a real retirement date), both versions are kept. The node can then get load (and the "latest" DLAP/LDF) after its real end, and the tie between same-start rows is ordered arbitrarily. | Medium (load columns near changes) | `node_load_map.csv`: same node, DLAP and start, different ends; build log "overlapping node-day assignments" | Deduplicate on (node, DLAP, eff_start), keeping the row from the **newest snapshot** |
| **K2** | **Node files are not written atomically** (`nodes.parquet/csv`, `node_load_map.*`, `node_tac_map.parquet`). A crash mid-write leaves a corrupt file. | Low (rebuildable) | Kill a build during `build-nodes` | Use `write_polars_atomic` / temp + rename |
| **K3** | **Stop latency.** A stop during a request can wait up to `request_timeout_s` (300 s) plus a backoff (up to 300 s), longer than SLURM's 5-minute warning. The job may hit walltime mid-unit. | Low (atomic writes and recovery make it safe) | `TIMEOUT` jobs whose `.out` lacks "collector exited" | Make the retry wait interruptible (tenacity `sleep` hooked to `StopController`); lower the per-request timeout near the window end |
| **K4** | **Archive naming dependency.** `parse_listing` only accepts `_v12_csv` daily names. If CAISO renames or re-versions files, every day looks "not in archive". It falls back to OASIS, which has no old data, and the days end **`no_data` (final), silently losing history**. | High impact, low likelihood | `no_data` LMP units; "falling back to OASIS" for old dates | Treat a year with 0 parsed files (but a non-empty listing) as a listing error (defer), and log unknown names |
| **K5** | **`no_data` LMP days are final and only logged as warnings.** The end-of-run summary lists only `failed_permanent`, so missing price days can go unnoticed. | Medium | `SELECT key FROM units WHERE kind='lmp' AND status='no_data'` | List `no_data` LMP days in the summary and `status`; optionally treat them as failures in S3 mode |
| **K6** | **Deferrals trigger circuit-breaker pauses.** During a listing outage for one year, every 5 deferred days cause a pause (up to 1 h), delaying other years' available days in the same run. | Low | Run log: "deferred" followed by "pausing" | Skip the remaining units of a deferred year for the rest of the pass, without counting toward the breaker |
| **K7** | **Back-to-back resubmission.** An exit 3 inside the window (memory guard, retries exhausted during an outage) resubmits with `--begin=now`. Persistent problems then cause a chain of jobs. Each one lasts tens of minutes because of the pauses, so it isn't a tight loop. | Low | Repeated "resubmitting for <now>" in `.out` | Add a minimum delay (e.g. `now + 30 min`) when the exit is not window-related, or a different exit code |
| **K8** | **Misleading `sample_s3.py` message.** When the listing page is down and nothing is cached, it reports "not in the S3 archive listing". | Low | — | Check `arc.failed_years` first and report the real cause |
| **K9** | **Concurrent runs aren't fully guarded.** `--dependency=singleton` only covers SLURM jobs with the same name. A manual `caiso-lmp collect` alongside a SLURM job could delete the other's temp files (startup cleanup) and contend on SQLite. | Low | Two collector processes | Add a lock file (e.g. `fcntl` on `state/collector.lock`) at startup |
| **K10** | **`next-start` uses the node's local time zone**, but `sbatch --begin` uses the controller's. | Low (cluster-dependent) | Compare `date` on login/compute nodes with the controller | Print UTC and convert with the controller's TZ, or document `TZ=` |
| **K11** | **Conflicting load values are resolved silently.** `parse_load_zip` keeps the smaller value when one hour/area has two different values, and records the count only in the unit stats. | Low | `stats.conflicting_keys > 0` | Log a warning with examples; decide the rule (keep the latest `EXECUTION_TYPE`?) |
| **K12** | **The price map is never refreshed.** The `pricemap` unit runs once, so coordinates are frozen at the first run's snapshot. | Informational | — | Add a refresh option, or reset the unit (13.1) |

---

## 13. Recovery recipes

**Stop the collector before editing the manifest:** `scancel -n caiso-lmp-collect` (or wait until it exits).

### 13.1 Re-run a specific unit

```bash
sqlite3 data/state/manifest.sqlite \
  "UPDATE units SET status='pending', attempts=0, last_error=NULL WHERE kind='lmp' AND key='2016-03-13';"
# Several at once: ... WHERE kind='lmp' AND status IN ('no_data','failed_permanent');
```

The next `collect` picks it up. For LMP days, a raw zip with the correct size is re-parsed without downloading. To
force a new download, delete `data/raw/lmp/YYYY/MM/<file>.zip` first.

### 13.2 Switch a range from OASIS to S3 (e.g. days that ended `no_data`)
1. Set `collection.lmp_source = "s3"` and configure AWS.
2. Reset those units (13.1).
3. Run `collect`.

### 13.3 Rebuild outputs after changing scope, load method or fields

```bash
caiso-lmp build          # build-nodes, then build-wide for every configured year
# or: sbatch slurm/build.sbatch
```

### 13.4 Start completely over

```bash
scancel -n caiso-lmp-collect
rm -rf data/            # WARNING: deletes ~39 GB of raw downloads (re-downloading costs S3 transfer)
bash slurm/submit_collect.sh
```

To keep the downloads: delete only `data/long`, `data/output` and `data/state/manifest.sqlite`, and keep
`data/raw` and `data/state/s3_listing_*.json`. Raw zips are reused when their size matches.

### 13.5 Move the data directory
1. Stop the collector.
2. `rsync -a data/ /new/path/`
3. Set `project.data_dir = "/new/path"`.
4. Resubmit.

Stored `out_path` values in the manifest are informational only. The code always derives paths from `Layout`.

### 13.6 Inspect one day end to end

```bash
unzip -l data/raw/lmp/2016/11/20161106_20161106_DAM_LMP_GRP_N_N_v12_csv.zip
python - <<'EOF'
from datetime import date
from caiso_lmp.parse import parse_lmp_zip
from caiso_lmp.validate import validate_lmp_day
p = "data/raw/lmp/2016/11/20161106_20161106_DAM_LMP_GRP_N_N_v12_csv.zip"
df, st = parse_lmp_zip(p); print(st); print(validate_lmp_day(df, date(2016, 11, 6), st["components_present"]))
EOF
```

---

## 14. Tests

Run them with `uv run pytest` (19 tests, about 35 s, no network). `-x -vv` stops at the first failure with details.

| File | Covers |
|---|---|
| `tests/conftest.py` | Builders for synthetic CAISO-shaped zips (LMP in both layouts, SLD_FCST, Atlas CSVs, OASIS error XML) and a `cfg` fixture with a temp `data_dir` and the window disabled |
| `tests/test_units.py` | DST day lengths and HE labels; overnight and daytime (default) windows; payload classification (good zip, 1000, 1015, 1004, rate-limit page, 503, truncated zip); LMP parsing in both layouts on a fall-back day; validation rejects incomplete days and bad component sums; load parsing; manifest seeding idempotency, recovery and permanent failure |
| `tests/test_pipeline.py` | Offline end to end: synthetic long data + Atlas + price map → node registry (scope, order, centroid, demand area) → wide Parquet + CSV (25-hour day, null load for generator and hub, repeated area load); `ldf_share` method |
| `tests/test_collect.py` | Collector loop with a fake OASIS: runs to completion and is idempotent; stop + resume; transient failures retried; archive listing cache fallback; listing outage → deferral with zero attempts used → recovery |

Live checks, not part of `pytest`: `scripts/sample_oasis.py` (no AWS) and `scripts/sample_s3.py` (AWS).

**Adding a test:** build inputs with the `conftest.py` helpers. For network behavior, swap `Collector.oasis` for a
fake object with a `fetch(params)` method, or monkeypatch `BulkArchive._search` / `BulkArchive.download`, as in
`test_collect.py`.

---

## 15. Extending the project

| Change | Where |
|---|---|
| Add a price component to the wide files | `output.price_fields` (config only) |
| New OASIS report | Add a params builder in `oasis.py`, a unit kind in `build_seed` + `_do_<kind>` + `KIND_ORDER` in `manifest.py`, a parser in `parse.py`, and a `Layout` path |
| Different market (e.g. real-time) | New query builders and a separate unit kind. Keep the long schema; adjust `validate_lmp_day` (interval counts) and `build_wide` (`_hours`). |
| New node scope rule | `nodes.build_node_registry` (the `membership` / `in_wide` expressions) plus a config value in `config.py` |
| New load method | `config.LoadCfg.method` literal + `_fill_node_load` (the `share` array) |
| Extend the years past 2025 | Change `end_year`. **Revisit the scope:** EDAM (2026) prices non-CAISO nodes. Check `node_scope.json`. |
