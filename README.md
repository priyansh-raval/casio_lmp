# CAISO Day-Ahead hourly LMP + load collector

Collects CAISO **Day-Ahead Market hourly LMPs** for every CAISO pricing node over a configurable range of years
(default **2016–2025**). It matches each node to hourly **actual load** and **day-ahead forecast load** and writes:

- **Wide hourly time series**, one file per year. Each row is one hour; each node has columns `<node>__lmp`,
  `<node>__load_actual` and `<node>__load_da_forecast`. Parquet by default, CSV optional.
- **Node mapping file** listing each node's ID, type, CAISO area, load area, load share, coordinates and active dates.

It is designed to run unattended for days on a SLURM cluster:
- runs only in a daily window (default 8 AM–6 PM US/Eastern) and resumes where it left off
- survives server outages, rate limits, preemption and time limits
- keeps memory bounded
- logs every unit of work

The research behind the design is in `reports/CAISO day ahead LMP pipeline.md`.

---

## Data sources (and why)

| Data | Source | Notes |
|---|---|---|
| Day-Ahead LMP (all nodes, 2016+) | **CAISO Historical OASIS Data Downloader**: requester-pays AWS S3 bucket `caiso-oasis-s3-prod-groupzips`, one zip per day | The live OASIS API only keeps about the last 39 months (roughly Nov 2023 onward), so older years must come from S3. **Needs your AWS account**; you pay the transfer fee for about 39 GB. |
| LMP gap days / recent days | CAISO OASIS `PRC_LMP` (free) | Used for days missing from S3 (e.g. 2025-04-03 to 04-05), or for everything if `lmp_source = "oasis"`. |
| Load: actual + day-ahead forecast | OASIS `SLD_FCST` (`ACTUAL`, `DAM`), hourly per **TAC area** | **No public per-node load exists.** Node load comes from its area's load (see `[load]` in the config). |
| Node reference data | OASIS Atlas: `ATL_LDF`, `ATL_TAC_AREA_MAP`, `ATL_APNODE`, `ATL_PNODE`, `ATL_PNODE_MAP` | Monthly snapshots, effective-dated. |
| Coordinates | CAISO price-map backend (undocumented JSON) | Current nodes only. Retired nodes have no coordinates (`coord_source = none`). Hubs and DLAPs get their members' centroid. |

## What the outputs look like

`data/output/wide/caiso_da_hourly_<YEAR>.parquet` has 8,760 or 8,784 rows.

**Reference columns:**

| column | meaning |
|---|---|
| `id` | UTC hour start as an integer `YYYYMMDDHH` (unique, sortable) |
| `interval_start_utc`, `interval_end_utc` | the **time key**. Always unique and contiguous, with no daylight-saving gaps or duplicates. |
| `interval_start_local` | the same instant in America/Los_Angeles (CAISO market time) |
| `opr_date`, `opr_hour` | CAISO operating date and hour-ending label as published. HE3 is skipped on the spring-forward day. The repeated fall-back hour is **HE25**. |
| `hour_index` | position of the hour within its operating day, 1..23/24/25 in time order |

**Node columns:** `<node_id>__<field>`, in the fixed order given in `caiso_da_hourly_<YEAR>_schema.json`. Every year
has the same columns.
- Missing values are **null**, never zero or filled.
- Generator nodes and trading hubs have no load area, so their load columns are null.
- Prices are $/MWh and load is MW. Values are float32 by default.
- Price parts (`energy`, `congestion`, `loss`, `ghg`) can be turned on in `[output].price_fields`.

**Node mapping file:** `data/output/nodes/nodes.csv` / `.parquet`

