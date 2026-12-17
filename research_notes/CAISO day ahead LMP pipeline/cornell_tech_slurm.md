# Cornell Tech SLURM Clusters and SLURM Patterns for a Long, Resumable, Overnight-Only Download Job

Research date: 2026-12-16. Labels used: **DOCUMENTED (URL)** means a Cornell page states the value. **UNCONFIRMED** means the value is assumed, inferred, or comes only from a search-engine summary. Every Cornell-specific value marked UNCONFIRMED must be checked on the cluster (`sinfo`, `scontrol show partition`, `scontrol show config`, `sacctmgr show assoc user=$USER`, `quota -s`) or with TBE IT before the job scripts are finalized.

## Which SLURM clusters do Cornell Tech researchers use?

### Takeaway
Cornell Tech has no cluster of its own on a tech.cornell.edu page. Cornell Tech researchers are served by the clusters that **TBE IT** (formerly COECIS / Engineering & CIS IT) runs. The most likely target is **Unicorn**, a shared Slurm cluster that TBE IT says supports research "across the Cornell Tech Campus"; the landing page calls it "G2, aka Unicorn". **G3** is the second TBE cluster, but it is GPU-focused with short walltimes, so it is a poor fit for a CPU/network-bound downloader. Cornell CAC clusters (Seneca, Red Cloud, private group clusters) and BioHPC are other options, but nothing ties them to Cornell Tech.

