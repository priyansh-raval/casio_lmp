# CAISO Demand (Load) Data for 2016–2025 and How to Match It to Pricing Nodes

Method note: findings come from CAISO documents, the gridstatus source code, EIA and PUDL documentation, and a few small live OASIS API probes run on 2026-12-16. The probes were about 13 requests spaced 7 or more seconds apart, not the pipeline. For probe findings the exact query URL is given as the source, so a developer can re-run it. "Probe" means I saw the result myself in the returned CSV. Inferences are kept separate from cited facts.

## 1. Is node-level (Pnode/APnode) load published publicly?

### Takeaway
Actual or forecast MW load per node is **not** published. CAISO does publish **Load Distribution Factors (LDFs)** through the public OASIS master-file query `ATL_LDF`. No login is needed. LDFs give each load Pnode's percentage share of each Default LAP (DLAP), Sub-LAP (SLAP), EIM LAP and Custom LAP. They are effective-dated and history goes back to at least 2016. They are the only public per-node weights for splitting area load among nodes. A fuller LDF report sits behind an NDA.

### Cited Findings
- CAISO's network modeling page says the ISO provides LDFs for pricing nodes that the responsible UDC identifies as serving "more than one retail customer" (Tariff §6.5.10.1.2). The release process uses an affidavit and a report template sent to RDT@caiso.com. — [CAISO Network and resource modeling](https://www.caiso.com/market-operations/network-resource-modeling)
- The same page says "The Load Distribution Factors report can be accessed via Market Modeling Data on the Market Participant Portal", and that "access to Market Modeling Data requires a signed non-disclosure agreement." — [CAISO Network and resource modeling](https://www.caiso.com/market-operations/network-resource-modeling)
- The page does not mention CEII or "nodal load". It publicly posts the FNM schedules, a "Full Network Model Pricing Node Mapping Reference" (06/28/2024) and the LDF affidavit and templates. — [CAISO Network and resource modeling](https://www.caiso.com/market-operations/network-resource-modeling)
- OASIS interface specification v3.04 (12/14/2010), ATLAS section: "Load Distribution Factors (LDFs) – ATL_LDF – Typical Load Distribution Factors that map PNodes to APNodes." — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- **Probe (public, no login):** `ATL_LDF` for 2025-12-01 returned 28,091 rows. Columns: `EFF_START_DT_GMT, EFF_END_DT_GMT, EFF_START_DT, EFF_END_DT, APNODE_ID, PNODE_ID, DIST_FACTOR, SEASON, TIME_OF_USE, DESCRIPTION, COMMENTS, GROUP`. The APNODE prefixes were ELAP (21,798 rows), DLAP (3,389), SLAP (2,179), CLAP (646), MLAP (47) and DC (32). It covered 15,083 distinct Pnodes. Every row had `SEASON`="SEASON" and `TIME_OF_USE`="PeakOffPeak", so each effective period holds a single static factor. — [OASIS ATL_LDF query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- **Probe:** DIST_FACTOR is a percentage. For each DLAP, the factors of one effective period sum to 100.000:
  - DLAP_PGAE-APND: 1,672 Pnodes
  - DLAP_SCE-APND: 307
  - DLAP_SDGE-APND: 294
  - DLAP_VEA-APND: 19
  - DLAP_PACE_NPM: 703
  - DLAP_PACW_NPM: 394

  For several SLAPs the factors are spread across several effective-start dates; for example, SLAP_PGEB is 95.493 + 2.736 + 0.416 + 1.356. This means rows must be combined by effective-date validity, not by matching the same start date. — same query as above
- **Probe:** All 3,389 DLAP Pnodes appear in the `ATL_PNODE` pricing-node list, so they are priced Pnodes. Most carry `LNODE` in their names, for example `106THSO_LNODED1`. — [OASIS ATL_PNODE query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_PNODE&Pnode_type=ALL&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- **Probe (history):** `ATL_LDF` queried for 2016-06-01 returned 12,534 rows. These included 2,127 DLAP rows over DLAP_PGAE, DLAP_SCE, DLAP_SDGE and DLAP_VEA, with effective-start dates from 2009-03-31 to 2016-05-19. Historical LDF vintages are therefore retrievable for the study period. — [OASIS ATL_LDF 2016 query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20160601T07:00-0000&enddatetime=20160602T07:00-0000)
- A CPUC Resource Adequacy methodology document says hourly load can come from CAISO's internal EMS or from OASIS, and that the EMS data is more accurate but confidential (based on a search-result summary; I did not read the full text). — [CPUC RA 2016 Load Forecast Adjustment Methodology](https://www.cpuc.ca.gov/-/media/cpuc-website/files/legacyfiles/r/6442451602-ra-adj-methdology.docx)
- An academic paper notes in general terms that CEII data and power-system models are not publicly available. This is not a CAISO statement. — [par.nsf.gov paper](https://par.nsf.gov/servlets/purl/10494583)

### Inferences
- The public `ATL_LDF` "typical" factors and the NDA-gated "LDF report" seem to be different products. The NDA report probably adds Pnodes that serve a single retail customer, which CAISO withholds without an affidavit. The public LDFs may therefore leave out some single-customer load nodes, or set them to zero.
- LDFs are static shares, so splitting area load by them gives each node a constant fraction of hourly area load. This adds no node-specific information beyond what the area series already has, apart from a scale factor.
- No public dataset gives metered or forecast hourly load at node or substation level for California. FERC 714 and EIA-930 work at planning-area or BA/subregion level (see section 6).

### Gaps
- I found no CAISO document that labels LDFs or nodal load as CEII. CEII status is unconfirmed.
- I did not confirm whether the public `ATL_LDF` set differs in content from the NDA report.
- I did not check FERC Form 714 granularity against a primary source in this session. My understanding is that it gives hourly planning-area demand (PG&E, SCE, SDG&E and others), not nodal load, but this is unverified here.

## 2. What demand data CAISO OASIS publishes (SLD_FCST, ENE_SLRS, Today's Outlook)

### Takeaway
`SLD_FCST` is the main source. It gives **hourly actual load** (`market_run_id=ACTUAL`) and **hourly day-ahead forecast** (`DAM`), plus 2DA, 7DA and RTM 15/5-minute forecasts. It is broken out by **TAC area**: `CA ISO-TAC` (total), `PGE-TAC`, `SCE-TAC`, `SDGE-TAC`, `VEA-TAC`, later `MWD-TAC`, plus WEIM areas. Data back to 2016-01-01 is retrievable today. The limit is 31 days per request, times are in GMT, and the rate limit is enforced.

### Cited Findings
- Spec v3.04: SLD_FCST "Daily posting for the 2-DA hourly forecast and the DAM hourly forecast, Hourly posting for the hourly Actual Demand. Also posts the 2-DA, DAM and Actual Demand by TAC Area." The data items are SYS_FCST_DA_MW, SYS_FCST_2DA_MW, SYS_FCST_ACT_MW ("The actual demand measurement by Hourly basis") and SYS_FCST_5MIN_MW. — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- The OASIS FAQ gives this example query, with market_run_id options "2DA, 7DA, DAM, ACTUAL, RTM": `https://oasis.caiso.com/oasisapi/SingleZip?queryname=SLD_FCST&market_run_id=DAM&resultformat=6&startdatetime=20250415T07:00-0000&enddatetime=20250416T07:00-0000&version=1`. It adds: "[REMINDER: The API uses GMT for its Time Zone]". — [OASIS FAQ](https://www.caiso.com/Documents/OASIS-Frequently-Asked-Questions.pdf)
- **Probe, actual load for 2016-01-01:** the query returned 192 rows, 24 hours × 8 areas: `CA ISO-TAC, PGE-TAC, SCE-TAC, SDGE-TAC, VEA-TAC, NEVP, PACE, PACW`. Columns: `INTERVALSTARTTIME_GMT, INTERVALENDTIME_GMT, LOAD_TYPE, OPR_DT, OPR_HR, OPR_INTERVAL, MARKET_RUN_ID, TAC_AREA_NAME, LABEL, XML_DATA_ITEM, POS, MW, EXECUTION_TYPE, GROUP`. LABEL = "Total Actual Hourly Integrated Load", XML_DATA_ITEM = SYS_FCST_ACT_MW, LOAD_TYPE = 0, and MW values are integers. — [SLD_FCST ACTUAL 2016-01-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000)
- **Probe, DAM forecast for 2016-01-01:** the query returned the same 8 areas. LABEL = "Demand Forecast Day Ahead", XML_DATA_ITEM = SYS_FCST_DA_MW, LOAD_TYPE = 1, and MW values have 2 decimals. — [SLD_FCST DAM 2016-01-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=DAM&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000)
- **Probe, 2025-07-01:** ACTUAL returned 35 TAC_AREA_NAME values and DAM returned 34. Besides `CA ISO-TAC, PGE-TAC, SCE-TAC, SDGE-TAC, VEA-TAC` and the new **`MWD-TAC`**, the list held many WEIM BAAs: AVA, AVRN, AZPS, BANC and its subareas, BCHA (ACTUAL only), BPAT, EPE, IPCO, LADWP, NEVP, NWMT, PACE, PACW, **`PGE`** (Portland General Electric, not PG&E), PNM, PSEI, SCL, SRP, TEPC, TIDC, TPWR, WALC, WALCAEPCO and WALCDSW. — [SLD_FCST ACTUAL 2025-07-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20250701T07:00-0000&enddatetime=20250702T07:00-0000); [SLD_FCST DAM 2025-07-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=DAM&startdatetime=20250701T07:00-0000&enddatetime=20250702T07:00-0000)
- gridstatus maps the vintages as follows:
  - `get_load_hourly` uses market_run_id=ACTUAL and returns `Interval Start, Interval End, TAC Area Name, Load`.
  - `get_load_forecast_day_ahead` uses DAM, with Publish Time set to 9:10 AM PT the day before.
  - `get_load_forecast_two_day_ahead` uses 2DA and `get_load_forecast_seven_day_ahead` uses 7DA.
  - `get_load_forecast_15_min` uses RTM/RTPD and `get_load_forecast_5_min` uses RTM/RTD.
  - All of these use `@support_date_range(frequency="31D")` and a 4 s sleep.
  - The deprecated `get_load_forecast` keeps only `CA ISO-TAC`.
  - The forecast functions return `Interval Start, Interval End, Publish Time, TAC Area Name, Load Forecast`.

  — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- gridstatus config: `demand_forecast` → queryname `SLD_FCST`, version 1, market_run_id ∈ {7DA, 2DA, DAM, ACTUAL, RTM}, execution_type ∈ {None, RTPD, RTD}. ENE_SLRS datasets (version 1, `tac_zone_name: "ALL"`, `schedule: "ALL"`) exist for DAM, HASP, RTM and RUC. — [gridstatus caiso_constants.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso_constants.py)
- Spec v3.04 on ENE_SLRS: "Balanced System Load, Generation, Import and Export per TAC Area, and for CAISO total… DAM Load, Generation, Import and Export Schedules per TAC Area". TOT_LOAD_MW is "MW cleared as Demand in DAM, HASP, RTM, by TAC Area." — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- Spec v3.04, error codes: "1004 Data can be requested for period of 31 days only." "1000 No data returned for the specified selection." — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- FAQ: "The OASIS data retention for the majority of the reports available is the previous 39 months." Range limits vary by report ("One report may limit a user to 1 full day, while another may limit a user to 31 days"). — [OASIS FAQ](https://www.caiso.com/Documents/OASIS-Frequently-Asked-Questions.pdf). **This conflicts with the probes**, which returned SLD_FCST, ATL_LDF and ATL_TAC_AREA_MAP data for 2016 from the live API on 2026-12-16 (see the probe sources above).
- **Probe, rate limiting:** one request sent about 7 s after the previous one finished returned HTML instead of a zip: "CAISO Acceptable Use Policy Violation. Please retry your request after 5 seconds." — observed response to [PRC_LMP DAM grp_type=ALL 1-hour query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&market_run_id=DAM&grp_type=ALL&startdatetime=20251201T20:00-0000&enddatetime=20251201T21:00-0000)
- FAQ on Today's Outlook: "The data provided on OASIS does not directly match the data found on Today's Outlook… Today's Outlook is… Telemetry based, while OASIS is Market output based." — [OASIS FAQ](https://www.caiso.com/Documents/OASIS-Frequently-Asked-Questions.pdf)
- gridstatus `get_load` reads Today's Outlook history files at `HISTORY_BASE/<yyyymmdd>/demand.csv` (column "Current demand"). These are 5-minute, system-wide files with no area breakdown. No earliest date is stated in the code. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- Spec v3.04 revision history: v1.6 (April 2007) "Removed references to TAC area postings on the Forecasted System Demand reports". Later in the same document, SLD_FCST is described as posting by TAC Area, and the probes confirm TAC-area rows. — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)

### Inferences
- In the 2016 probes the CAISO-BAA areas summed to the total: `PGE-TAC + SCE-TAC + SDGE-TAC + VEA-TAC` (plus `MWD-TAC` once it exists) is about equal to `CA ISO-TAC`. The pipeline should check this sum every hour as a consistency test. I did not compute the residual in this session.
- The pipeline should whitelist `{CA ISO-TAC, PGE-TAC, SCE-TAC, SDGE-TAC, VEA-TAC, MWD-TAC}`. Matching on substrings like "PGE" would pull in Portland General Electric (`PGE`) by mistake.
- The 39-month retention statement seems not to apply to SLD_FCST and the ATL master files. The pipeline should still treat old data as possibly purgeable: download it early, cache raw zips, and validate.
- A 31-day window per request gives about 120 requests per market_run_id for 10 years, which is trivial next to the LMP pull. Requests should be spaced at least 5 s apart, and the HTML "Acceptable Use Policy Violation" reply should be detected and treated as retryable.
- ENE_SLRS DAM `TOT_LOAD_MW` (cleared day-ahead demand by TAC area) is a third possible "demand" feature. It is what the DAM actually cleared, including bid-in demand, and differs from the CAISO load forecast.

### Gaps
- Exact start date of `MWD-TAC` in SLD_FCST: absent on 2016-01-01, present on 2025-07-01; the first date was not found.
- Whether OASIS has any missing hours or days in SLD_FCST for 2016–2025 was not measured.
- The current (2020s) OASIS interface specification has a sign-up wall on developer.caiso.com and was not read. The FAQ says it requires a "recognized @domain email address". — [OASIS FAQ](https://www.caiso.com/Documents/OASIS-Frequently-Asked-Questions.pdf)

## 3. Load Aggregation Points (DLAP, SLAP, CLAP) and relation to TAC areas and nodes

### Takeaway
`ATL_LAP` lists 89 LAP APnodes: 6 DLAPs (DPZ), 23 SLAPs (SPZ) and 60 Custom LAPs (CPZ). Load MW is **not** published per SLAP or DLAP in SLD_FCST; only TAC areas get load MW. Each DLAP corresponds by name to a SLD_FCST TAC area: PGAE→PGE-TAC, SCE→SCE-TAC, SDGE→SDGE-TAC, VEA→VEA-TAC. Load Pnodes connect to DLAPs and SLAPs through `ATL_LDF`.

### Cited Findings
- Spec v3.04: "Load Aggregation Point Listing – ATL_LAP – All Load Aggregation Points in CAISO, by type." — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- **Probe:** `ATL_LAP` for 2025-12-01 returned 89 rows with columns `APNODE_ID, APNODE_TYPE, DESCRIPTION, COMMENTS, EFF_START_DT(_GMT), EFF_END_DT(_GMT)`. By type: CPZ 60, DPZ 6, SPZ 23.
  - DLAPs: DLAP_PGAE, DLAP_SCE, DLAP_SDGE, DLAP_VEA (effective 2013-01-03), DLAP_PACE_NPM and DLAP_PACW_NPM.
  - SLAPs include PGCC, PGEB, PGF1, PGFG, PGHB, PGKN, PGNB, PGNC, PGNP (effective 2017-01-01), PGP2, PGSB, PGSF, PGSI, PGST, PGZP, SCEC, SCEN, SCEW, SCHD, SCLD, SCNW, SDG1 and SLAP_VEA (effective 2017-01-01).
  - Most LAPs have effective start 2009-03-31.

  — [OASIS ATL_LAP query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LAP&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- **Probe:** per-node weights are published only through `ATL_LDF`, not MW. SLAP LDF sums are 100% per SLAP, for example SLAP_PGCC with 59 Pnodes, SLAP_SDG1 with 284 and SLAP_VEA with 19 (see section 1). — [OASIS ATL_LDF query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- gridstatus labels locations by prefix only: `-APND` is "AP Node", the three `TH_*` hubs are "Trading Hub", and `DLAP_` is "DLAP". — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)

### Inferences
- The DLAP→TAC-area mapping is a naming correspondence I inferred; I did not find it stated in a CAISO document. TAC areas probably also include load not settled at the IOU DLAPs, such as munis or MWD (which has its own TAC area). DLAP-LDF-weighted shares of `PGE-TAC` load are therefore approximate.
- SLAP-level load would require allocation: TAC load × sum of the SLAP's Pnode LDF shares within the DLAP. CAISO does not publish it directly.
- SLAP effective dates change within 2016–2025 (PGNP and SLAP_VEA start 2017-01-01). The SLAP structure is not constant across the study period.

### Gaps
- No CAISO BPM text was retrieved that defines how DLAP load is related to TAC-area load. The relevant document would be the BPM for Managing Full Network Model, §4.2.2.1 "load model"; it was found but not read. — [BPM Managing FNM v26 redline](https://bpmcm.caiso.com/BPM%20Document%20Library/Managing%20Full%20Network%20Model/Managing%20Full%20Network%20Model%20BPM%20Version%2026_redline.pdf)

## 4. Mapping each pricing node to a demand area (ATL_* master files)

### Takeaway
There are two complementary public maps. **`ATL_LDF`** maps *load* Pnodes (mostly `*LNODE*`) to DLAPs and SLAPs. **`ATL_TAC_AREA_MAP`** maps *generator/branch* Pnodes (mostly `*_N001`, `*_B1`) to high-voltage TAC regions: `TAC_NORTH, TAC_ECNTR, TAC_SOUTH, TAC_NCNTR` plus WEIM `TAC_*`. On the probe date the two maps shared no Pnodes. About 14,800 of the roughly 21,000 Pnodes in `ATL_PNODE` were in neither map, and many of those are WEIM nodes. `ATL_PNODE_MAP` maps Pnodes to trading hubs (NP15, SP15, ZP26), not to load areas.

### Cited Findings
- Spec v3.04 ATLAS list: ATL_PNODE ("All Pricing Node locations"), ATL_APNODE, ATL_LDF, ATL_LAP, ATL_RESOURCE ("List of CAISO Resources and their associated PNode/APNode"), ATL_HUB, ATL_PNODE_MAP ("Map of all PNodes to each Trading Hub APNode"), ATL_AS_REGION_MAP, ATL_RUC_ZONE_MAP, and ATL_TAC_AREA_MAP ("TAC Area – Pnode Mapping… Map of all Pnodes to each Transmission Access Charge Area"). — [OASIS Interface Specification v3.04](https://www.caiso.com/Documents/OASISAPISpecification.pdf)
- gridstatus: `get_pnodes` uses `ATL_PNODE_MAP` (pnode_id=ALL) and renames `APNODE_ID`→"Aggregate PNode ID". `get_pricing_nodes` uses `ATL_PNODE` (Pnode_type=ALL). `get_aggregated_pricing_nodes` uses `ATL_APNODE` (APnode_type=ALL). Docstring: "Effective dates are UTC. OASIS does not report when it published a row." — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py); [gridstatus caiso_constants.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso_constants.py)
- **Probe, `ATL_TAC_AREA_MAP` for 2025-12-01:** 4,480 rows with columns `TAC_AREA_ID, PNODE_ID, DESCRIPTION, COMMENTS, EFF_START_DT, EFF_END_DT, EFF_START_DT_GMT, EFF_END_DT_GMT` and 27 TAC_AREA_IDs. CAISO-internal: TAC_NORTH 1,405, TAC_ECNTR 1,291, TAC_SOUTH 234, TAC_NCNTR 8. WEIM: TAC_PAC, TAC_NEVP, TAC_AZPS, TAC_BPAT and others, plus TAC_SUNZIA (2). Example rows: `CRCKTCOG_7_N001`→TAC_NORTH and `BUCKWND_1_N001`→TAC_ECNTR. — [OASIS ATL_TAC_AREA_MAP query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_TAC_AREA_MAP&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- **Probe, `ATL_TAC_AREA_MAP` for 2016-06-01:** 2,538 rows: TAC_NORTH 1,131, TAC_ECNTR 926, TAC_SOUTH 244, TAC_PAC 158, TAC_NEVP 78, TAC_NCNTR 1. — [OASIS ATL_TAC_AREA_MAP 2016 query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_TAC_AREA_MAP&startdatetime=20160601T07:00-0000&enddatetime=20160602T07:00-0000)
- **Probe, `ATL_PNODE` for 2025-12-01:** 20,965 rows. `PNODE_TYPE` was blank in every row. Columns include `CB_NODE_FLAG` and `MAX_CB_MW`. The earliest EFF_START_DT is 2009-03-31. Overlaps: all 3,389 DLAP Pnodes from ATL_LDF are present; 2,814 of 4,372 ATL_TAC_AREA_MAP Pnodes are present; ATL_LDF-DLAP and ATL_TAC_AREA_MAP share 0 Pnodes; 14,762 active Pnodes are in neither map. — [OASIS ATL_PNODE query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_PNODE&Pnode_type=ALL&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- **Probe:** ATL_LDF includes ELAP rows (21,798), which map WEIM load Pnodes to EIM LAPs. Many Pnodes outside the DLAP set are therefore WEIM load nodes. — [OASIS ATL_LDF query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)

### Inferences
- The TAC region IDs are likely high-voltage TAC regions defined by transmission owner: TAC_NORTH ≈ PG&E area, TAC_ECNTR ≈ SCE, VEA and southern munis, TAC_SOUTH ≈ SDG&E. They do **not** match SLD_FCST area names one-to-one. For example, TAC_ECNTR probably covers both SCE-TAC and VEA-TAC load. This must be checked, for example by comparing coordinates or names against known SCE and VEA substations, before using it to link generator nodes to demand.
- A practical node→demand-area assignment for CAISO-BAA nodes:
  1. Load Pnodes: use the DLAP from ATL_LDF, valid for that date (PGAE→PGE-TAC, SCE→SCE-TAC, SDGE→SDGE-TAC, VEA→VEA-TAC).
  2. Generator/branch Pnodes: use ATL_TAC_AREA_MAP (TAC_NORTH→PGE-TAC, TAC_SOUTH→SDGE-TAC, TAC_ECNTR→SCE-TAC or VEA-TAC with VEA handling to be resolved).
  3. Anything else, such as WEIM nodes, interties and `*-APND` aggregates: mark `demand_area = NULL` with a reason code, or exclude it from the "CAISO-BAA nodes" scope.
- Should generator-only nodes get demand? For an ML dataset, giving them the containing area's load as a regional feature is reasonable. Giving them an *allocated nodal load* is not, because their LDF is 0 or absent.
- Snapshots of `ATL_LDF`, `ATL_TAC_AREA_MAP` and `ATL_PNODE` should be pulled for each month, or at each effective-date change, across 2016–2025 and stored with effective dates. The mapping then becomes time-varying and reproducible.

### Gaps
- No primary CAISO source found defining the boundaries of TAC_NORTH, TAC_ECNTR, TAC_SOUTH and TAC_NCNTR, or the owners they represent.
- I did not test whether ATL_LDF or ATL_TAC_AREA_MAP accept multi-day windows, or what their per-request limits are. Each probe used a 1-day window.
- Node latitude and longitude are not in any ATL_* file seen here; they are out of scope for this note.

## 5. Changes in demand areas across 2016–2025 that affect consistency

### Takeaway
The CAISO-BAA demand areas were `PGE-TAC, SCE-TAC, SDGE-TAC, VEA-TAC` plus the total in 2016. **`MWD-TAC` was added** at some point before mid-2025. The WEIM area list grew from 3 to about 30, but WEIM areas are outside the CAISO BAA. LAP, SLAP and LDF memberships are effective-dated and change many times.

### Cited Findings
- 2016-01-01 SLD_FCST area set: CA ISO-TAC, PGE-TAC, SCE-TAC, SDGE-TAC, VEA-TAC, NEVP, PACE, PACW. — [SLD_FCST ACTUAL 2016-01-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000)
- 2025-07-01 SLD_FCST area set: the above plus MWD-TAC and about 27 more WEIM areas. — [SLD_FCST ACTUAL 2025-07-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20250701T07:00-0000&enddatetime=20250702T07:00-0000)
- SLAP_PGNP and SLAP_VEA have EFF_START 2017-01-01. DLAP_VEA has EFF_START 2013-01-03. — [OASIS ATL_LAP query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LAP&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- The most common LDF effective-start dates in the 2025-12 snapshot were 2025-10-15 (21,991 rows), 2025-08-13 (2,539), 2023-10-04, 2023-11-15, 2024-12-18, 2025-02-12, 2021-03-25 and 2024-03-20. DLAP_PGAE has 1,672 LDF Pnodes in 2025, against about 2,127 DLAP rows across all four DLAPs in the 2016 snapshot. — [ATL_LDF 2025](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000); [ATL_LDF 2016](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20160601T07:00-0000&enddatetime=20160602T07:00-0000)
- The CAISO-internal TAC map grew from TAC_NORTH 1,131 / ECNTR 926 / SOUTH 244 / NCNTR 1 in June 2016 to 1,405 / 1,291 / 234 / 8 in Dec 2025. — [ATL_TAC_AREA_MAP 2016](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_TAC_AREA_MAP&startdatetime=20160601T07:00-0000&enddatetime=20160602T07:00-0000); [ATL_TAC_AREA_MAP 2025](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_TAC_AREA_MAP&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)

### Inferences
- For a series that stays consistent over 10 years, the core demand columns should be the four IOU TAC areas plus the CAISO total, which are present for the whole period. `MWD-TAC` should be added as a column that is null before its start date, with a flag. Treating the total as the sum of the parts would show a level shift when MWD-TAC appears.
- MWD load was probably split out of an existing TAC area (likely SCE-TAC) when MWD-TAC began. SCE-TAC could then show a level break, which a model should be told about through a regime flag. This is unverified.
- Node universe drift is large. Node columns should be built from a time-varying node list, with nulls before a node's start date and after its end date, rather than forcing a fixed set.

### Gaps
- Start date of MWD-TAC and the area it was carved from: not found.
- Whether VEA-TAC definitions changed (for example GridLiance/Valley Electric transfers): not researched.

## 6. Alternatives: EIA-930, EIA-861, CEC, gridstatus

### Takeaway
EIA-930 gives hourly CAISO (CISO) BA demand and BA-level day-ahead forecast from July 2015. CAISO **subregion** demand (PGAE, SCE, SDGE, VEA) starts only on **2018-07-01**, and there are no subregion forecasts. EIA-930 is therefore worse than OASIS SLD_FCST for 2016–2018 and for forecasts. The best uses for EIA-930 are cross-validation and as a fallback.

### Cited Findings
- EIA-930 items: "Demand", "Demand forecast", "Net generation", "Total net interchange", plus demand by subregion "(available for select BAs beginning July 1, 2018)". July 1, 2015 is "the first date of EIA-930 data availability". "Historical data submissions are available via the API and the interactive webpage starting with January 1, 2019" (flat files go back further). — [EIA About the EIA-930 data](https://www.eia.gov/electricity/930-content/about.html)
- EIA-930 time convention: "Hourly data are published using the hour ending time reporting convention… using the local time zone chosen by each BA." The demand forecast is per BA: "Each BA produces a day-ahead electricity demand forecast for every hour of the next day." EIA advises "caution when using these data." — [EIA About the EIA-930 data](https://www.eia.gov/electricity/930-content/about.html)
- PUDL: subregion demand is available for select BAs from 2018-07-01, and different BAs calculate and allocate subregion demand differently. — [PUDL EIA-930 docs](https://docs.catalyst.coop/pudl/en/stable/data_sources/eia930.html); [PUDL subregion demand table](https://data.catalyst.coop/preview/pudl/core_eia930__hourly_subregion_demand)
- Modo Energy splits CAISO into PG&E, SCE and SDG&E sub-areas using CAISO OASIS historical load data. — [Modo Energy, Demand in WECC](https://docs.modoenergy.com/pages/jul-2026/wecc/demand/)
- The CEC publishes "hourly demand forecast files". These are planning forecasts (IEPR), not operational day-ahead forecasts. — [CEC hourly demand forecast files](https://www.energy.ca.gov/files/hourly-demand-forecast-files)
- gridstatus wraps OASIS SLD_FCST (ACTUAL, DAM, 2DA, 7DA, RTM) by TAC area. It is a convenient option, but no earliest date is documented in its code. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)

### Inferences
- Recommended primary source: OASIS SLD_FCST, called directly or through gridstatus `get_load_hourly` and `get_load_forecast_day_ahead`. It covers all of 2016–2025, gives both actual and DA forecast at the same TAC-area level, and comes from the same system as the DAM LMPs.
- EIA-930 CISO demand can serve as an independent check on `CA ISO-TAC` actuals. It needs a time-zone conversion, since EIA uses local hour ending.
- EIA-861 is annual utility sales and of no use for hourly features. It was not researched further.

### Gaps
- FERC Form 714 (hourly planning-area demand) was not verified with a primary source in this session.
- Exact EIA-930 CAISO subregion codes were not confirmed from EIA's reference tables.

## 7. Methods for "each node's demand" and trade-offs for an ML dataset

### Takeaway
No public source gives true nodal load. Recommendation: **(b) store one actual-load and one DA-forecast column per demand area**, which is 5–6 areas × 2, about 12 columns. Add a **time-varying node→area mapping** and the node's **LDF share** in the node metadata file. Optionally derive (c) `allocated_load = area_load × LDF/100` per load node on the fly, rather than storing it per node. Literature on CAISO price forecasting uses system or area load features, not nodal load.

### Cited Findings
- Public per-node weights exist only as ATL_LDF percentage shares of DLAPs and SLAPs (section 1). — [OASIS ATL_LDF query](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=ATL_LDF&startdatetime=20251201T08:00-0000&enddatetime=20251202T08:00-0000)
- The following summaries come from search results; I did not read the full texts.
  - A 2017 ISGT paper forecasts CAISO day-ahead prices at PG&E's DLAP, using historical prices at other nodes, net demand and ancillary service requirements as features. — [ISGT 2017 (UCR)](https://www.cs.ucr.edu/~epapalex/papers/ISGT2017.pdf)
  - An ASU thesis (2019) forecasts hourly CAISO LMPs using load, solar and wind output, fuel prices and aggregated outages as features. — [Vad, ASU thesis](https://keep.lib.asu.edu/system/files/c7/217963/Vad_asu_0010N_19192.pdf)
  - Other CAISO price-forecasting work uses system load, net load or forecasts: PCA on CAISO hourly data, interpretable ML for price spikes, and load, solar and gas forecasts versus hourly LMP. — [arXiv 2412.07787](https://web3.arxiv.org/pdf/2412.07787); [arXiv 2309.06082](https://arxiv.org/pdf/2309.06082v1.pdf); [arXiv 2605.27781](https://arxiv.org/pdf/2605.27781.pdf)
  - Nesti et al. predict nodal prices from grid-wide generation mix and *system* load, validated on SPP, not CAISO. — [CWI paper](https://ir.cwi.nl/pub/28495/28495.pdf)
- "Learning the LMP-Load Coupling From Data: A Support Vector Machine Based Approach" studies how LMPs relate to load patterns. I saw the title only and did not verify its content. — [arXiv 1603.07276](https://arxiv.org/pdf/1603.07276)

### Inferences
Trade-offs:
- **(a) Repeat the area load in every node's column:** simple, and matches the requested "2 columns per node" layout. It multiplies storage by about 2 × N nodes (thousands of identical columns) and adds no information. Models see highly collinear duplicate features. It is also easy to mislabel as "nodal demand".
- **(b) Area columns plus a node→area map (recommended):** compact, honest about granularity, and models can join features at training time. Consistent across 2016–2025 for the 4 IOU areas plus the total. It needs one join step in the training code.
- **(c) LDF-weighted allocation:** gives a node-specific MW scale and so looks "nodal". It is still perfectly proportional to area load. LDFs are typical and static per effective period, and some single-customer nodes are probably missing. The DLAP-to-TAC-area correspondence is approximate. It is only meaningful for load Pnodes; generator nodes get 0 or null. It is best offered as a derived or optional column, documented as an estimate.
- **(d) Other options:** use net load (load minus wind and solar from SLD_REN_FCST) or the DAM cleared load from ENE_SLRS as extra area features. These are common in CAISO price-forecasting work and add real information.
- If the user insists on 2 columns per node, use (a) or (c) but generate them from (b) at export time. The stored data then stays normalized.

### Gaps
- I found no paper that pairs *nodal* CAISO LMPs with LDF-allocated nodal load. I found no evidence either way that such allocation helps ML performance.

## 8. Time conventions, DST handling and alignment with DAM hourly LMPs

### Takeaway
SLD_FCST rows carry both `INTERVALSTARTTIME_GMT`/`INTERVALENDTIME_GMT` (UTC) and `OPR_DT` + `OPR_HR`, an hour-ending label 1–24 in Pacific local time. On the fall-back day there are 25 rows, and the repeated hour is labeled **`OPR_HR=25`** but sits chronologically at UTC 09:00. Align load to DAM LMPs on `INTERVALSTARTTIME_GMT`, never on `OPR_HR` alone.

### Cited Findings
- **Probe, SLD_FCST ACTUAL for 2016-11-06 (fall back), CA ISO-TAC:** 25 rows. In UTC order: HR1 07:00Z (20531), HR2 08:00Z (19790), **HR25 09:00Z (19790)**, HR3 10:00Z, …, HR24 at 2016-11-07T07:00Z. The repeated hour carries exactly the same MW as HR2. — [SLD_FCST ACTUAL 2016-11-06](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20161106T07:00-0000&enddatetime=20161107T08:00-0000)
- **Probe:** a standard-time operating day spans 08:00Z to 08:00Z the next day (2016-01-01: OPR_HR 2 = 09:00–10:00Z). A daylight-time day spans 07:00Z to 07:00Z (2025-07-01). — [SLD_FCST ACTUAL 2016-01-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000); [SLD_FCST ACTUAL 2025-07-01](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&version=1&queryname=SLD_FCST&market_run_id=ACTUAL&startdatetime=20250701T07:00-0000&enddatetime=20250702T07:00-0000)
- OASIS API requests take GMT datetimes (`startdatetime=YYYYMMDDTHH:MM-0000`). — [OASIS FAQ](https://www.caiso.com/Documents/OASIS-Frequently-Asked-Questions.pdf)
- gridstatus parses `_GMT` columns as UTC and converts them to US/Pacific `Interval Start`/`Interval End`. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- EIA-930 uses local-time hour ending, so it is offset from OASIS GMT interval-start keys. — [EIA About the EIA-930 data](https://www.eia.gov/electricity/930-content/about.html)

### Inferences
- Canonical key: `interval_start_utc`. Carry `interval_start_local` (America/Los_Angeles, tz-aware), `opr_date` and `opr_hour` (OASIS label, 1–25) as reference columns. PRC_LMP DAM has the same `INTERVALSTARTTIME_GMT`/`OPR_DT`/`OPR_HR` structure, so the join is exact on UTC start.
- Expected rows per operating day: 23 on the spring-forward day, 25 on the fall-back day, 24 otherwise. Completeness checks should use these counts per area and market_run_id.
- In the 2016 sample, the HR25 actual equals the HR2 actual. CAISO may be copying the value into the repeated hour. Add a data-quality flag rather than treating it as a true measurement.
- DA forecast `Publish Time` is about 9:10 AM PT on D-1, per the gridstatus convention. That is before the DAM closes, so it is a legitimate non-leaky feature for DA LMP models. Actual load is known only after the fact and would leak future information if used to predict DA prices.

### Gaps
- The spring-forward day was not probed, so the absence of HE3 and the 23-row count are unverified.
- I did not check whether the same duplicate pattern occurs on other fall-back days or for DAM forecasts.
