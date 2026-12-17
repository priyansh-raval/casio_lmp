"""Project configuration: TOML file validated with pydantic."""

from __future__ import annotations

import tomllib
from datetime import time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

PRICE_FIELDS = ("lmp", "energy", "congestion", "loss", "ghg")
LOAD_FIELDS = ("load_actual", "load_da_forecast")


class ProjectCfg(BaseModel):
    data_dir: str = "data"
    start_year: int = 2016
    end_year: int = 2025

    @model_validator(mode="after")
    def _years(self) -> "ProjectCfg":
        if not (2009 <= self.start_year <= self.end_year):
            raise ValueError("need 2009 <= start_year <= end_year")
        return self


class CollectionCfg(BaseModel):
    lmp_source: Literal["s3", "oasis"] = "s3"
    oasis_fallback: bool = True
    keep_raw: bool = True
    oasis_min_interval_s: float = Field(5.0, ge=0)
    request_timeout_s: float = Field(300, gt=0)
    max_attempts: int = Field(6, ge=1)
    backoff_multiplier_s: float = Field(5.0, gt=0)
    backoff_max_s: float = Field(300.0, gt=0)
    max_unit_attempts: int = Field(8, ge=1)
    circuit_breaker_failures: int = Field(5, ge=1)
    circuit_breaker_pause_s: float = Field(600, ge=0)
    circuit_breaker_pause_max_s: float = Field(3600, ge=0)


class WindowCfg(BaseModel):
    enabled: bool = True
    timezone: str = "America/New_York"
    start: str = "08:00"
    end: str = "18:00"
    stop_margin_minutes: int = Field(10, ge=0)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        ZoneInfo(v)  # raises if unknown
        return v

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        time.fromisoformat(v)
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def start_time(self) -> time:
        return time.fromisoformat(self.start)

    @property
    def end_time(self) -> time:
        return time.fromisoformat(self.end)


class AwsCfg(BaseModel):
    bucket: str = "caiso-oasis-s3-prod-groupzips"
    region: str = "us-west-1"
    profile: str = ""
    search_url: str = "https://oasis-bulk.caiso.com/prod/search"
    s3_prefix: str = "DAM_LMP"


class NodesCfg(BaseModel):
    scope: Literal["caiso_ba_plus_aggregates", "caiso_ba", "all", "list"] = "caiso_ba_plus_aggregates"
    include_list: list[str] = []
    exclude: list[str] = []
    caiso_tac_regions: list[str] = ["TAC_NORTH", "TAC_ECNTR", "TAC_SOUTH", "TAC_NCNTR"]
    trading_hubs: list[str] = ["TH_NP15_GEN-APND", "TH_SP15_GEN-APND", "TH_ZP26_GEN-APND"]
    dlap_to_load_area: dict[str, str] = {
        "DLAP_PGAE-APND": "PGE-TAC",
        "DLAP_SCE-APND": "SCE-TAC",
        "DLAP_SDGE-APND": "SDGE-TAC",
        "DLAP_VEA-APND": "VEA-TAC",
    }
    pricemap_url: str = (
        "https://wwwmobile.caiso.com/Web.Service.Chart/api/v3/ChartService/PriceContourMap1"
    )

    @model_validator(mode="after")
    def _list(self) -> "NodesCfg":
        if self.scope == "list" and not self.include_list:
            raise ValueError('nodes.scope = "list" requires nodes.include_list')
        return self


class LoadCfg(BaseModel):
    method: Literal["area_repeated", "ldf_share"] = "area_repeated"
    areas: list[str] = ["CA ISO-TAC", "PGE-TAC", "SCE-TAC", "SDGE-TAC", "VEA-TAC", "MWD-TAC"]


class OutputCfg(BaseModel):
    formats: list[Literal["parquet", "csv"]] = ["parquet"]
    float_dtype: Literal["float32", "float64"] = "float32"
    compression: str = "zstd"
    price_fields: list[str] = ["lmp"]
    load_fields: list[str] = list(LOAD_FIELDS)

    @field_validator("price_fields")
    @classmethod
    def _pf(cls, v: list[str]) -> list[str]:
        bad = set(v) - set(PRICE_FIELDS)
        if bad or not v:
            raise ValueError(f"price_fields must be a non-empty subset of {PRICE_FIELDS}")
        return [f for f in PRICE_FIELDS if f in v]  # canonical order

    @field_validator("load_fields")
    @classmethod
    def _lf(cls, v: list[str]) -> list[str]:
        bad = set(v) - set(LOAD_FIELDS)
        if bad:
            raise ValueError(f"load_fields must be a subset of {LOAD_FIELDS}")
        return [f for f in LOAD_FIELDS if f in v]

    @field_validator("formats")
    @classmethod
    def _fmt(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("output.formats must not be empty")
        return v


class ResourcesCfg(BaseModel):
    max_threads: int = Field(0, ge=0)
    memory_limit_fraction: float = Field(0.8, gt=0, le=1)
    memory_limit_mb: int = Field(0, ge=0)


class LoggingCfg(BaseModel):
    level: str = "INFO"
    rotate_max_mb: int = Field(50, ge=1)
    rotate_backups: int = Field(10, ge=1)


class Config(BaseModel):
    project: ProjectCfg = ProjectCfg()
    collection: CollectionCfg = CollectionCfg()
    window: WindowCfg = WindowCfg()
    aws: AwsCfg = AwsCfg()
    nodes: NodesCfg = NodesCfg()
    load: LoadCfg = LoadCfg()
    output: OutputCfg = OutputCfg()
    resources: ResourcesCfg = ResourcesCfg()
    logging: LoggingCfg = LoggingCfg()

    # Filled in by load_config; not part of the TOML.
    root_dir: Path = Path(".")

    @property
    def data_dir(self) -> Path:
        p = Path(self.project.data_dir).expanduser()
        return p if p.is_absolute() else (self.root_dir / p)


def load_config(path: str | Path) -> Config:
    path = Path(path).expanduser().resolve()
    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    cfg = Config.model_validate(raw)
    # Repository root = parent of the config/ folder (or the config file's folder otherwise).
    cfg.root_dir = path.parent.parent if path.parent.name == "config" else path.parent
    return cfg