### Cited Findings
- The TBE IT "Computing Facilities" page (last updated August 2025) describes a "Shared Research Cluster" as a community-purchased, community-driven shared cluster "supporting research across the Cornell Tech Campus," Bowers and Duffield Engineering. It cites ~205 servers (85 CPU-only, 120 GPU), ~9,500 CPU cores, 755 GPUs, Ubuntu 24.04 LTS, Slurm, 70 resource owners and 765 community members. It also says "All member-owned nodes are accessible to the full community", with owning groups keeping priority on their own nodes, and gives "10Gb within the data center and uplink to campus backbone network" — [TBE IT Computing Facilities](https://it.coecis.cornell.edu/researchit/facilities)
- The TBE IT "Shared Research Clusters" landing page lists exactly two clusters: "G2, aka Unicorn" (docs at /researchit/unicorn/) and "G3" (docs at /researchit/g3/). Support is through a TDX ticket (https://tdx.cornell.edu/TDClient/66/Portal/Home/) — [TBE IT Research Clusters](https://it.coecis.cornell.edu/researchit/researchcluster/)
- The old G2 documentation URL (https://it.coecis.cornell.edu/researchit/g2cluster/) and the G2 FAQ URL now return HTTP 404 (fetched 2026-12-16). Search-engine snippets of the old page said G2 was "an Ubuntu 20.04 replacement for the graphite cluster" and that a group had to "purchase an NFS server and a compute node" to join. This is historical and UNCONFIRMED for today — [old G2 page (404)](https://it.coecis.cornell.edu/researchit/g2cluster/)
- The cluster FAQ still uses both names. It gives `unicorn-login.coecis.cornell.edu` for login and `g2-login.coecis.cornell.edu` as the VS Code host, and describes preemption under the "G2" heading — [TBE IT Cluster FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- G3 is "a shared research GPU cluster". Groups get guaranteed GPU allocations through a QoS, and idle GPUs are shared with the community — [TBE IT G3](https://it.coecis.cornell.edu/researchit/g3/)
- Cornell CAC runs Seneca, a GPU (H100) Slurm cluster that was in early user beta, with access through a CAC project. CAC also runs several private group clusters (capecrystal, pool, yuegroup, keuka, Hopper) — [CAC Seneca](https://portal.cac.cornell.edu/techdocs/clusters/seneca); [CAC Slurm guide](https://portal.cac.cornell.edu/techdocs/clusterinfo/slurm)
- CAC's private clusters schedule "by CPU, not by node", and Slurm counts each physical core as two CPUs on CAC's typical configurations (source: search-result summary of the CAC Slurm page; not fetched directly) — [CAC Slurm guide](https://portal.cac.cornell.edu/techdocs/clusterinfo/slurm)
- BioHPC runs a SLURM-managed BSCB cluster (search snippet only) — [BioHPC BSCB SLURM](https://biohpc.cornell.edu/lab/cbsubscb_SLURM.htm)

### Inferences
- Default target for the pipeline: **Unicorn (G2)**, partition `default_partition`. Fallbacks, in order: a faculty group partition on Unicorn if the advisor owns nodes; then CAC Red Cloud (a VM gives full control over cron and the network, with no walltime); then CAC or BioHPC.
- Which cluster the user's lab actually uses cannot be told from public docs. The developer should make the partition, account, QOS and login host configurable and **ask the user** which cluster or group they belong to.
- "G2" and "Unicorn" seem to be the same system after a rebuild on Ubuntu 24.04 / Slurm v25. TBE's own landing page says "aka", but no page states the migration outright.

### Gaps
- No page confirms that Cornell Tech (NYC) students and researchers can get Unicorn accounts without belonging to a node-owning group. The FAQ says first-time users must "request an account" and wait for a "Welcome to Unicorn" email, but eligibility is not stated.
- No Cornell Tech-specific (it.tech.cornell.edu) research-computing page was found.

## Unicorn / G3 specifics: login hosts, partitions, walltime, CPU/memory, account/QOS, limits, fair-share

### Takeaway
Unicorn documents its login host, partitions, defaults (4 h, 1 CPU, 1 GB RAM) and a preemption hierarchy. It documents **no** maximum walltime, maximum CPU/memory, account/QOS requirement, job-array limit or fair-share policy. Every job must name a partition, and low-priority jobs can be preempted, so the job must be requeue-safe.

### Cited Findings
**Unicorn (G2)**
- Login: `ssh netid@unicorn-login-01.coecis.cornell.edu`, "from on-campus or Cornell VPN" with a Cornell NetID and password (DOCUMENTED) — [Using the Unicorn Cluster](https://it.coecis.cornell.edu/researchit/unicorn/)
- The FAQ gives a different alias, `unicorn-login.coecis.cornell.edu`, and `g2-login.coecis.cornell.edu` for VS Code. "The only officially supported method for accessing Unicorn is via SSH terminal using your NetID credentials." (DOCUMENTED) — [Cluster FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- Scheduler and OS: SchedMD Slurm (listed as v25) on Ubuntu 24.04 (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Partitions (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/); [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/):
  - All jobs, interactive ones included, **must specify a partition**. Users should submit to the lowest priority they need.
  - `default_partition`: low priority, for CPU and/or GPU jobs, can use any node. "Jobs in this partition are the most likely to be preempted."
  - `gpu`: medium priority, GPU jobs only. It preempts `default_partition` jobs on GPU servers.
  - Group partitions (e.g., `-p garg`): high priority, run only on the owning faculty's servers, and preempt low- and medium-priority jobs. They "cannot preempt other jobs already running in the same priority partition."
  - Interactive partitions follow the pattern `<partition>-interactive`.
  - Preemption: the docs recommend submitting with `--requeue` so a preempted job is resubmitted (example: `sbatch --requeue test-gpu.sub`).
- Defaults when nothing is specified: **4-hour time limit, 1 CPU, 1 GB RAM, `default_partition`**. "Jobs that reach their time limit (e.g., 4 hours by default) will be stopped." Time format is `HH:MM:SS` or `D-HH:MM:SS`. Memory is in MB, with optional K/M/G/T suffixes (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/); [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- Maximum walltime: **not stated**. The FAQ only shows `-t 2-00:00:00` ("2 days") as an example (UNCONFIRMED max) — [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- GPU per job: "up to the number of GPUs available on a single node, which is currently 8 GPUs per node" (DOCUMENTED; not needed here) — [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- Script conventions from Unicorn's own example: no blank lines between the top of the script and the last `#SBATCH` line; use full paths to scripts; `--mem=2000` is per node; `-n 1 --cpus-per-task=1` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Monitoring commands given: `squeue --me`, `squeue -l`, `scancel <jobid>`, `sinfo`, `sinfo -o "%30N %10c %15m %30G"` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Specify memory, CPU, GPU, partition and time limit accurately "to avoid termination by scheduler" (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)

**G3** (for comparison; not recommended)
- Login hosts: `g3-login-01.coecis.cornell.edu` and `g3-login-02.coecis.cornell.edu`. Default partition `g3` is a "low-priority, preemptable queue, with short wall-times". Groups submit with `--qos={account}`. Max walltimes: g3 sbatch 1 day; interactive 8 h; group QoS GPU 24 h; scavenger batch 24 h, interactive 8 h. Defaults are 4 h, 1 CPU and 1 GB RAM (DOCUMENTED) — [TBE IT G3](https://it.coecis.cornell.edu/researchit/g3/)

**CAC example** (shows CAC conventions)
- On capecrystal, partitions have a 1-hour default time, e.g., `cpushort` (2 h) and `gpulong` (168 h). "ALL partitions have a QOS ... setup to allow one to submit a lower or higher priority" (search summary, not fetched) — [CAC capecrystal](https://portal.cac.cornell.edu/techdocs/clusters/capecrystal)

### Inferences
- For one overnight window (8 PM–6 AM ET = 10 h), request `--time=09:55:00` or less on `default_partition`. This is longer than the 4 h default but well under the FAQ's 2-day example. The real maximum is UNCONFIRMED: check with `scontrol show partition default_partition | grep MaxTime`.
- `default_partition` is preemptible, so the collector must be **idempotent and checkpointed** (per-chunk completion markers or a manifest), and job scripts should use `--requeue` plus a SIGTERM/USR1 handler that flushes state.
- A single process using a modest thread pool needs few resources: `--cpus-per-task=2–4` and `--mem=4G–8G` are reasonable starting values (UNCONFIRMED; tune with `seff`). Small requests also schedule faster ("large resource requests may take a long time to schedule" — [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)).
- No `--account` or `--qos` appears to be required on Unicorn's `default_partition`, since the examples omit both. G3 uses `--qos`. Keep both as optional config fields that are left empty by default.

### Gaps
- Unicorn's maximum walltime, maximum CPU/memory per job or user, MaxSubmitJobs, MaxArraySize, fair-share/priority weights, and whether `--account` is ever required are all undocumented publicly.
- The cluster's Slurm `JobRequeue`, `KillWait`, `OverTimeLimit` and `PreemptMode` (REQUEUE vs CANCEL) settings are not published. Check with `scontrol show config | egrep -i 'JobRequeue|KillWait|OverTimeLimit|Preempt|Scron|MaxArraySize'`.

## Do compute nodes have outbound internet access (for oasis.caiso.com)?

### Takeaway
No public Cornell TBE page says whether Unicorn or G3 compute nodes can reach the internet. CAC's Seneca keeps compute nodes on private networks with only head and login nodes public, so this is a real risk. Unicorn's login nodes must not be used for long-running work. The pipeline must therefore include a connectivity self-test, and the user should ask TBE IT.

### Cited Findings
- Unicorn, G3 and FAQ pages: internet or proxy access from compute nodes is **not stated** — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/); [G3](https://it.coecis.cornell.edu/researchit/g3/); [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- The facilities page cites "10Gb within the data center and uplink to campus backbone network" — [TBE IT Facilities](https://it.coecis.cornell.edu/researchit/facilities)
- Unicorn's login node policy: "The login node(s) are only designed to support logging into and submitting jobs to the scheduler." Compiling code and building conda environments should happen in a quick interactive job. Resource-heavy processes on the login node are automatically terminated and the user is emailed (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- CAC Seneca: the head and login nodes are connected to the public Internet via 25 Gb ethernet, and compute nodes sit on private networks reached through the login node (search-result summary of the Seneca page; not fetched directly) — [CAC Seneca](https://portal.cac.cornell.edu/techdocs/clusters/seneca)
- BioHPC BSCB: "all compute nodes are available for direct ssh access (from within the Cornell network)" (search snippet only) — [BioHPC BSCB](https://biohpc.cornell.edu/lab/cbsubscb_SLURM.htm)

### Inferences
- The developer should ship a test script, run as a short job, that checks DNS and HTTPS to `oasis.caiso.com` from a compute node. For example:
  `srun -p default_partition -t 00:05:00 --mem=500M bash -c 'getent hosts oasis.caiso.com && curl -sS -o /dev/null -w "%{http_code}\n" --max-time 30 "https://oasis.caiso.com/oasisapi/SingleZip"'`
  Any HTTP status, even 4xx, proves that outbound HTTPS works; a timeout or DNS failure means it does not.
- Honor the standard `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` environment variables. Python `requests` and `httpx` read them by default. No Cornell proxy is documented.
- If compute nodes are blocked, running the downloader on the login node breaks the documented policy. The options are: ask TBE IT for a data-transfer node or an exception; run the light downloader elsewhere (a CAC Red Cloud VM or a lab workstation) and run only the heavier transform/pivot steps under SLURM; or use BioHPC if available. Ask the user rather than assume.

### Gaps
- No source confirms Unicorn compute-node egress, any proxy, or a data-transfer node. The user must ask TBE IT (TDX ticket) or run the test above.

## Software environment: Python, modules, conda, uv, virtual environments

### Takeaway
Unicorn and G3 provide a shared **Anaconda3** install and recommend conda environments in `$HOME`. No Lmod/environment-module system is mentioned. Build environments inside a short interactive job, not on the login node. `uv` is not mentioned, but installing it in `$HOME` should work (unconfirmed).

### Cited Findings
- Anaconda3 lives at `/share/apps/software/anaconda3/`. Run `/share/apps/software/anaconda3/bin/conda init` once, then restart the shell. Example: `conda create -p ~/myenv python=3.12`, then `conda activate ~/myenv` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Other software on Unicorn: Apptainer v1.4.0 at `/share/apps/software/apptainer/1.4.0`, OpenMPI 5.0.7, CUDA 12.8.1/12.0. No module system is mentioned (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- G3 likewise recommends conda environments in your home directory for software not provided (DOCUMENTED) — [G3](https://it.coecis.cornell.edu/researchit/g3/)
- "Please use a quick interactive job to perform any tasks like compiling code or building conda environments", e.g., `salloc --mem=5g --cpus-per-task=2` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- The FAQ says SSH-based tools can fail if the home directory is full or over quota (DOCUMENTED) — [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)

### Inferences
- Recommended setup instructions:
  1. `salloc -p default_partition --mem=4G --cpus-per-task=2 -t 01:00:00` (interactive job).
  2. Either (a) `conda create -p ~/envs/caiso python=3.12 && conda activate ~/envs/caiso && pip install -e .`, or (b) if outbound internet works: `curl -LsSf https://astral.sh/uv/install.sh | sh` to install uv into `~/.local/bin`, then `uv sync --frozen`.
  3. In the sbatch script, activate the env with an absolute path, e.g., `source ~/envs/caiso/bin/activate` or `~/.local/bin/uv run --frozen ...`.
- Support both paths (conda + pip, or uv) in the docs, since uv's availability is UNCONFIRMED. A `requirements.txt` exported from `uv.lock` makes the conda+pip route reproducible.
- Point uv/pip caches (`UV_CACHE_DIR`, `PIP_CACHE_DIR`) at a directory with space, to avoid filling a possibly small home quota.
- Export `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `POLARS_MAX_THREADS` (and pyarrow's CPU count via `pyarrow.set_cpu_count`) set to `${SLURM_CPUS_PER_TASK:-1}`. This keeps pandas/pyarrow/polars within the allocation. `SLURM_CPUS_PER_TASK` is set only when `--cpus-per-task` is specified — [SchedMD sbatch](https://slurm.schedmd.com/sbatch.html)

### Gaps
- Whether `uv` (or outbound access to astral.sh / PyPI) works on Unicorn is undocumented.
- The default system Python version on the nodes (Ubuntu 24.04 ships Python 3.12, but this was not confirmed for the cluster image) is undocumented.

## Storage: home, scratch, project paths, quotas, purge

### Takeaway
Home (`/home/<NetID>`) and group shares (`/share/<DATASERVER>/`) are served from the research group's own NFS server, and quotas exist "for some research groups". Node-local `/tmp` is cleared automatically and `/scratch` is node-local. Long-running output and checkpoints should therefore go to the group share or home, never to `/tmp` or node-local `/scratch`.

### Cited Findings
- Home: `/home/<NETID>` "from the group NFS server". Shared data: `/share/DATASERVER/` (DATASERVER is the group's NFS server). Shared datasets: `/scratch/datasets`. `/tmp` is "auto-monitored and cleared". `/scratch` is local GPU storage and "users manage cleanup". "Disk quotas are in place for some research groups", checked with `quota -s` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- `/tmp` and `/var/tmp` "are limited in size and shared across users on a node". Use a custom `TMPDIR` for large temporary files (DOCUMENTED) — [FAQs](https://it.coecis.cornell.edu/researchit/researchcluster/cluster-faqs/)
- TBE facility-wide storage: "+8 Petabytes on-line storage (NFS/SMB)" (DOCUMENTED) — [Facilities](https://it.coecis.cornell.edu/researchit/facilities)

### Inferences
- Config defaults: `data_root` should be a configurable absolute path, e.g., `/share/<DATASERVER>/<netid>/caiso_lmp` (UNCONFIRMED, since it depends on the group) with `$HOME/caiso_lmp` as a fallback. Set `TMPDIR` to a subdirectory of `data_root`, and write atomically (temp file + `os.replace`) on the same filesystem.
- Ten years of raw OASIS zips plus parquet for thousands of nodes can reach tens of GB. Check `quota -s` before the first run, and the pipeline should check free disk space at startup.
- Node-local `/scratch` and `/tmp` differ between nodes. A requeued job may land on another node, so checkpoints must live on NFS.
- NFS plus many small files is slow. Batch writes per day or month, and avoid one file per node-hour.

### Gaps
- Actual quota sizes, purge policy for `/share` or home, backup or snapshot policy, and whether a user without a group NFS server gets a home directory are all undocumented.

## Daily time-window scheduling with SLURM (8 PM–6 AM US/Eastern)

### Takeaway
There are three viable patterns:
1. **`scrontab`**, if the site enabled it.
2. A **self-resubmitting** job that ends each night by submitting the next one with `sbatch --begin=<next 20:00>`.
3. A wrapper (cron on a personal machine) that submits nightly.

Use pattern 2 as the portable default and offer scrontab as optional. In every pattern the Python program must also enforce the window and stop gracefully, using `--signal=B:USR1@300` plus a SIGTERM handler, because walltime and preemption can end the job at any time.

### Cited Findings
**scrontab**
- "scrontab is only available if the ScronParameters=enable option has been enabled in the slurm.conf." Lines starting with `#SCRON` set sbatch options for the next entry only ("Options are always reset in between each crontab entry"). It supports `@daily` and similar shortcuts. User environment variables are ignored and Slurm loads the user's environment on the execution node — [SchedMD scrontab](https://slurm.schedmd.com/scrontab.html)
- "the next job in the series won't be submitted until after the previous job has completed", so runs never overlap. Each job's BeginTime is the next valid cron time. Cancelling a scrontab job cancels all future runs (the line is commented out). `scontrol requeue <job_id>` skips to the next matching time. "Schedules are evaluated in the Slurm controller's timezone"; per-user timezones are not supported — [SchedMD scrontab](https://slurm.schedmd.com/scrontab.html)
- Unicorn docs do not mention scrontab (enablement UNCONFIRMED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)

**sbatch options** — all from [SchedMD sbatch](https://slurm.schedmd.com/sbatch.html):
- `--begin`: accepts `HH:MM[:SS]`, `midnight`, `noon`, `today`, `tomorrow`, `now+<count><units>`, and `YYYY-MM-DD[THH:MM[:SS]]`. "The job will be eligible to start on the next poll following the specified time."
- `--signal=[{R|B}:]<sig_num>[@sig_time]`: "When a job is within sig_time seconds of its end time, send it the signal sig_num". The default is 60 s if `@sig_time` is omitted. "Use the "B:" option to signal only the batch shell". "the signal may be sent up to 60 seconds earlier than specified".
- `--time`: formats include minutes, `MM:SS`, `HH:MM:SS`, `D-HH`, `D-HH:MM`, `D-HH:MM:SS`. "When the time limit is reached, each task in each job step is sent SIGTERM followed by SIGKILL", with the interval set by `KillWait`; `OverTimeLimit` may allow running longer.
- `--time-min`: the scheduler may lower `--time` down to `--time-min` at allocation, which lets a job fill a backfill hole.
- `--deadline`: "Remove the job if no ending is possible before this deadline". Requires `--time` or `--time-min`. Useful so that a night's job that cannot start before about 05:30 is dropped instead of running into the day.
- `--requeue`: makes the job eligible for requeue. On requeue the script restarts from the beginning with the same job ID, and `SLURM_RESTART_COUNT` counts restarts. The cluster default is set by `JobRequeue`. `--no-requeue` forbids it.
- `--dependency=singleton`: "can begin execution after any previously launched jobs sharing the same job name and user have terminated". This prevents two collector instances from running at once. `afterany:<jobid>` is also available.
- `--open-mode=append|truncate`: needed so a requeued job appends to its log.
- `--output` patterns: `%j` job ID, `%x` job name, `%A` array master ID, `%a` array index, `%u` user.
- `--mail-type`: NONE, BEGIN, END, FAIL, REQUEUE, ALL, TIME_LIMIT_50/80/90 (and more).
- `--export`: "SLURM_* variables are always propagated."
- Environment variables: `SLURM_JOB_ID`, `SLURM_JOB_NAME`, `SLURM_RESTART_COUNT`, `SLURM_CPUS_PER_TASK`, `SLURM_SUBMIT_DIR`.

**Requeue and resubmit patterns at other universities**
- UChicago DSI uses `--signal=B:USR1@300` with `--requeue` and notes that the signal is also delivered on preemption — [UChicago DSI cluster](https://cluster-policy.ds.uchicago.edu/using-the-cluster/batch-jobs/)
- Yale traps signal 10 (USR1) in bash and calls `scontrol requeue $SLURM_JOB_ID` — [Yale YCRC checkpointing](https://docs.ycrc.yale.edu/clusters-at-yale/guides/checkpointing/)
- GWDG has self-resubmitting jobs that submit a follow-up job from inside the script (with a dependency) — [GWDG resubmitting jobs](https://docs.hpc.gwdg.de/usage_guide/slurm/resubmitting_jobs/index.html)
- Bash traps run only while bash is not blocked in a foreground child, so the wrapper must run the program in the background, `wait` on it, and forward the signal to the child — [CoreWeave SUNK signals](https://docs.coreweave.com/products/sunk/run_workloads/handle-slurm-signals)
- Unicorn recommends `--requeue` for preemptible jobs — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)

### Inferences (recommended design)
- **Self-resubmitting nightly job** (portable default):
  - Headers: `#SBATCH --job-name=caiso-lmp`, `--partition=default_partition`, `--time=09:50:00`, `--signal=B:USR1@300`, `--requeue`, `--open-mode=append`, `--dependency=singleton`, `--output=logs/%x-%j.out`.
  - Submit initially with `sbatch --begin=20:00 run_collector.sbatch`. If submitted after 20:00, `--begin=20:00` means "today 20:00", which is already past, so the job is eligible immediately. That is acceptable because the program enforces the window itself.
  - The bash wrapper runs `python -m caiso_pipeline.collect --until "06:00 America/New_York" &`, saves the PID, and traps USR1/TERM to forward SIGTERM to Python, then `wait`.
  - On exit, if the manifest says data remains incomplete, the wrapper runs `sbatch --begin=$(next_20:00_ET) "$0"`. Python can compute the next start in `America/New_York` and print it as `YYYY-MM-DDTHH:MM:SS` in the cluster's local time.
  - If the data is complete, the wrapper does not resubmit and logs "COMPLETE".
- **Timezone caution:** `--begin` times and scrontab are interpreted in the Slurm controller's local timezone. Cornell's Ithaca data center is presumably US/Eastern, which matches the requested 8 PM–6 AM ET (UNCONFIRMED; check with `date` on the login node and `scontrol show config | grep -i timezone` if present). To be safe, the Python program should compute window boundaries with `zoneinfo.ZoneInfo(config.timezone)`, which also handles DST.
- **Preemption or requeue outside the window:** a requeued job restarts the script immediately with the same job ID and may land in daytime. At startup, Python must check the window. If it is outside, the program exits 0 and the wrapper resubmits with `--begin` set to the next window start. Alternatively the wrapper can run `scontrol update JobId=$SLURM_JOB_ID StartTime=...`, but that is less portable.
- **Graceful stop:** the program stops starting new requests at `end_time - grace` (e.g., 05:50), finishes or abandons in-flight chunks atomically, flushes the manifest, and exits. The USR1 signal 300 s before walltime is a second line of defense, and SIGTERM (preemption, `scancel`) is a third.
- **`--deadline`**: `--deadline=<today>T05:30` (computed per submission) stops a job that queued all night from starting at 05:59. Optional.
- **scrontab alternative** (only if `scontrol show config | grep -i ScronParameters` shows `enable`):
  ```
  #SCRON -p default_partition
  #SCRON -t 09:50:00
  #SCRON --signal=B:USR1@300
  #SCRON -J caiso-lmp
  #SCRON -o /abs/path/logs/caiso-lmp-%j.out
  0 20 * * * /abs/path/slurm/run_collector.sh
  ```
  Here scrontab handles the nightly resubmission and prevents overlap, and the script must not self-resubmit. Use absolute paths, because the user environment is not inherited.
- **Fallback when neither is acceptable:** cron on a lab machine that runs `ssh unicorn-login-01 sbatch ...` nightly. Submitting is an allowed login-node use, but this needs key-based SSH and VPN.
- Avoid job arrays for this workload. One job with a small internal concurrency limit (e.g., one request every ~5 s to respect OASIS rate limits) is kinder to CAISO and to the scheduler than many parallel array tasks hitting the same API.

### Gaps
- Whether `ScronParameters=enable` is set on Unicorn, and the controller timezone, are both unknown.
- Whether Unicorn's `PreemptMode` is REQUEUE (job restarts automatically) or CANCEL is not published. The FAQ's advice to use `--requeue` suggests REQUEUE semantics, but this is unconfirmed.

## Standard SLURM script conventions, monitoring, and etiquette for network-bound jobs

### Takeaway
Use explicit, accurate `#SBATCH` headers: partition, time, CPUs, memory, job name, output and error with `%x-%j`, append mode, requeue, signal, and optionally mail. Pin thread counts to the allocation. Run Python under `srun` or exec it directly. Monitor with `squeue --me`, `sacct` and `seff`. Keep all work off the login node.

### Cited Findings
- Unicorn's sample script uses `-t 2:00:00`, `--mem=2000`, `-n 1` and `--cpus-per-task=1`, with no blank lines before the last `#SBATCH` and full paths to scripts. Submit with `sbatch --requeue <file>` (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Defaults (4 h, 1 CPU, 1 GB) apply when values are not given, and inaccurate requests risk "termination by scheduler" (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- Login nodes are for login and job submission only. Heavy processes are auto-killed (DOCUMENTED) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)
- `--output` and `--error` patterns (`%x`, `%j`) and the `--mail-type` values are covered in the previous section — [SchedMD sbatch](https://slurm.schedmd.com/sbatch.html)
- Monitoring: `squeue --me`, `squeue -l`, `scancel`, `sinfo` (DOCUMENTED for Unicorn) — [Unicorn](https://it.coecis.cornell.edu/researchit/unicorn/)

### Inferences
- Template header (values UNCONFIRMED except the partition name):
  ```bash
  #!/bin/bash
  #SBATCH --job-name=caiso-lmp
  #SBATCH --partition=default_partition
  #SBATCH --nodes=1
  #SBATCH --ntasks=1
  #SBATCH --cpus-per-task=2
  #SBATCH --mem=8G
  #SBATCH --time=09:50:00
  #SBATCH --signal=B:USR1@300
  #SBATCH --requeue
  #SBATCH --open-mode=append
  #SBATCH --dependency=singleton
  #SBATCH --output=/abs/path/logs/%x-%j.out
  #SBATCH --error=/abs/path/logs/%x-%j.err
  ##SBATCH --account=<group>        # only if required (unconfirmed)
  ##SBATCH --qos=<qos>              # only if required (unconfirmed)
  ##SBATCH --mail-type=FAIL,REQUEUE,TIME_LIMIT_90
  ##SBATCH --mail-user=<netid>@cornell.edu
  set -euo pipefail
  export OMP_NUM_THREADS=${SLURM_CPUS_PER_TASK:-1} OPENBLAS_NUM_THREADS=${SLURM_CPUS_PER_TASK:-1} \
         MKL_NUM_THREADS=${SLURM_CPUS_PER_TASK:-1} POLARS_MAX_THREADS=${SLURM_CPUS_PER_TASK:-1} \
         PYTHONUNBUFFERED=1 TMPDIR=/abs/path/tmp
  ```
  The `--mail-user` line is a placeholder; the real address is the user's choice. Leave `set -e` off around the `wait` that follows a signal, since a trapped signal makes `wait` return a non-zero code.
- After a run, use `sacct -j <jobid> --format=JobID,State,Elapsed,MaxRSS,ReqMem,ExitCode` and `seff <jobid>` to right-size memory and CPU. `seff` availability on Unicorn is UNCONFIRMED.
- Network-bound etiquette: request few CPUs (the job mostly waits on I/O), cap concurrent HTTP requests, and use exponential backoff with jitter on 429/5xx and timeouts. Do not keep an idle allocation spinning in a sleep loop outside the window; exit and resubmit instead. Keep logs on NFS with rotation.
- Python's own collection log (required by the user) should be separate from the SLURM stdout/stderr files, e.g., `logs/collector_YYYYMMDD.log`, and every line should carry `SLURM_JOB_ID` and `SLURM_RESTART_COUNT` for traceability.

### Gaps
- No Cornell TBE page states a policy on network-heavy or external-download jobs, a limit on concurrent outbound connections, or whether `seff` and `sacct` accounting are enabled.
- No published Cornell Tech-specific cluster etiquette document was found beyond the login-node rule above.