| column | meaning |
|---|---|
| `node_id` | the node's ID |
| `node_kind` | `trading_hub`, `dlap`, `load_pnode`, `gen_pnode`, ... |
| `in_wide`, `wide_order` | whether the node is a column in the wide files, and its position |
| `membership` | why the node counts (or doesn't) as CAISO: `caiso_dlap_load_factor`, `caiso_tac_region`, `configured_trading_hub`, ... |
| `tac_region` | the node's CAISO transmission region |
| `dlap` | the DLAP the node belongs to |
| `demand_area` | the TAC load area used for the node's load columns |
| `ldf_pct` | the node's load distribution factor (its share of DLAP load) |
| `latitude`, `longitude`, `coord_source`, `coord_quality` | coordinates, where they came from, and how precise they are |
| `atlas_eff_start`, `atlas_eff_end` | the node's official effective dates in CAISO's Atlas files |
| `first_seen_dam`, `last_seen_dam`, `hours_present` | the date range and number of hours the node actually has prices |

`node_load_map.*` holds the **effective-dated** node → DLAP → load area table, including load shares.

Also written:
- `output/reports/node_scope.json`: node counts by membership and kind
- `*_summary.json`: coverage per field, and a check that the area loads sum to the CAISO total

The long-format data under `data/long/` is the source of truth: one row per hour × node with all five price parts in
float64. The wide files are rebuilt from it at any time with `caiso-lmp build`.

---

## Prerequisites

| Requirement | Needed for | Notes |
|---|---|---|
| **macOS or Linux** | everything | On Windows, use **WSL2** (Ubuntu) and follow the Linux steps inside it. Native Windows isn't supported: the collector relies on the Unix signal `SIGUSR1`. |
| **Python 3.12** | everything | `uv` installs it automatically. Without uv, install 3.12 yourself (python.org, Homebrew, `apt`, conda). |
| **uv** (recommended) or pip + venv | installing dependencies | uv uses `uv.lock` for exact versions. pip also works (see below). |
| **git** | getting the code | Or copy the folder. |
| **Internet access** to `oasis.caiso.com`, `oasis-bulk.caiso.com`, `wwwmobile.caiso.com` | samples and collection | Not needed for the offline tests. |
| **AWS account + credentials** | only `lmp_source = "s3"` (full 2016+ history) and `scripts/sample_s3.py` | Requester-pays: your account pays the transfer cost for ~39 GB. The AWS CLI (`aws configure`) is the easiest way to store credentials. |
| **Disk space** | full collection | Plan for ~1 TB: ~39 GB of raw zips plus the long Parquet data and outputs. The samples need under 100 MB. |
| **SLURM cluster** (optional) | the full multi-day run | See "Running on the cluster". |

## Setup (any machine)

```bash
# 1. Install uv (one time). macOS alternative: brew install uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Get the code
git clone <repository-url> lmp_data      # or copy the project folder
cd lmp_data

# 3. Create the environment: Python 3.12 + all dependencies (the 'aws' extra adds boto3 for the S3 archive)
uv sync --extra aws

# 4. Check it works: offline tests (~35 s, no network)
uv run pytest

# 5. Optional: live sample from CAISO, no AWS needed (~3 min)
uv run python scripts/sample_oasis.py

# 6. Optional: AWS credentials for the S3 archive, then the AWS sample
aws configure                             # or write ~/.aws/credentials by hand
uv run python scripts/sample_s3.py
```

**Without uv** (plain pip; Python 3.12 must already be installed):

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[aws]" pytest
pytest
python scripts/sample_oasis.py
```

**On the cluster**, run `bash scripts/setup_cluster.sh` inside a short interactive job. It does the same as the
steps above, with a fallback to the cluster's Anaconda Python. See "Running on the cluster".

The `caiso-lmp` command is available as `uv run caiso-lmp ...`, or as plain `caiso-lmp ...` once `.venv` is
activated. Try `caiso-lmp --help`.

## Quick start (local)

```bash
uv sync --extra aws                     # Python 3.12 environment
uv run pytest                           # offline tests (synthetic data, no network)
uv run python scripts/sample_oasis.py   # LOCAL SAMPLE WITHOUT AWS: ~3 min, ~30 polite requests to CAISO
```

`sample_oasis.py` pulls four real days: the 23-hour and 25-hour daylight-saving days and two normal days. It uses
10 nodes (3 hubs, 4 DLAPs, 2 load nodes, 1 generator) and runs the full parse → validate → node map → wide build
path. Outputs:
- `sample_output/oasis/output/wide/sample_oasis_wide.csv`
- `sample_output/oasis/output/nodes/nodes.csv`

**Sample WITH AWS** (after creating an AWS account and running `aws configure`):

```bash
uv run python scripts/sample_s3.py      # downloads 2 full all-node days from S3 (default 2016-01-01 and 2016-11-06)
```

This builds the wide sample with the default node scope. It also reports how many nodes that scope selects and
whether the 2016 archive files have the same layout.

Do not run the full collector locally; it is meant for the cluster.

## Running on the cluster (Cornell Tech / TBE IT "Unicorn" = G2)

The cluster settings in `slurm/*.sbatch` are **unconfirmed** and marked as such: partition `default_partition`,
no account, walltime limits. Check them first:

```bash
scontrol show partition default_partition    # MaxTime, preemption
sacctmgr show assoc user=$USER               # account / QOS requirements
quota -s                                     # storage quota; put the repo (and data/) on group storage with room for ~1 TB of raw + long data
```

1. **Set up** the environment inside a short interactive job (login nodes kill heavy processes):
   ```bash
   salloc -p default_partition -c 2 --mem=4G -t 00:30:00
   bash scripts/setup_cluster.sh       # uv + Python 3.12 (falls back to a venv), then runs the offline tests
   exit
   ```
2. **Check internet access from compute nodes.** This is not documented for Unicorn.
   ```bash
   sbatch slurm/check_env.sbatch       # then read logs/slurm/caiso-lmp-check_<jobid>.out
   ```
   If CAISO or S3 can't be reached from compute nodes, ask TBE IT about outbound access or a proxy before going on.
3. **AWS credentials** (for `lmp_source = "s3"`): run `aws configure`, or put keys in `~/.aws/credentials`. Never
   put them in the repo.
4. **Start collecting:**
   ```bash
   bash slurm/submit_collect.sh        # first job starts at the next 08:00 America/New_York
   ```
   Each daily job stops about 10 minutes before 18:00. If it receives SLURM's time-limit warning, it also stops
   cleanly. It then submits the next day's job if work remains. A job preempted by the cluster is requeued by
   SLURM. `--dependency=singleton` ensures only one collector ever runs at a time.
5. **Monitor progress:**
   ```bash
   squeue -u $USER
   source .venv/bin/activate && caiso-lmp status     # units by status + failures
   tail -f data/logs/collector.log                   # rotating log; data/logs/units.jsonl = one line per unit
   ```
6. **Build outputs** (at any time; days not yet collected are left empty):
   ```bash
   sbatch slurm/build.sbatch            # node files + one wide file per year
   ```

### How it stays robust

- **Units of work.** Every piece of work is recorded in `data/state/manifest.sqlite`:
  - one unit per operating day of LMPs
  - one per month per load series
  - one per month per Atlas report
  - one for the price map

  Each unit's status is `pending`, `complete`, `no_data`, `failed` or `failed_permanent`. Re-running is always
  safe, and changing the years just adds units.
- **Atomic writes.** Every file is written to a temp name, fsynced, then renamed into place, and its unit is only
  marked complete afterwards. A killed job loses at most the unit in progress, and leftovers are cleaned up at
  startup.
- **Retries.**
  - Each request is retried with randomized exponential backoff.
  - OASIS requests are spaced at least 5 s apart.
  - OASIS often signals errors with HTTP 200, so the program classifies every response: rate-limit page,
    XML error code, corrupt zip.
  - After repeated failures it pauses with growing waits.
  - Network failures are retried on later days' runs before a unit is given up as `failed_permanent`.
  - If CAISO's archive listing page is down, the cached listing is used. Years never listed are retried during
    the run, and their days wait as `pending` without using up attempts.
- **Validation.**
  - Each day must have exactly 23, 24 or 25 hours, with CAISO hour labels matching the UTC times.
  - Duplicates that conflict are rejected.
  - LMP must equal energy + congestion + loss + GHG within $0.001.
  - Extreme prices are flagged, not clipped.
  - Load coverage per area is recorded.
  - If CAISO republishes an archive file, it is detected and that day is re-collected.
- **Resources.**
  - Thread pools are sized from `SLURM_CPUS_PER_TASK`.
  - Long data is processed one day at a time.
  - Wide files are filled one month at a time.
  - If memory use passes 80% of the SLURM limit, the job stops cleanly so the next one can continue.

### Exit codes

`caiso-lmp collect` exits with:
- `0`: everything is collected
- `3`: work remains (window ended, signal, memory guard, or retries pending)
- anything else: a crash; see the logs

## Configuration

All settings are in `config/config.toml`:
- years
- LMP source
- run window
- node scope
- load method
- output formats and fields
- resource limits
- logging

Use another config with `--config path` or `CAISO_LMP_CONFIG=path`.

## Known limitations and open items

- **Node load is derived, not metered.** `area_repeated` (default) gives every load node its TAC area's full load.
  `ldf_share` scales it by CAISO's load distribution factor.
- On the fall-back day, CAISO repeats HE2's load value for HE25. It is kept as published.
- The default CAISO node filter (DLAP load-factor membership or a CAISO TAC region) is based on the research, not
  checked node by node. Check `node_scope.json` after the first build.
- Coordinates exist only for nodes in today's price map. Their accuracy is not documented by CAISO.
- Unconfirmed until checked on the cluster:
  - Unicorn's partition, walltime and account rules
  - whether compute nodes can reach the internet
  - whether `scrontab` is enabled (not used)
  - the scheduler's time zone (`sbatch --begin` uses cluster local time)

## Layout

```
config/config.toml        all settings
src/caiso_lmp/            the package (cli, collect, oasis, s3_bulk, parse, validate, nodes, build_wide, ...)
scripts/                  setup_cluster.sh, sample_oasis.py (no AWS), sample_s3.py (AWS)
slurm/                    collect.sbatch (daily, self-resubmitting), submit_collect.sh, build.sbatch, check_env.sbatch
tests/                    offline pytest suite
docs/                     documentation.md (architecture, logs, troubleshooting)
reports/, research_notes/ the research behind the design
```
