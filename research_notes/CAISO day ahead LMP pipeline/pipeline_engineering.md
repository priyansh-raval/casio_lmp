# Pipeline Engineering: Resumable, Memory-Bounded Collection of 10 Years of Hourly Nodal Prices into Wide ML Time Series

Scope note: these notes cover general engineering patterns. CAISO-specific details (OASIS query names, node counts, demand sources) belong to other research notes; they appear here only where they affect engineering choices. Each finding is labelled as either a documented fact with a source, or an inference/opinion. Some sources were read in full during this session ("fetched"). Others are cited from search-result summaries only, and these are marked "(search summary)".

Reference sizes used throughout (arithmetic, not sourced): 2016-01-01 through 2025-12-31 is 3,653 days, which is 87,672 hourly UTC rows. The node count N is uncertain (roughly 5k–10k+ CAISO-grid pricing nodes over the decade; see the CAISO notes). With 5 price fields per node (LMP, energy, congestion, loss, GHG) plus demand columns, the wide table has about 5N–7N columns, so about 25,000–70,000 columns if N = 5,000–10,000.

---

## 1. Resilient HTTP downloading (retry/backoff/jitter, 429/5xx, errors inside a 200, timeouts, circuit breaking, rate limiting, validation)

### Takeaway
Retry at two levels. Use tenacity (or urllib3 `Retry`) with capped exponential backoff plus jitter for transient faults on each request. Above that, a run-level "outage pause" (a circuit breaker) sleeps for minutes when many work units fail in a row. Treat an HTTP 200 as untrusted until the zip opens, it contains a CSV and not an XML error file, and the row count looks plausible. Enforce a fixed minimum interval between requests (gridstatus uses 5 s by default for CAISO).

