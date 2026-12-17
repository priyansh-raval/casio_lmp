"""Quick connectivity check: can this machine (e.g. a SLURM compute node) reach every data source?"""

from __future__ import annotations

import socket
from datetime import date, timedelta

import requests

from .config import Config
from .oasis import OasisClient, OasisError, prc_lmp_nodes_params


def _line(ok: bool, what: str, detail: str) -> bool:
    print(f"[{'OK ' if ok else 'FAIL'}] {what}: {detail}")
    return ok


def check_all(cfg: Config) -> int:
    print(f"host={socket.gethostname()}")
    results = []

    # 1) OASIS: a tiny named-node query for a recent day.
    day = date.today() - timedelta(days=7)
    try:
        OasisClient(cfg.collection).fetch(prc_lmp_nodes_params(day, day, ["TH_NP15_GEN-APND"]))
        results.append(_line(True, "CAISO OASIS", f"PRC_LMP for {day} downloaded"))
    except (OasisError, requests.RequestException) as e:
        results.append(_line(False, "CAISO OASIS", f"{type(e).__name__}: {e}"))

    # 2) S3 archive listing (public).
    try:
        r = requests.get(cfg.aws.search_url, timeout=60,
                         params={"prefix": cfg.aws.s3_prefix, "startDate": "2016-01-01", "endDate": "2016-01-02"})
        r.raise_for_status()
        results.append(_line(True, "S3 archive listing", f"{len(r.json())} files listed for 2016-01-01..02"))
    except Exception as e:
        results.append(_line(False, "S3 archive listing", f"{type(e).__name__}: {e}"))

    # 3) Price map (coordinates).
    try:
        r = requests.get(cfg.nodes.pricemap_url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        results.append(_line(True, "CAISO price map", f"{len(r.content) / 1e6:.1f} MB"))
    except Exception as e:
        results.append(_line(False, "CAISO price map", f"{type(e).__name__}: {e}"))

    # 4) AWS credentials + S3 reachability (only needed for lmp_source = "s3").
    try:
        import boto3

        sess = boto3.Session(profile_name=cfg.aws.profile or None)
        creds = sess.get_credentials()
        if creds is None:
            results.append(_line(cfg.collection.lmp_source != "s3", "AWS credentials",
                                 "none found (configure ~/.aws/credentials or AWS_* env vars)"))
        else:
            s3 = sess.client("s3", region_name=cfg.aws.region)
            s3.head_object(Bucket=cfg.aws.bucket, RequestPayer="requester",
                           Key=f"{cfg.aws.s3_prefix}/2016/01/20160101_20160101_DAM_LMP_GRP_N_N_v12_csv.zip")
            results.append(_line(True, "AWS S3 bucket", f"{cfg.aws.bucket} reachable with your credentials"))
    except ImportError:
        results.append(_line(cfg.collection.lmp_source != "s3", "AWS", "boto3 not installed (uv sync --extra aws)"))
    except Exception as e:
        results.append(_line(False, "AWS S3 bucket", f"{type(e).__name__}: {e}"))

    print("All required checks passed." if all(results) else "Some checks failed (see above).")
    return 0 if all(results) else 1