### Cited Findings
- tenacity primitives (fetched): `wait_exponential(multiplier=1, min=4, max=10)`; `wait_random_exponential(multiplier=1, max=60)`, which the docs recommend when several processes compete for a shared resource; waits can be added together (`wait_fixed(3) + wait_random(0, 2)`) or chained (`wait_chain`); stop conditions combine with `|` (`stop_after_delay(10) | stop_after_attempt(5)`); `retry_if_exception_type(IOError)`; `retry_if_result(predicate)` retries based on the return value; `before_sleep_log(logger, logging.DEBUG)` logs only failures that will be retried; `reraise=True` re-raises the original exception, and otherwise `RetryError` is raised when attempts run out — [tenacity docs](https://tenacity.readthedocs.io/en/latest/)
- `wait_exponential_jitter` was not documented on the page fetched, so its parameters are unverified here — [tenacity docs](https://tenacity.readthedocs.io/en/latest/)
- urllib3 `Retry` defaults and formula (fetched): `total=10`; `backoff_factor=0` (backoff disabled by default); sleep = `backoff_factor * 2**(previous_retries)`, capped at `backoff_max` (default 120 s), plus `random.uniform(0, backoff_jitter)` if `backoff_jitter` > 0; `status_forcelist` must be set explicitly (default None); `respect_retry_after_header=True` applies to `RETRY_AFTER_STATUS_CODES = {413, 429, 503}`; `raise_on_status=True`; GET is in the default `allowed_methods` — [urllib3 Retry reference](https://urllib3.readthedocs.io/en/stable/reference/urllib3.util.html)
- gridstatus's CAISO client by default sleeps 5 seconds before returning, "to avoid hitting rate limit in regular usage" (search summary of source code) — [gridstatus caiso source](https://opensource.gridstatus.io/en/v0.28.0/_modules/gridstatus/caiso.html)
- OASIS returns errors inside the payload. The LLNL ISO-DART client parses `<m:ERR_CODE>` and `ERR_DESC` from returned XML and handles a separate "bad zip" case (search summary) — [ISO-DART caiso module](https://software.llnl.gov/ISO-DART/_modules/lib/iso/caiso.html)
- The OASIS API returns a ZIP containing CIM XML (`resultformat=5`) or CSV (`resultformat=6`) (search summary) — [CAISO OASIS API spec](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- CAISO enforces a "Global Rate Limit … by namespace: WS, OASIS, and ADS" and references a "Rate Limits and AUP Implementation v3.0" spec on developer.caiso.com. The OASIS-specific threshold was not seen (search summary) — [CAISO Application Delivery Resiliency Forum, Jan 2024](https://www.caiso.com/documents/presentation-applicationdeliveryresiliencyforum-20240131.pdf)

### Inferences
- Recommended request layer (opinion):
  - Use one `requests.Session` (or `httpx.Client`) with an explicit `(connect, read)` timeout such as `(10, 120)`. OASIS zips can be slow to generate, so use a long read timeout.
  - Do not stack urllib3 `Retry` and tenacity on the same exceptions, because the attempt counts multiply. Use urllib3 `Retry(total=0)` or skip it, and put all logic in one tenacity decorator: `retry=retry_if_exception_type((Timeout, ConnectionError, TransientHTTP, OasisTransientError, BadZipFile))`, `wait=wait_random_exponential(multiplier=5, max=300)`, `stop=stop_after_attempt(6) | stop_after_delay(1800)`, `before_sleep=before_sleep_log(log, WARNING)`.
  - Map 429/502/503/504 to a retryable exception and honor `Retry-After` when present. Map other 4xx to a permanent failure.
- Validate each payload with a pure function such as `classify_payload(bytes) -> Ok(df) | NoData | Transient | Permanent`:
  1. `zipfile.ZipFile(io.BytesIO(b))`. A `BadZipFile` means transient: retry.
  2. `zf.testzip()` must return None (CRC check).
  3. If the archive holds `*.xml` instead of `*.csv`, parse `ERR_CODE` and `ERR_DESC`. Classify "no data for the requested period" as NO_DATA, and rate-limit or "too many requests" codes as transient with a long sleep. The exact codes are in the CAISO notes or spec, not verified here.
  4. Parse the CSV with an explicit dtype map.
  5. Check row counts against what is expected: for one trading day, (number of hours in that day: 23, 24 or 25) × (number of nodes × components returned), within a tolerance, because node lists change.
- Rate limiting: use a simple token or min-interval limiter (`time.monotonic()`; sleep `max(0, last + min_interval - now)`) shared by all requests in the process. Run one process and one concurrent request against OASIS. Parallelism buys little against a shared rate limit and raises ban risk. Make `min_interval_s` configurable, with a default of 5 s to match gridstatus.
- Circuit breaker (opinion): count consecutive failed work units. After K failures (for example 5), log "outage suspected" and sleep for an exponentially growing pause (5, 10, 20 minutes, capped at 60). Probe with one unit, and reset on success. Never mark units "failed permanently" during a suspected outage. Leave them "pending" with an incremented `attempts` field.

### Gaps
- The official OASIS rate-limit threshold and the exact error codes for "rate limited" vs "no data" were not verified. The Rate Limits and AUP v3.0 document on developer.caiso.com was not fetched.
- `wait_exponential_jitter` signature not verified from docs in this session.

---

## 2. Resumability and idempotency (work units, manifest store, atomic writes, checkpoints, partial-chunk detection, status tracking)

### Takeaway
Make the unit of work deterministic, such as (query, trading_date) or (query, trading_date, node-batch). Record each unit's state in a single-writer SQLite manifest with statuses `pending / running / complete / no_data / failed`. Write every output file as temp file + fsync + `os.replace`. Only after the replace, mark the unit complete in the same logical step, and record its row count and checksum. On restart, reset `running` to `pending`, then re-verify a sample of `complete` files.

### Cited Findings
- SQLite WAL mode: "readers do not block writers and a writer does not block readers"; it is "significantly faster in most scenarios" and uses "many fewer fsync() operations" (fetched) — [SQLite WAL](https://www.sqlite.org/wal.html)
- WAL caveat: "All processes using a database must be on the same host computer; WAL does not work over a network filesystem" (fetched) — [SQLite WAL](https://www.sqlite.org/wal.html)
- With `synchronous=NORMAL` in WAL, "transactions are no longer durable and might rollback following a power failure or hard reset" (fetched) — [SQLite WAL](https://www.sqlite.org/wal.html)
- A rare WAL-reset corruption bug affects releases 3.7.0–3.51.2 when two or more connections write or checkpoint at the same instant. It is fixed in 3.51.3 and backported to 3.44.6 and 3.50.7 (fetched) — [SQLite WAL](https://www.sqlite.org/wal.html)
- `os.fsync`: for a buffered Python file, "first do `f.flush()`, and then do `os.fsync(f.fileno())`" to make sure all buffers reach disk (fetched) — [Python os docs](https://docs.python.org/3/library/os.html)
- `SLURM_RESTART_COUNT` "will be set to the number of times the job has been restarted", and `--requeue` makes the batch job "eligible for requeuing" (fetched) — [sbatch man page](https://slurm.schedmd.com/sbatch.html)

### Inferences
- Manifest choice (opinion): SQLite beats JSON files (no atomic multi-key updates, and you must rewrite the whole file) and marker files (thousands of tiny files on a shared cluster filesystem are slow, and they cannot hold attempts or errors).
  - Cluster home and project directories are almost always NFS or GPFS/Lustre, where WAL is unsupported. Use `journal_mode=DELETE` (the default rollback journal) with `synchronous=FULL`, and keep one writer process (the collector).
  - Alternatively, keep the SQLite file on node-local disk and copy it back. This is riskier if the job is killed.
- Suggested manifest schema (opinion): `units(unit_id TEXT PRIMARY KEY, query TEXT, trading_date DATE, status TEXT CHECK(status IN ('pending','running','complete','no_data','failed')), attempts INT, last_error TEXT, rows INT, n_nodes INT, n_hours INT, sha256 TEXT, path TEXT, started_at, finished_at, job_id TEXT)`. Seed every unit for the configured years at startup with `INSERT OR IGNORE`, so re-runs and changing the year range in config are idempotent.
- Status semantics:
  - `no_data` is a terminal success and must be distinguished from `failed`. Example: a query that did not exist before some date, such as GHG components before their introduction.
  - `failed` means it exceeded `max_attempts` across runs. A separate `--retry-failed` CLI flag resets these.
  - "Complete" for a year means every unit is `complete` or `no_data`.
- Atomic write recipe: write to `path.with_suffix('.tmp.<pid>')` in the same directory, so the rename stays on one filesystem. Then flush, fsync, `os.replace(tmp, path)`, and fsync the directory where supported. Only then update the manifest. At startup, delete stray `*.tmp.*` files.
  - `os.replace` atomicity on POSIX within one filesystem is standard documented behavior, but the docs entry was truncated in the fetch.
- Detecting partial or corrupt chunks on resume:
  - Unit marked complete but file missing: reset to pending.
  - File exists but the manifest row is not complete (crash between replace and commit): re-validate the file (parquet footer readable, row count matches) and adopt it, or delete and redo.
  - Optionally do a periodic "audit" pass that opens each Parquet footer (`pq.ParquetFile(p).metadata.num_rows`), which is cheap.
- Idempotency of derived outputs: wide files are a pure function of (raw long data, node registry, config). Rebuild a month or year file whenever any input unit's `finished_at` is newer than the output's build time, recorded in a `builds` table.

### Gaps
- No single authoritative "idempotent pipeline" guide was fetched. Recommendations here are standard practice, not cited benchmarks.
- `os.replace` exact doc text not retrieved (fetch truncated).

---

## 3. Raw storage format (zip vs normalized Parquet, compression, file sizes, layout and partitioning)

### Takeaway
Keep two layers. (a) Optionally keep the raw OASIS zip, byte for byte, for provenance and re-parsing. (b) Store a normalized long-format Parquet file, one per (query, trading_date), compressed with zstd, under Hive-style `year=YYYY/month=MM/` directories. Compact to one file per month once a month is complete, so the cluster filesystem doesn't fill with tiny files.

### Cited Findings
- pyarrow `ParquetWriter` defaults (fetched): `compression='snappy'`; `compression_level=None` (Arrow picks the level); `use_dictionary=True`; `write_statistics=True`; `data_page_size` 1 MiB; `max_rows_per_page` 20,000; `version='2.6'` (needed for nanosecond timestamps); `store_schema=True` (Arrow schema kept in `ARROW:schema` metadata); `write_page_index=False`; `use_content_defined_chunking=False` (experimental) — [pyarrow ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)
- zstd is one of the supported codecs (`'ZSTD'`) — [pyarrow ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)

### Inferences
- Long schema (opinion): `interval_start_utc: timestamp[us, UTC]`, `node_id: dictionary<int32, string>` (or `string`; Parquet dictionary encoding compresses repeated IDs well), `lmp, energy, congestion, loss, ghg: float64` in the raw layer (keep source precision), `market_date: date32`, `hour_ending: int8`, `opr_interval: int8`, and a `source_file`/`unit_id` column for lineage.
  - Pivot all components into columns per row rather than keeping CAISO's one-row-per-component (`LMP_TYPE`) layout. That cuts rows 5× and makes the component-sum check a row-wise operation.
- Size estimate (arithmetic): one day × ~6k nodes × 24 h is about 144k rows × ~7 numeric columns. With zstd that is likely a few MB per day file and around 100 MB per month after compaction. Common guidance targets ~100 MB–1 GB per Parquet file and row groups of ~128 MB+, but this was not verified from a source this session.
- Compression: zstd (level 3, the library default) usually beats snappy on size for numeric data at similar read speed, and storage on shared clusters is quota-bound. Make it configurable (`snappy|zstd|lz4|none`).
- Raw zip retention: storing zips (~MB/day) costs ~10–30 GB over 10 years. Make it configurable (`keep_raw_zip: true`). It is valuable because CAISO occasionally republishes or corrects data, and re-parsing beats re-downloading.
- Layout example: `data/raw/oasis/PRC_LMP/DAM/year=2019/month=03/2019-03-10.zip`; `data/long/lmp_dam/year=2019/month=03/part-2019-03.parquet`; `data/long/demand/...`; `data/wide/...`; `data/meta/nodes.parquet`; `state/manifest.sqlite`; `logs/`.
  - polars `scan_parquet("data/long/lmp_dam/**/*.parquet", hive_partitioning=True)` and DuckDB `read_parquet(..., hive_partitioning=true)` both read this layout. This is general knowledge, not fetched this session.

### Gaps
- No benchmark specific to zstd vs snappy on this data was fetched. Recommended file and row-group sizes are not cited from a primary source here.

---

## 4. Building very wide tables (limits, performance, wide vs long, memory-bounded pivoting, consistent schema, dtypes)

### Takeaway
Parquet can technically hold tens of thousands of columns. Footer metadata grows linearly (~700 bytes and ~5 µs decode per column per row group in parquet-rs), so 30k–70k columns means footers of tens of MB, and the writer needs memory tuning. Keep long format as the canonical store. Build wide files per month (or per year) as a derived product, with a fixed column order taken from a node registry and all-null columns for nodes that are absent. Use float32 for model inputs.

### Cited Findings
- InfluxData benchmark (parquet-rs 51.0.0, Float64 columns, 10 to 100,000 columns, 10 row groups per file) (fetched) — [InfluxData: How good is Parquet for wide tables](https://www.influxdata.com/blog/how-good-parquet-wide-tables/):
  - Each extra column adds about 5 µs of decode time and about 700 bytes of metadata (no stats). Decode throughput is ~100 MB/s of metadata.
  - 1,000 columns: 9.1 ms to decode with default stats and 6.9 ms without stats (~30% faster and ~30% smaller).
  - The footer holds row_groups × columns ColumnChunk entries (10 × column_count in the test).
  - At 100,000 columns the default writer ran out of memory, reportedly using >80 GB with an unlimited data-page row count. Setting a data page row-count limit of 10,000 fixed it.
  - The authors conclude metadata overhead is "real but smaller than commonly assumed". They argue Parquet is workable for wide tables with tuned writers, and note writer memory as a practical concern.
- Footer parsing scales linearly with columns × row groups. arrow-rs 57.0.0 shipped a custom Thrift parser that is 3×–9× faster at footer metadata parsing (search summary) — [Apache Arrow blog, Oct 2025](https://arrow.apache.org/blog/2025/10/23/rust-parquet-metadata/)
- DataFusion notes metadata decoding can bottleneck tables with hundreds or thousands of columns, especially with many small files (search summary) — [DataFusion: Parquet pruning](https://datafusion.apache.org/blog/2025/03/20/parquet-pruning/)
- Parquet community proposals target 10K+ column files (jump table for O(1) column access, FlatBuffers footer). Adoption status was not verified (search summary) — [dev@parquet mailing list](https://mail-archive.com/dev@parquet.apache.org/msg27204.html); [Iceberg dev list on column-split files](https://go.mail-archive.com/dev@iceberg.apache.org/msg10263.html)
- DuckDB `PIVOT dataset ON col [IN (...)] USING agg GROUP BY rows`; the `IN` list restricts which output columns are produced. Missing combinations become `NULL`. The docs page has no memory notes and does not describe output column ordering (fetched) — [DuckDB PIVOT](https://duckdb.org/docs/2.0/sql/statements/pivot.html)
- Polars `DataFrame.pivot` is eager. Lazy pivot requires declaring output columns up front (`on_columns`), because the schema can't be known without running the query. The `columns` parameter was renamed `on` in 1.0.0 (search summary) — [Polars pivot user guide](https://docs.pola.rs/user-guide/transformations/pivot); [LazyFrame.pivot (dev docs)](https://docs.pola.rs/api/python/dev/reference/lazyframe/api/polars.LazyFrame.pivot.html); [DataFrame.pivot](https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.pivot.html)
- The Polars streaming engine (`collect(engine="streaming")`) processes data in batches larger than memory and falls back to in-memory execution for unsupported operations. Pivot support in streaming is not stated (fetched) — [Polars streaming](https://docs.pola.rs/user-guide/concepts/streaming/)
- pyarrow `max_rows_per_page` defaults to 20,000 and is relevant to the writer memory issue above (fetched) — [pyarrow ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)

### Inferences
- Footer estimate (arithmetic from the ~700 B/column/row-group figure; parquet-cpp, which pyarrow uses, may differ):
  - 35,000 columns × 1 row group is about 25 MB of footer per file and ~175 ms to decode. With 12 row groups (one per month in a yearly file) it is about 300 MB of footer, which is bad.
  - So write each wide file with one row group (a month is 672–744 rows; a year is 8,760–8,784 rows). Consider `write_statistics=False`, or statistics only on the time columns, to shrink footers ~30%.
- Memory for the pivot is small at month granularity:
  - Long input for one month is about 744 h × 6k nodes, roughly 4.5M rows × 7 columns, so ~250 MB as float64.
  - Wide output for one month is 744 rows × 35k columns × 4 bytes as float32, about 100 MB.
  - Eager polars `pivot` per month is simple and safely within an 8–16 GB SLURM allocation. A full 10-year wide table in float32 would be about 87,672 × 35k × 4 B ≈ 12 GB uncompressed, so never build it in memory at once.
- Building the fixed schema:
  1. Load `nodes.parquet` (the registry) and sort node IDs deterministically, in lexicographic order.
  2. Build the column list `[time cols…] + [f"{node}__{field}" for node in nodes for field in FIELDS]`.
  3. After pivoting each month, `select` the full list, adding `pl.lit(None, dtype=pl.Float32).alias(c)` for columns that are missing.
  4. Cast to an explicit `pa.schema` and write it.
  - Every file then has identical columns in identical order, so a training loader can concatenate them blindly.
  - Prefer `select` over repeated `with_columns` calls when adding thousands of columns, to avoid per-call overhead. This is opinion.
- Pivot approach: DuckDB `PIVOT … ON node_id IN (<registry list>)` with `SET memory_limit='4GB'; SET threads=…;` is a viable alternative. The `IN` list both fixes the columns and prevents surprise columns. A missing `IN` value most likely yields a NULL column, but that was not confirmed in the docs. Polars eager is simpler to test.
- Separator choice: use a double underscore (`node__lmp`), because CAISO node names contain single underscores (for example `ABC_1_N001`). This is an inference from typical CAISO node naming; verify it in the CAISO notes.
- Wide vs long (opinion): for training, many ML loaders want a dense `[T, N×F]` tensor, so a wide per-month or per-year file maps directly to `np.ndarray`. Long format is better for storage, validation, re-pivoting with a different node subset, and adding fields. Keep long as the source of truth. Make wide an output with options `wide_granularity: month|year` and `node_subset` (all or a list).
- Very-wide alternative (opinion): if column counts exceed ~50k, split wide files by field (`lmp/`, `congestion/`, `demand/`, …), each with N columns. Loaders then read only the fields they need, and each footer is 5× smaller. This matches the "split column groups across files" idea in the Iceberg discussions.
- Dtypes: float32 has about 7 significant digits, which is ample for $/MWh prices (cents resolution up to ±$100k) and MW demand. Halving size matters at this width. Keep float64 in the long raw layer. Store node IDs as strings in metadata only, never as categorical columns in the wide file.

### Gaps
- No benchmark found specifically for pyarrow (parquet-cpp) or polars writing and reading 30k–70k-column files. GitHub issues on polars or arrow very-wide-schema performance were not fetched.
- DuckDB `pivot_limit` setting and its default not confirmed (not in the docs page fetched).
- Whether polars `LazyFrame.pivot` is available in the stable release as of Dec 2026, and its exact signature, was not confirmed (seen in dev docs only).

---

## 5. Recommended output layout for ML training (~87,600 h × thousands of nodes)

### Takeaway
Recommend one wide Parquet file per year: `wide/year=YYYY/caiso_dam_wide_YYYY.parquet`, ~8,760–8,784 rows, one row group, float32, zstd. Optionally split by field. Keep a `nodes.parquet` registry and a long-format store alongside. CSV is optional, per month only, and should carry a size warning.

### Cited Findings
- The footer and per-column overhead findings in section 4 apply here: footer size scales with columns × row groups — [InfluxData](https://www.influxdata.com/blog/how-good-parquet-wide-tables/)
- Polars streaming handles datasets larger than memory in batches (fetched) — [Polars streaming](https://docs.pola.rs/user-guide/concepts/streaming/)

### Inferences
- Per-year vs per-month vs single file (opinion):
  - A single 10-year file has an expensive footer and memory-hostile writes, and it can't be rebuilt incrementally.
  - Per-month gives 120 files, each repeating a ~25 MB footer, so ~3 GB of pure metadata. Too much.
  - Per-year gives 10 files: ~1.2 GB uncompressed float32 each, rebuildable per year, and easy train/val/test splits by year.
  - Recommendation: make the granularity configurable, default `year`. Build year files by streaming monthly pivots into one `pq.ParquetWriter` with a single schema. Each month becomes one row group (12 row groups means ~12× the footer), or concatenate in memory (about 1.2 GB) and write one row group. Choose by `memory_budget`.
- Loading patterns (general knowledge, not fetched):
  - `pl.read_parquet(path, columns=[...])` or `pq.read_table(path, columns=[...])` reads only the requested columns.
  - `.to_numpy()` produces a float32 matrix for PyTorch (`torch.from_numpy`).
  - DuckDB can `SELECT` column subsets from the glob.
  - pandas on 35k columns is slow on DataFrame construction and ops, so convert to numpy early.
- CSV option (arithmetic): one year at 35k columns × 8,784 rows × ~8 chars per value is about 2.5 GB of text per year, ~25 GB for 10 years, losing dtype and NaN fidelity. Offer `output.formats: [parquet, csv]`, where CSV is generated from the Parquet per month. Parquet stays canonical. The test script's sample CSV should use a small node subset.
- Also emit a `wide/_schema.json` (ordered column list plus dtypes) and a `coverage.parquet` (node × month non-null fraction), so training code can filter nodes with sparse history. Nodes that are added or retired over the decade produce long NULL runs.

### Gaps
- No source fetched on PyTorch-specific best practice for very wide tabular Parquet (for example, memory-mapped Arrow IPC/Feather vs Parquet). Arrow IPC (Feather v2) with memory mapping is a plausible alternative output for fast repeated training reads, but no benchmark was retrieved.

---

## 6. Time keys (DST-safe hourly series)

### Takeaway
Use the UTC interval start as the primary key, `interval_start_utc` (timestamp, UTC). Also store `interval_end_utc` and the market's own labels: `market_date` (Pacific trading day), `hour_ending` (1–24, or 1–25 on the fall-back day), and a local-time column with explicit offset (`interval_start_local` in America/Los_Angeles, or a separate `utc_offset_minutes`). Never key on naive local time.

### Cited Findings
- pyarrow `ParquetWriter` with `version='2.6'` supports nanosecond timestamps (fetched) — [pyarrow ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)
- No CAISO-specific DST source was fetched in this research. OASIS returns `INTERVALSTARTTIME_GMT`, `OPR_DT` and `OPR_HR` fields; see the CAISO notes for verification.

### Inferences
- Opinion and standard practice:
  - A UTC key gives a gap-free, duplicate-free, strictly increasing hourly index: 87,672 rows for 2016–2025.
  - Local Pacific time repeats 01:00–02:00 on the November fall-back day (a 25-hour trading day) and skips 02:00 on the March spring-forward day (23 hours).
  - Validate: each `market_date` has 23, 24 or 25 rows exactly as given by `zoneinfo.ZoneInfo("America/Los_Angeles")`, and UTC is contiguous with exactly one row per hour.
- Store tz-aware timestamps as `timestamp[us, tz=UTC]` (microseconds is enough and is widely compatible). Derive features (hour-of-day, day-of-week, holiday) from local time at training time, or emit them as optional columns.
- A synthetic `id` column (row index or `YYYYMMDDHH` in UTC) is cheap and makes joins explicit.

### Gaps
- CAISO OASIS DST conventions (for example how `OPR_HR` 25 is labeled, and whether the HE 2 on the spring-forward day is absent or zero-filled) need verification from CAISO documentation (out of scope here).

---

## 7. Data validation and consistency checks

### Takeaway
Run cheap custom checks after every unit, before marking it complete, plus a full audit per month or year that writes a coverage report. Pandera is a good fit for declarative schema and range checks on polars/pandas frames, but plain polars expressions are enough and add no dependency.

### Cited Findings
- No validation-library docs were fetched this session (pandera, Great Expectations). The checks below are engineering opinion.

### Inferences
- Per-unit checks (raw long, one trading day), with the action to take for each:
  1. Schema: columns, dtypes and non-null keys match expectations. On failure the unit fails as Permanent and the payload is saved for inspection.
  2. Hour count: distinct `interval_start_utc` equals the expected hours for that Pacific date (23/24/25).
  3. Uniqueness: `(interval_start_utc, node_id)` has no duplicates. If CAISO returns exact duplicates, drop them and log. Conflicting duplicates fail the unit.
  4. Completeness: for each node present, all hours are present. Log the share of nodes with gaps. CAISO may legitimately omit nodes on some hours, so warn rather than fail, and record the counts in the manifest.
  5. Component sum: `abs(lmp - (energy + congestion + loss + ghg)) <= tol`. Use tol = $0.01 (rounding), with GHG treated as 0 where absent. Record the max residual. Fail only if more than X% of rows exceed it.
  6. Range: prices within a sanity band (for example −$2,000 to +$5,000/MWh, roughly CAISO's bid floor and soft cap; check the exact current caps in the CAISO notes); demand ≥ 0. Flag outliers, don't clip.
  7. Node count drift: compare with the previous day. A drop of more than 20% is suspicious and should trigger a retry and a warning.
- Per-month or year audit:
  - Coverage matrix of node × month non-null fraction.
  - Count of hours with all-null rows (should be 0).
  - Expected-hours check over the year (8,760 or 8,784).
  - Write a `coverage_report.csv` and a summary to the log.
- "Consistency" definition to propose to the user (opinion):
  - One row per UTC hour.
  - Identical column set and order in every file.
  - A missing value is NaN/NULL, never 0 or forward-filled in stored data. Imputation belongs in training code.
  - Every value traceable to a source unit (lineage column in the long layer).
  - Re-runs produce byte-identical outputs given identical inputs: sort deterministically and avoid writing wall-clock timestamps into data.

### Gaps
- Pandera/polars integration details, version and API not verified this session.
- Official CAISO price cap and floor values not verified here.

---

## 8. Memory and CPU management in Python under SLURM

### Takeaway
Size thread pools to `SLURM_CPUS_PER_TASK` (`POLARS_MAX_THREADS`, `OMP_NUM_THREADS`, `pyarrow.set_cpu_count`, DuckDB `threads`), set them before importing the libraries, and process one month at a time. A SLURM job that exceeds `--mem` is killed by the cgroup, so keep peak RSS well under the request and log it.

### Cited Findings
- `POLARS_MAX_THREADS` must be set "before process start" (before importing polars). After that the pool "cannot be modified". `polars.thread_pool_size()` reports it (fetched) — [polars.thread_pool_size](https://docs.pola.rs/api/python/stable/reference/api/polars.thread_pool_size.html)
- `pyarrow.set_cpu_count(count)` sets "the number of threads to use in parallel operations". `set_io_thread_count` controls the separate I/O pool. The default sizing rule is not stated on that page (fetched) — [pyarrow.set_cpu_count](https://arrow.apache.org/docs/python/generated/pyarrow.set_cpu_count.html)
- `SLURM_CPUS_PER_TASK` is the "Number of cpus requested per task" and `SLURM_MEM_PER_NODE` is the "Same as --mem". `--mem` is "real memory required per node" in MiB by default (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)
- The InfluxData benchmark found writer memory blowup (>80 GB) at 100k columns with an unlimited data-page row count, fixed by limiting it to 10,000 rows per page (fetched) — [InfluxData](https://www.influxdata.com/blog/how-good-parquet-wide-tables/)

### Inferences
- Thread setup (opinion): a tiny `runtime.py` imported first by the entry point:
  - `n = int(os.environ.get("SLURM_CPUS_PER_TASK") or len(os.sched_getaffinity(0)))`
  - Set `POLARS_MAX_THREADS`, `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS` and `ARROW_NUM_THREADS`(?) via `os.environ.setdefault` before importing polars, numpy or pyarrow.
  - Then call `pyarrow.set_cpu_count(n)` and `set_io_thread_count(min(4, n))`.
  - `os.cpu_count()` reports the host's cores, not the cgroup allocation, which oversubscribes shared nodes. Prefer `os.sched_getaffinity(0)` (Linux), or `os.process_cpu_count()` (Python 3.13+).
  - The `ARROW_NUM_THREADS` and `OMP_NUM_THREADS` effect on Arrow was not verified this session.
- The workload is I/O- and rate-limit-bound. Collection needs 1–2 CPUs and ~2–4 GB. The wide-build step needs more memory (~8–16 GB for per-year concatenation at 35k columns). Run them as separate SLURM job types with different `--mem` and `--cpus-per-task`.
- Memory hygiene:
  - Parse CSV with explicit dtypes (polars `read_csv(schema_overrides=…)`, or pyarrow `csv.read_csv` with `ConvertOptions(column_types=…)`).
  - Drop unused columns at parse time (`columns=`), and delete large frames with `del df` after writing.
  - Call `gc.collect()` between months (cheap and helps release Arrow buffers back through the allocator).
  - Avoid pandas `pivot_table` and `object` dtypes on millions of rows. Use polars or DuckDB for reshaping.
  - Use `pa.jemalloc_memory_pool`/`mimalloc` only if fragmentation shows up.
- Memory monitoring:
  - Log `resource.getrusage(RUSAGE_SELF).ru_maxrss` (KiB on Linux) and `psutil.Process().memory_info().rss` after each unit or month.
  - Add a soft guard: if RSS exceeds 80% of `SLURM_MEM_PER_NODE`, flush, `gc.collect()`, and if still high, finish the unit and exit cleanly for requeue.
  - After the job, `sacct -j <id> --format=MaxRSS,Elapsed,State` shows the actual peak (standard SLURM usage, not fetched).

### Gaps
- Exact default thread-count logic for pyarrow (environment variables honored) not confirmed.
- Cornell Tech cluster specifics (cgroup enforcement, node sizes) belong to the cluster research notes.

---

## 9. Logging (structured, rotating, per-run, progress summaries, under SLURM)

### Takeaway
Use the stdlib `logging` with two handlers. (1) A per-run file `logs/collect_<jobid>_<YYYYmmddTHHMMSS>.log`. (2) A cumulative `logs/collector.log` rotated by size (`RotatingFileHandler`, for example 50 MB × 10). Also write to stderr, which SLURM captures in `slurm-%x-%j.out`. Use a line format with UTC timestamps and key=value (or JSON) fields, and emit a progress summary every N units and at shutdown.

### Cited Findings
- SLURM output naming: the default is `slurm-%j.out`; `%A`/`%a` are the array job ID and index; `%x` is the job name; `--open-mode` chooses append or truncate (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)
- `SLURM_JOB_ID` is "The ID of the job allocation" (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)

### Inferences
- Opinion and standard stdlib usage (Python logging docs not fetched this session):
  - Use `logging.Formatter` with `converter = time.gmtime` and the format `%(asctime)sZ %(levelname)s %(name)s job=%(job)s %(message)s`, adding `job` with a `logging.Filter`.
  - Prefer `RotatingFileHandler` over `TimedRotatingFileHandler`. Time-based rotation mid-run makes per-run logs harder to follow.
  - Use one process and one writer. Rotation is not multi-process safe, so never have array tasks share a rotating file. Give each task its own file, keyed by `SLURM_ARRAY_TASK_ID`.
- Log events:
  - Run start: config hash, years, git commit, pending/complete counts.
  - Each unit: unit_id, status, rows, nodes, hours, bytes, seconds, attempts.
  - Each retry: exception, sleep.
  - Outage pause.
  - Window close or signal received.
  - Run end: units done this run, remaining, ETA from the rolling rate.
- Also append one JSON line per finished unit to `logs/units.jsonl`, which can be grepped and plotted. The SQLite manifest stays the source of truth.
- Set `PYTHONUNBUFFERED=1` in the sbatch script so stderr reaches the SLURM .out file promptly.

### Gaps
- Python logging handler docs not re-fetched (standard library behavior stated from general knowledge).

---

## 10. Time-window scheduling and graceful shutdown (start/end clock times, SIGTERM/SIGUSR1)

### Takeaway
Check the configured window (`start: "20:00"`, `end: "06:00"`, `tz: "America/New_York"`, wrap past midnight allowed) before each work unit. When the window closes, a stop signal arrives, or walltime is near, finish the current unit, commit the manifest, and exit with a distinct code. Ask SLURM to send a signal before walltime with `#SBATCH --signal=B:USR1@300`, and handle SIGTERM and SIGUSR1 in Python by setting a flag.

### Cited Findings
- `--signal=[{R|B}:]<sig_num>[@sig_time]`: "When a job is within sig_time seconds of its end time, send it the signal sig_num". The default sig_time is 60 s. `B:` signals "only the batch shell". "The signal may be sent up to 60 seconds earlier than specified" (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)
- `--begin` "tell[s] the controller to defer the allocation of the job until the specified time", and the job becomes eligible "on the next poll following the specified time" (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)
- `--time` resolution is one minute (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)
- `--array=0-15%4` limits simultaneously running array tasks to 4 (fetched) — [sbatch](https://slurm.schedmd.com/sbatch.html)

### Inferences
- Signal handling caveat: with `B:`, only the batch shell gets the signal. If the script runs `python collect.py` as a child without `exec`, bash will not forward it until the child exits.
  - Use `exec python -m caiso_lmp collect ...` as the last line, so Python is the batch shell process.
  - Alternatively, omit `B:` so all job steps are signalled, or use `srun` with a `trap` that forwards the signal.
  - This is standard SLURM and bash behavior, consistent with the `B:` doc text above.
- Python pattern:
  - `stop = threading.Event()`; `signal.signal(SIGTERM, lambda *_: stop.set())`; the same for SIGUSR1 and SIGINT.
  - In the main loop: `while not stop.is_set() and in_window(now) and (deadline - now) > est_unit_time: run_unit()`.
  - Make sleeps interruptible with `stop.wait(timeout)` instead of `time.sleep`, so backoff pauses end immediately on a signal.
  - Track a walltime deadline yourself, from `squeue -h -j $SLURM_JOB_ID -o %L` at start or a `--max-runtime` CLI arg, as a belt-and-braces check.
- Window logic: `in_window(t)` with `ZoneInfo(cfg.tz)`. If start < end, `start <= t.time() < end`; otherwise (wrapping midnight) `t.time() >= start or t.time() < end`. Use tz-aware `datetime.now(ZoneInfo(...))` so DST shifts are handled.
- Daily scheduling options (opinion):
  1. (Recommended) A self-resubmitting job. At window end the program exits with code 0 if all work is done, otherwise code 3. The sbatch wrapper then runs `sbatch --begin=<next 20:00 ET> same_script.sbatch` until done. SLURM `--begin` accepts times like `20:00` or `now+1hour`. Express the time in the cluster's local timezone (check whether the cluster runs on ET).
  2. One long job whose `--time` covers the window (10 h), submitted daily via `scrontab` if the cluster enables it.
  3. Requeue on USR1 (`scontrol requeue $SLURM_JOB_ID`) if `--requeue` is allowed.
  - Avoid a job that sleeps through the day holding an allocation: it wastes shared resources and many clusters' policies forbid it.
- Exit codes: 0 = all units complete; 3 = window closed or signal, work remains; 4 = outage pause exceeded the window; 1 = unexpected error. The wrapper resubmits on 3 or 4.

### Gaps
- Whether the Cornell Tech cluster allows `scrontab`, `--requeue`, or jobs submitting jobs is cluster-policy specific (see the cluster research notes).
- Exact `--begin` accepted time formats were not quoted in the fetched excerpt beyond "specified time".

---

## 11. Configuration (YAML vs TOML, pydantic validation)

### Takeaway
Use one project config file validated by a pydantic v2 model at startup, failing fast with clear errors. TOML is readable through the stdlib (`tomllib`, Python 3.11+) with no extra dependency. YAML needs PyYAML but is friendlier for lists and comments. Either is fine. TOML avoids YAML's implicit typing traps (for example `NO` becoming false, and times like `20:00` parsed as sexagesimal integers by YAML 1.1 parsers).

### Cited Findings
- No configuration-library docs were fetched this session. The tomllib-in-3.11 and pydantic v2 statements are general knowledge, flagged as unverified here.

### Inferences
- Suggested config sections (opinion):
  - `[years] start=2016 end=2025`
  - `[schedule] start="20:00" end="06:00" timezone="America/New_York" enforce=true`
  - `[http] min_interval_s=5 connect_timeout_s=10 read_timeout_s=180 max_attempts=6 max_backoff_s=300 outage_threshold=5 outage_pause_max_s=3600`
  - `[data] markets=["DAM"] price_fields=["lmp","energy","congestion","loss","ghg"] demand=["actual","dam_forecast"] node_filter="all"`
  - `[output] formats=["parquet"] (or ["parquet","csv"]) wide_granularity="year" float_dtype="float32" compression="zstd" compression_level=3 split_by_field=false keep_raw_zip=true`
  - `[paths] root="/path/on/cluster/scratch_or_project" raw="…" long="…" wide="…" state="…/manifest.sqlite" logs="…"`
  - `[resources] max_threads="auto" memory_soft_limit_frac=0.8`
- Pydantic model:
  - `BaseModel` with `model_config = ConfigDict(extra="forbid")` to catch typos.
  - Validators: `start <= end` years; time strings parse via `datetime.time.fromisoformat`; timezone is a valid `ZoneInfo`; formats ⊆ {parquet, csv}.
  - Use `Path` types with `expanduser`.
  - Allow environment overrides (for example `CAISO_ROOT`) via pydantic-settings for cluster vs laptop paths.
- Log the resolved config and its SHA-256 at run start. Store the hash in the manifest's `runs` table so outputs can be tied to config.

### Gaps
- Pydantic, pydantic-settings and tomllib documentation not fetched in this session.

---

## 12. Testing (pytest on synthetic data, live smoke test, HTTP mocking)

### Takeaway
Use three layers:
1. Fast pytest unit tests on synthetic long frames (pivot, schema fixing, DST hour counts, component-sum check, window logic, manifest state transitions, atomic write and crash recovery).
2. HTTP-mocked tests for the downloader (zip-with-CSV, zip-with-XML-error, bad zip, 429/503 then success, timeouts), using the `responses` library for `requests` or `respx` for `httpx`.
3. An opt-in live smoke test (`pytest -m live`, or a `scripts/smoke_test.py`) that pulls 1–2 days for a handful of nodes and writes a sample CSV, without the window or rate limits beyond politeness.

### Cited Findings
- No testing-library docs were fetched this session (responses, respx, vcrpy, pytest).

### Inferences
- Opinion:
  - Build test fixtures by writing small in-memory zips (`zipfile.ZipFile(BytesIO(), "w")`) containing a CSV in OASIS column layout, and an XML error document with `ERR_CODE`/`ERR_DESC`, matching the format seen in ISO-DART's parser.
  - Use tenacity's `wait=wait_none()` override, or inject the wait strategy via config, so retry tests run instantly. Inject a fake clock for window tests.
- DST tests: assert 23 rows for the US spring-forward date and 25 for fall-back (for example 2024-03-10 and 2024-11-03 in America/Los_Angeles), and a contiguous UTC index across both.
- Crash-recovery test: simulate an exception after `os.replace` but before the manifest update, then assert the next run adopts or re-validates the file. Also simulate a stray `.tmp` file.
- Live smoke test: mark it `@pytest.mark.live` and skip by default. Use the same code path as production with a config override (`years=[2024]`, dates=2 days, `node_filter=[~5 nodes]`, `output.formats=["csv","parquet"]`). Assert the expected columns, row count (48 for 2 normal days), no duplicate timestamps, and component sum within tolerance.
- vcrpy-style cassettes can record a real OASIS response once and replay it offline, which is useful for regression tests on the parser. Keep cassettes small, a few nodes only.

### Gaps
- No primary-source comparison of responses vs respx vs vcrpy was gathered. The choice depends on whether the HTTP layer uses `requests` (responses or vcrpy) or `httpx` (respx).
