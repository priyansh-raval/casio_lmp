# CAISO Pricing Node (Pnode/APnode) Metadata and Physical Location Sources, 2016–2025

Research date: 2026-12-16. Besides reading web pages, the researcher made a few direct queries to CAISO OASIS and to the CAISO price-map backend on 2026-12-16 to check documented behaviour against live responses. Findings from those queries are labelled "(live query 2026-12-16)" and cite the exact endpoint queried.

## 1. CAISO OASIS Atlas reference queries: names, parameters, columns, historical support

### Takeaway
OASIS Atlas has documented, free, keyless reports for Pnodes (ATL_PNODE), APnodes (ATL_APNODE), LAPs (ATL_LAP), trading hubs (ATL_HUB), hub→Pnode mapping (ATL_PNODE_MAP), TAC area→Pnode mapping (`queryname=ATL_TAC_AREA_MAP`), resources (ATL_RESOURCE), the generating capability list (ATL_GEN_CAP_LST) and others. Each row is effective-dated (EFF_START_DT/EFF_END_DT). Queries for past dates such as 2016-01-01 still work and return the node set effective then. None of these reports contains coordinates.

### Cited Findings
- **Atlas report list** (OASIS Interface Specification v5.1.2, Fall 2017 Release, dated 10/27/2017, "ATLAS" table pp. 40–42) — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf):
  - `ATL_PNODE`, "Pnode Listing": "All Pricing Node locations in CAISO Markets." A convergence-bidding (CB) Y/N flag and a maximum CB MW limit with effective dates were added.
  - `ATL_APNODE`, "APNode Listing": "All Aggregated Pricing Node locations used in CAISO Markets."
  - `ATL_LDF`: "Typical Load Distribution Factors that map Pnodes to APNodes."
  - `ATL_LAP`: "All Load Aggregation Points in CAISO, by type."
  - `ATL_RESOURCE`: "List of CAISO Resources and their associated Pnode/APNode."
  - `ATL_HUB`: "All Trading Hub APNodes in CAISO."
  - `ATL_PNODE_MAP`: "Map of all Pnodes to each Trading Hub APNode."
  - `ATL_AS_REGION_MAP`: Pnodes → Ancillary Services Region.
  - `ATL_RUC_ZONE_MAP`: Pnodes → RUC zone.
  - TAC area mapping: the report table lists it as `ATL_TAC_AREA`, but the example URL uses `queryname=ATL_TAC_AREA_MAP`. Description: "Map of all Pnodes to each Transmission Access Charge Area."
  - `ATL_TIEPOINT`: "Map of all Intertie Constraints with respective Transmission Interface and TSIN."
  - `ATL_TI`: transmission interfaces.
  - `ATL_CBNODE`: convergence bidding node list.
  - `ATL_SP`, `ATL_BAA_TIE`, `ATL_SP_TIE`, `ATL_ITC_SP`, `ATL_ISL_TIE`: scheduling points and ties, each with START_DATE/END_DATE. `ATL_BAA_TIE` also has FROM_BAA, TO_BAA and EIM_TRANSFER_FLAG.
- **Example URLs in the spec (p. 60–62)** — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf):
  - `SingleZip?queryname=ATL_PNODE&Pnode_id=12THST_6_N101&Pnode_type=ALL&startdatetime=20130919T07:00-0000&enddatetime=20130920T07:00-0000&version=1`
  - `queryname=ATL_APNODE&APnode_type=ALL&startdatetime=…&enddatetime=…&version=1`
  - `queryname=ATL_LAP&APnode_type=ALL&…&version=1`
  - `queryname=ATL_RESOURCE&resource_id=8MILE_2_V200LD&agge_type=ALL&resource_type=ALL&…&version=1`
  - `queryname=ATL_HUB&…&version=1`
  - `queryname=ATL_PNODE_MAP&pnode_id=KEARNY_7_KY2D&…&version=1`
  - `queryname=ATL_TAC_AREA_MAP&…&version=1`
  - `queryname=ATL_TIEPOINT&resource_type=ALL&…`
  - `queryname=ATL_CBNODE&…&version=2`
  - `queryname=ATL_SP|ATL_BAA_TIE|ATL_SP_TIE|ATL_ITC_SP|ATL_ISL_TIE&…&version=3`
  - `queryname=ATL_GEN_CAP_LST&…&version=4`. Optional `resource_id=` or `agge_type=Y`.
- **The spec does not list output columns** for ATL_PNODE, ATL_APNODE, ATL_LAP, ATL_HUB, ATL_PNODE_MAP or ATL_TAC_AREA_MAP. Their "XML Data Items" cell reads "N/A". Columns are listed only for the newer reports (ATL_SP onward and ATL_GEN_CAP_LST) — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **Generic OASIS API errors:** 1000 "No data returned", 1001 "Invalid Parameters", 1004 "Data can be requested for period of 31 days only", 1008 "Out of memory exception", 1010 "System Error", among others. Since the Nov 2013 revision, "StartDateTime and version parameters are now mandatory for all reports" — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **Columns actually returned** (live query 2026-12-16, `https://oasis.caiso.com/oasisapi/SingleZip?...&resultformat=6`, CSV in zip. Plain `http://` returned HTTP 302 to https.) — [CAISO OASIS API](https://oasis.caiso.com/oasisapi/SingleZip?queryname=ATL_APNODE&APnode_type=ALL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000&version=1&resultformat=6):
  - **ATL_PNODE (2016-01-01):** 11,376 rows. Columns: `PNODE_ID, PNODE_TYPE, DESCRIPTION, COMMENTS, EFF_START_DT, EFF_END_DT, EFF_START_DT_GMT, EFF_END_DT_GMT, CB_NODE_FLAG, MAX_CB_MW, MAX_CB_MW_EFF_START_DT, MAX_CB_MW_EFF_END_DT, MAX_CB_MW_EFF_START_DT_GMT, MAX_CB_MW_EFF_END_DT_GMT`.
    - `PNODE_TYPE` was empty in every row, so it cannot tell GEN from LOAD.
    - `DESCRIPTION` equalled the ID in the samples (e.g. `RESERVE_6_N001`), so no human-readable name is provided.
    - Example retired node: `LAKE_2_N030`, EFF_START_DT 2009-03-31, EFF_END_DT 2018-11-28T23:59:59.
  - **ATL_APNODE:** 725 rows for 2016-01-01 and 2,205 rows for 2026-12-01. Columns: `APNODE_ID, APNODE_TYPE, CRR_SOURCE_SINK, DESCRIPTION, COMMENTS, CB_NODE_FLAG, MAX_CB_MW, MAX_CB_MW_EFF_START_DT, MAX_CB_MW_EFF_END_DT, (…_GMT), EFF_START_DT_GMT, EFF_END_DT_GMT, EFF_START_DT, EFF_END_DT`.
    - APNODE_TYPE counts, 2016: POD 352, AG 211, CPZ 46, ASR 24, ASP 23, SPZ 23, EPZ 19, TH 9, DPZ 4, DASP 4, DCA 4, DEPZ 3, CASP 3.
    - APNODE_TYPE counts, 2026: AG 984, EIMT 471, POD 389, TH 81, FRPZ 66, CPZ 60, EPZ 26, DASP 25, DEPZ 24, ASR 23, SPZ 23, ASP 14, IDH 8, DPZ 4, DCA 4, CASP 3.
    - Example: `OTMESA_2_PL1X3-APND`, type AG, DESCRIPTION `OTMESA_2_PL1X3`, effective 2009-07-20 → 2030-12-31.
  - **ATL_LAP (2026-12-01):** 87 rows: CPZ 60 (e.g. `CLAP_DAC-APND`, `CLAP_OCTILO-APND`), SPZ 23, DPZ 4. Columns: `APNODE_ID, APNODE_TYPE, DESCRIPTION, COMMENTS, EFF_START_DT_GMT, EFF_END_DT_GMT, EFF_START_DT, EFF_END_DT`.
  - **ATL_TAC_AREA_MAP (2016-01-01):** 1,835 rows. Columns: `TAC_AREA_ID, PNODE_ID, DESCRIPTION, COMMENTS, EFF_START_DT, EFF_END_DT, EFF_START_DT_GMT, EFF_END_DT_GMT`. TAC_AREA_ID counts: TAC_NORTH 771, TAC_ECNTR 740, TAC_PAC 139, TAC_SOUTH 109, TAC_NEVP 76. Example: `CRCKTCOG_7_N001` in TAC_NORTH, effective 2015-08-06 → 2016-07-17, so mappings change over time.
- **Open-ended dates use a sentinel:** EFF_END_DT `2030-12-31T23:59:59` (GMT `2031-01-01T07:59:59`). Many EFF_START_DT values are `2009-03-31` or `2009-07-xx`, the start of the nodal market. In the 2026 ATL_APNODE pull, 2,203 of 2,205 rows had the 2030 sentinel end date (live query 2026-12-16) — [CAISO OASIS API](https://oasis.caiso.com/oasisapi/SingleZip?queryname=ATL_APNODE&APnode_type=ALL&startdatetime=20261201T08:00-0000&enddatetime=20261202T08:00-0000&version=1&resultformat=6).
- **gridstatus `get_pnodes`** calls `queryname=ATL_PNODE_MAP&version=1&pnode_id=ALL` over a date range and renames `APNODE_ID` → "Aggregate PNode ID" and `PNODE_ID` → "PNode ID". In other words, it returns the hub→Pnode mapping, not a full node list — [gridstatus.caiso source (v0.14.0 docs)](https://opensource.gridstatus.io/en/0.14.0/_modules/gridstatus/caiso.html). The v0.20.0 page returned 403 to the researcher.
- **An R client** (`R-Avalos/CAISO_OASIS`) wraps ATL_PNODE, ATL_APNODE, ATL_LDF, ATL_LAP, ATL_HUB, ATL_PNODE_MAP and ATL_RESOURCE with parameters `APnode_type`, `Pnode_id`, `resource_type`, `resource_id`, `agge_type`. This confirms the parameter names used in practice — [R-Avalos/CAISO_OASIS oasis_price_node_locations.R](https://github.com/R-Avalos/CAISO_OASIS/blob/main/oasis_price_node_locations.R).
- **The FNM mapping data is on OASIS.** CAISO's public "Full Network Model Pricing Node Mapping Reference" workbook (xls, last saved 2024-06-14) contains only Version/Note/Definition/AS-map sheets, no data rows. Its read-me says "The FNM Mapping Data can be found in the Atlas Reference tab on OASIS under Full Network Model Mapping Data option" — [CAISO FNM Pricing Node Mapping Reference xls](https://www.caiso.com/documents/full-network-model-pricing-node-mapping-reference.xls), listed on [CAISO Network and resource modeling page](https://www.caiso.com/market-operations/network-resource-modeling).
- **The workbook's Definition sheet describes these FNM mapping tables:** GEN_RES, GEN_RES_AGGR, POR, TIE_RES, TIE_RES_AGGR, TIE_TNAME, LAP, AS and TH — [CAISO FNM Pricing Node Mapping Reference xls](https://www.caiso.com/documents/full-network-model-pricing-node-mapping-reference.xls).
  - GEN_RES columns: RES_TYPE (GEN / TG tie generator), UDC_ID, RES_ID, RES_NAME ("Description of resource"), PNODE (APNODE, POR) ID, BUS_ID ("Network model bus description … includes the bus number"), FNM_VERSION, RELEASE_DATE.
  - LAP columns: UDC_ID, LAP_ID, RES_TYPE, LAP_APNODE_ID, RES_ID, CNODE_ID, BUS_ID, LDF_ON_PEAK, LDF_OFF_PEAK. The workbook says the LDFs are "for illustrative purposes only, and is subject to change."
  - TH columns: TH_APNODE_ID, PNODE_ID, BUS_ID.
- **FNM work-scope files and archive:** The network-modeling page lists FNM work-scope files per DB release (e.g. "26M12-DB144" posted 12/14/2026, "27M2-DB145" posted 12/08/2026). It also links an archive, "Network model changes and pricing node mapping" — [CAISO Network and resource modeling](https://www.caiso.com/market-operations/network-resource-modeling); [archive](https://www.caiso.com/library/network-model-changes-and-pricing-node-mapping). Market Modeling Data that provides the LDF report "requires a signed" non-disclosure agreement (same page).

### Inferences
- **ATL_PNODE is not limited to CAISO-BA nodes.** It returned 11,376 rows for 2016, far more than the ~4,100 CAISO-area nodes on the price map. It likely includes WEIM nodes (EIM went live in late 2014). It has no BAA/area column, so a CAISO-only filter needs another source:
  - ATL_TAC_AREA_MAP (but see the gap below),
  - the price-map `a` field,
  - FNM mapping UDC_ID, or
  - the node's presence in CAISO DAM LMP files.
- **The 2016 TAC map does not cover every CAISO node.** ATL_TAC_AREA_MAP returned only 1,835 rows for 2016, against roughly 4,000+ CAISO-area nodes. Also, TAC_PAC and TAC_NEVP appear, which may be EIM-related or reflect PacifiCorp/NV Energy TAC areas.
- **Historical node lists can be rebuilt from Atlas.** Atlas reports filter by "effective during the query window", so querying, say, the first day of each month from 2016-01 to 2025-12 and taking the union of rows by ID gives an effective-dated node master. EFF_START/EFF_END give official activation and retirement dates. The 2009 start and 2030 end values should be read as "before" or "open-ended", not literal dates.
- **APNODE_TYPE codes are not documented in the spec.** Plausible readings (unverified):
  - AG = aggregate generator
  - POD = point of delivery / load resource node
  - DPZ = default pricing zone (DLAP: 4 rows, matching PGAE/SCE/SDGE/VEA)
  - CPZ = custom pricing zone (`CLAP_*`)
  - SPZ = sub-LAP pricing zone
  - TH = trading hub
  - ASR = aggregated system resource (intertie)
  - EIMT = EIM transfer
  - IDH = possibly an interface/hub for EDAM or intertie
  - FRPZ = possibly a flexible-ramp or EIM zone

  These should be confirmed against the CAISO Market Instruments BPM before relying on them.

### Gaps
- Not tested here:
  - Whether Atlas reports are subject to the 31-day limit (error 1004). Single-day windows worked.
  - Output columns of ATL_HUB, ATL_PNODE_MAP, ATL_RESOURCE and ATL_GEN_CAP_LST.
- No official definition of APNODE_TYPE codes was found in the fetched sources.
- The newest OASIS interface spec (post-2017, including any EDAM-era 2026 changes) was not retrieved. Columns and query names could have changed. The live 2026 queries above suggest the Atlas report names still work.
- The OASIS "Full Network Model Mapping Data" download (Atlas Reference tab) was not tested. Its exact API queryname, or whether it is UI-only, is unknown. It is the most likely public source for resource → Pnode → BUS_ID and LAP membership.

## 2. CAISO node naming conventions and what can be inferred from them

### Takeaway
Pnode IDs follow a pattern of `<SUBSTATION/RESOURCE ABBREV>_<digit>_<suffix>` (e.g. `0096WD_7_N001`, `RESERVE_6_N001`, `KEARNY_7_KY2D`). APnodes end in `-APND`, and aggregate-generator APnodes carry the resource ID (`OTMESA_2_PL1X3-APND`). LAP and hub prefixes (`DLAP_`, `SLAP_`, `CLAP_`, `TH_`) identify aggregate types. No official public document on the meaning of the digit or suffix was found.

### Cited Findings
- **Price-map naming patterns** (CAISO-area entries, live query 2026-12-16) — [CAISO price map backend](https://wwwmobile.caiso.com/Web.Service.Chart/api/v3/ChartService/PriceContourMap1):
  - Common suffixes among 4,162 nodes: `N001` 1,448; `N002` 381; `B1` 372; `N003` 222; `N101` 72; `LN00x` 63; `GN00x` 61; `B3` 57.
  - The single digit between underscores: 7 (1,641), 6 (1,278), 1 (1,003), 2 (235), 5 (2), none (3).
  - No price-map entry contains `-APND`, so the map shows Pnodes only, not APnodes, hubs or DLAPs.
- **APnode IDs** end in `-APND`, and AG-type DESCRIPTION equals the resource-style ID without the suffix (e.g. `OTMESA_2_PL1X3-APND` / `OTMESA_2_PL1X3`). LAPs appear as `CLAP_*-APND` (live query 2026-12-16) — [OASIS ATL_APNODE](https://oasis.caiso.com/oasisapi/SingleZip?queryname=ATL_APNODE&APnode_type=ALL&startdatetime=20261201T08:00-0000&enddatetime=20261202T08:00-0000&version=1&resultformat=6).
- **Trading hubs** have IDs like `TH_NP15_GEN-APND`, which appears in DAM PRC_LMP output with GRP_TYPE `ALL_APNODES` (live OASIS PRC_LMP response observed 2026-12-16, [OASIS API](https://oasis.caiso.com/)). The spec's example resource IDs (`8MILE_2_V200LD`, `ARLVAL_5_SOLAR`) follow the same `<NAME>_<digit>_<UNIT>` pattern as Pnodes — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **One public project says CAISO Pnodes are "named not randomly, but seemingly by the nearby City (or perhaps nearby county?)"** and fuzzy-matches the name prefix to city names to estimate location — [ToddG/caiso-pnode-locations](https://github.com/ToddG/caiso-pnode-locations).

### Inferences
- **The digit is probably a voltage class.** It is widely believed in industry to encode voltage class, by analogy with CAISO resource IDs. Values seen are 1, 2, 5, 6, 7. No CAISO source confirming the mapping was found, so treat it as unverified and do not use it as a feature without confirmation.
- **Suffixes may hint at node type,** e.g. `_LN00x` = load node and `_GN00x` = generator node. The price map's `p` field (GEN/LOAD) is a better, source-provided node-type label.
- **The name prefix is a substation or resource abbreviation, not a place name.** Matching it to cities, as ToddG does, gives at best city-level accuracy and is often wrong.

### Gaps
- No CAISO BPM text defining Pnode naming rules was retrieved. The Market Instruments BPM and the Managing Full Network Model BPM are the likely places to look.
- The meanings of `_LNODE`, `_B1` and `_ND001` suffixes are unconfirmed.

## 3. Latitude/longitude sources and their accuracy

### Takeaway
The CAISO price map backend JSON (`PriceContourMap1`) still works as of 2026-12-16. It gives coordinates for about 14,900 nodes WECC-wide, of which 4,162 are labelled area "CA" (2,373 LOAD, 1,789 GEN). It is the only free, CAISO-sourced coordinate dataset found. It is a current snapshot only, so nodes retired before late 2026 are missing. Other sources are a snapshot of the same feed (grgmiller), name-based approximations (ToddG), or paid services (GridStatus API, Yes Energy).

### Cited Findings
- **Price map backend URL.** `grgmiller/LMP_Shapefile` fetches node coordinates with a plain GET, no parameters, from `http://wwwmobile.caiso.com/Web.Service.Chart/api/v3/ChartService/PriceContourMap1`, sending a browser User-Agent and `timeout=20`. The script docstring cites `http://wwwmobile.caiso.com/Web.Service.Chart/pricecontourmap.html` as the source page — [grgmiller/LMP_Shapefile CAISO_LMP.py](https://raw.githubusercontent.com/grgmiller/LMP_Shapefile/master/CAISO_LMP.py).
- **Parsing:** the script reads `json['l'][2]['m']`. Fields used: `n` → node_id, `c` → [lat, lon], `a` → area, `p` → node_type. Outputs are `LMP_coordinates.csv` (area, latitude, longitude, node_id, node_type) and a shapefile in EPSG:4326 — [grgmiller/LMP_Shapefile CAISO_LMP.py](https://raw.githubusercontent.com/grgmiller/LMP_Shapefile/master/CAISO_LMP.py).
- **Price map field glossary** (per the README): `dp/fp/qp` = DA, FMM and RTD LMP; `dc/fc/qc` energy; `dg/fg/qg` congestion; `dl/fl/ql` loss; `t` marker type. The README says the repo covers "CAISO and the Western Energy Imbalance Market (WEIM)" and is MIT-licensed. It does not report a snapshot date, node count or accuracy assessment — [grgmiller/LMP_Shapefile](https://github.com/grgmiller/LMP_Shapefile).
- **Live check of the endpoint** (2026-12-16; https, browser UA) — [CAISO price map backend](https://wwwmobile.caiso.com/Web.Service.Chart/api/v3/ChartService/PriceContourMap1):
  - Returned HTTP 200, `application/json`, ~5.2 MB.
  - `l[2].m` held 14,942 node entries.
  - Each entry has keys `t, c, n, p, a`, price fields `dp, dc, dg, dl, de` (DA) and the matching `q*` and `f*` fields. `*e` appears to be the GHG component.
  - `p` values: LOAD 11,066, GEN 3,876.
  - Area counts (`a`): CA 4,162; APS 1,627; BPAT 1,347; PACE 839; NV 813; SRP 733; NWMT 538; IPCO 499; PACW 476; PSE 401; PGE 396; EPE 393; PNM 391; SCL 311; AVA 302; LADWP 292; BANC 286; TPWR 273; BHBA 228; TEPC 201; WALC 187; TIDC 180; AVRN 31; GWA 26; BCHA 10.
  - CA-area nodes: 4,054 distinct coordinates (rounded to 4 decimals) among 4,162 nodes. The largest cluster at one rounded point (3 decimals) had 21 nodes.
  - CA-area bounding box: lat 32.545–47.243, lon −124.21 to −112.85.
  - Sample entry: `{'n': '0096WD_7_N001', 'c': [35.44004, -119.13120], 'p': 'GEN', 'a': 'CA', 'dp': '58.44441', …}`.
- **Public CAISO pages:** the price map is linked from CAISO's "ISO Today" page as an interactive wholesale price map — [CAISO ISO Today](https://www.caiso.com/iso-today). OASIS has a quick link labelled "LMP Price Contour Maps" — [CAISO OASIS](https://oasis.caiso.com/). Today's Outlook says price data is "publically available in … OASIS price reports" — [CAISO Today's Outlook prices](https://www.caiso.com/todays-outlook/prices).
- **ToddG/caiso-pnode-locations** states "CAISO does not make PNODE location information publicly available" and describes itself as "Quick and dirty location information for CAISO PDNODEs." Method:
  - fuzzy-match Pnode names from CAISO "FullNetworkModel_PricingNodeMapping" spreadsheets (DB2019Q3, with and without EIM) to city coordinates from an OpenDataSoft US zip-code dataset;
  - no license, no accuracy statistics.

  — [ToddG/caiso-pnode-locations](https://github.com/ToddG/caiso-pnode-locations)
- **GridStatus Pricing Locations API** (`GET https://api.gridstatus.io/v1/pricing_locations/{gs_entity_id}`):
  - Returns `location, location_type, market_id, baa, zone, zone_type, latitude, longitude` (nullable), `pricing_datasets, earliest_seen_utc, latest_seen_utc, status`.
  - The list endpoint supports a `has_geo_data` filter and an `api_key`.
  - The docs page does not state the source of coordinates, their accuracy, or pricing/terms.

  — [GridStatus Pricing Locations API docs](https://docs.gridstatus.io/developers/api-reference/pricing-locations)
- **The GridStatus web nodal price map needs a free account** — [GridStatus CAISO live](https://www.gridstatus.io/live/caiso).
- **Yes Energy** sells a "Power Market Geo Dataset" with latitude/longitude for price nodes across ISOs. It is commercial — [Yes Energy Power Market Geo Dataset PDF](https://info.yesenergy.com/hubfs/Yes%20Energy-%20Power%20Market%20Geo%20Dataset.pdf?hsLang=en).
- **Parse.bot** lists a third-party hosted "caiso.com API" with a `get_price_map` tool that returns node markers with coordinates. It is a hosted service, not a CAISO endpoint — [Parse.bot caiso.com API](https://parse.bot/marketplace/06859a14-7110-452a-8127-210ccfdb22b9/caiso-com-api).
- **The gridstatus open-source package** has a generators/locations method with Latitude/Longitude columns. Those describe generator sites, not pricing nodes — [gridstatus autoapi docs v0.22.0](https://opensource.gridstatus.io/en/0.22.0/autoapi/gridstatus/).

### Inferences
- **Coordinates are likely at substation or bus level.** CA nodes have almost unique coordinates (4,054 distinct of 4,162), with small clusters of nodes sharing a point. This fits placement at substations, not city centroids. CAISO does not document how the coordinates were derived, so accuracy to the exact substation is unverified.
- **The "CA" area label is not strictly geographic.** The bounding box extends to lat 47.2 and lon −112.8, so "CA" probably means the CAISO BAA, including nodes outside California (e.g. Valley Electric in Nevada, pseudo-tie or intertie nodes). It is still the right filter for "CAISO-BA nodes".
- **Coverage for 2016–2025 is incomplete.** The price map shows only currently modelled nodes. Nodes retired between 2016 and 2025 (e.g. `LAKE_2_N030`, retired 2018-11-28 per ATL_PNODE) will have no coordinates. Past snapshots of grgmiller's CSV in git history, or Internet Archive copies of the endpoint, could partly fill this.
- **The price map gives no coordinates for aggregates** (DLAP, SLAP, CLAP, TH, AG APnodes). Plausible approaches:
  - leave them blank;
  - use a centroid of member Pnodes (via ATL_PNODE_MAP for hubs, FNM LAP sheet or ATL_LDF for LAPs, FNM GEN_RES_AGGR for AG);
  - use a polygon.
- **Suggested handling for nodes with no coordinates:** keep lat/lon null and add a `coord_source` column (`caiso_pricemap_YYYYMMDD` / `grgmiller_commit_X` / `member_centroid` / `none`) and a `coord_quality` column, rather than inventing locations.

### Gaps
- The exact grgmiller commit and data snapshot date (the brief mentioned "Jan 2019") could not be confirmed from the repo page. The README does not state it.
- No published study validating price-map coordinates against substation locations was found.
- The LBNL "wholesale tool" readme (2026-04) appeared in search results and may include node locations, but it was not reviewed — [LBNL wholesale tool readme](https://emp.lbl.gov/sites/default/files/2026-04/wholesale_tool_readme_20260403_0.pdf).
- A NSF-PAR paper surfaced in search ([par.nsf.gov/servlets/purl/10494583](https://par.nsf.gov/servlets/purl/10494583)) but was not reviewed. It may geolocate CAISO nodes.
- Whether CAISO plans to retire the `wwwmobile.caiso.com` endpoint after its website redesign is unknown. It worked on 2026-12-16.

## 4. Linking generator pricing nodes to EIA-860 plants

### Takeaway
There is no official public crosswalk between CAISO resource IDs or Pnodes and EIA plant codes. A workable chain is: Pnode ← resource (ATL_RESOURCE / FNM GEN_RES) → ATL_GEN_CAP_LST (unit name, capacity, energy source, COD, zone, UDC, PTO area) → fuzzy match to EIA-860 on name, capacity, technology and county. Expect partial, manual-review-level reliability.

### Cited Findings
- **ATL_GEN_CAP_LST** (Master Control Area Generating Capability List; queryname `ATL_GEN_CAP_LST`, version=4) returns RESOURCE_ID, GEN_UNIT_NAME, PARENT_RESOURCE_ID, BAA_ID, CLASSIFICATION (Participating/Nonparticipating), RESOURCE_AGG_TYPE, QF, NET_DEPENDABLE_CAPACITY, PTO_AREA, OWNER_OR_QF, UNIT_TYPE, ENERGY_SOURCE, ZONE ("NP15, SP15 and ZP26"), COD, UDC, RIVER_SYSTEM and NAMEPLATE_CAPACITY. The spec notes "This service will include only active generating resource information." — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **ATL_RESOURCE** gives "List of CAISO Resources and their associated Pnode/APNode" — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **FNM GEN_RES** maps RES_ID → PNODE/APNODE/POR ID and BUS_ID. GEN_RES_AGGR maps PARENT_ID (and its APnode) → CHILD_ID, CHILD_RES_CNODE and CHILD_BUS_ID — [CAISO FNM Pricing Node Mapping Reference xls](https://www.caiso.com/documents/full-network-model-pricing-node-mapping-reference.xls).
- **CAISO collects EIA codes at onboarding.** The New Resource Implementation Guide asks new resources for their EIA plant name, plant code and generator ID. CAISO does not publish these in OASIS — [CAISO New Resource Implementation Guide](https://www.caiso.com/documents/new-resource-implementation-guide.pdf).
- **Existing public crosswalks cover EPA CAMD ↔ EIA, not CAISO ↔ EIA** — [USEPA/camd-eia-crosswalk](https://github.com/USEPA/camd-eia-crosswalk); [PUDL EPA CAMD–EIA crosswalk docs](https://catalystcoop-pudl.readthedocs.io/en/latest/data_sources/epacamd_eia.html).
- **One third-party project's change log** reports matching only 7 of 65 unmatched CAISO battery rows to EIA-860M in one pass, which suggests name matching is hard. It is not authoritative — [market-simulator PR #7072](https://github.com/jessicacohen554-cyber/market-simulator/pull/7072).
- **The ToddG README links** to the OASIS Master Control Area Generating Capability List as a related source — [ToddG/caiso-pnode-locations](https://github.com/ToddG/caiso-pnode-locations).

### Inferences
- **Only generator nodes can be geolocated this way,** and only where the plant matches. Resource Pnode → EIA-860 plant latitude/longitude is a second, independent coordinate source for GEN nodes and can be used to cross-check the price map. Load nodes have no EIA link.
- **Retired resources may be missing.** ATL_GEN_CAP_LST lists active resources only. For resources retired between 2016 and 2025, query ATL_GEN_CAP_LST or ATL_RESOURCE with historical dates, if they honour effective dating. This was not verified.

### Gaps
- No authoritative CAISO-resource-ID ↔ EIA-plant-code crosswalk was found.
- Live output columns of ATL_RESOURCE (whether it includes PNODE_ID or only APNODE_ID) were not tested.
- The CAISO interconnection queue was not reviewed as a linkage source. It typically lists county and POI substation names, not Pnode IDs.

## 5. Coverage: nodes with coordinates vs total CAISO-BA nodes, and handling the rest

### Takeaway
As of 2026-12-16 the price map covers 4,162 CAISO-area Pnodes. ATL_PNODE lists 11,376 Pnodes (all BAAs, including EIM) effective on 2016-01-01. The number of CAISO-BA Pnodes active at some point in 2016–2025 that lack coordinates has not been measured. It must be computed by joining the Atlas union to the price-map snapshot.

### Cited Findings
- **Price map, 2026-12-16:** 14,942 nodes total; 4,162 with `a == "CA"` (2,373 LOAD, 1,789 GEN); no APnodes — [CAISO price map backend](https://wwwmobile.caiso.com/Web.Service.Chart/api/v3/ChartService/PriceContourMap1).
- **OASIS Atlas** (live queries 2026-12-16) — [OASIS API](https://oasis.caiso.com/oasisapi/SingleZip?queryname=ATL_PNODE&Pnode_type=ALL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000&version=1&resultformat=6):
  - ATL_PNODE on 2016-01-01: 11,376 Pnodes.
  - ATL_APNODE: 725 (2016-01-01) and 2,205 (2026-12-01).
  - ATL_TAC_AREA_MAP on 2016-01-01: 1,835 Pnode→TAC rows.

### Inferences
- **Recommended node-master build:**
  1. Union monthly ATL_PNODE and ATL_APNODE pulls for 2016–2025 to get IDs and official effective dates.
  2. Restrict to CAISO-BA nodes using the nodes that actually appear in CAISO DAM PRC_LMP output, plus the price map's `a == "CA"` and TAC/UDC mappings.
  3. Left-join price-map coordinates on `node_id == n`.
  4. Fill AG and LAP coordinates from member-node centroids where membership is known.
  5. Report a coverage table by year and node type.
- **Nodes that still have no coordinates** should keep null lat/lon plus a `coord_source = none` flag. Do not drop them, because their LMPs are still valid model features.

### Gaps
- No measured count of 2016–2025 CAISO-BA nodes missing from the 2026 price map. This needs the full Atlas union, which was not run.

## 6. Determining first/last active dates per node

### Takeaway
Use Atlas EFF_START_DT and EFF_END_DT as the official dates, mapping the 2009 start and 2030-12-31 end sentinels to "before the study period" and "still active". Check them against first and last observed timestamps in the DAM LMP data, since a node can be effective in the model without being priced on a given day.

### Cited Findings
- **ATL_PNODE, ATL_APNODE, ATL_LAP and ATL_TAC_AREA_MAP all return EFF_START_DT, EFF_END_DT and their GMT versions.** Examples (live query 2026-12-16) — [OASIS ATL_PNODE](https://oasis.caiso.com/oasisapi/SingleZip?queryname=ATL_PNODE&Pnode_type=ALL&startdatetime=20160101T08:00-0000&enddatetime=20160102T08:00-0000&version=1&resultformat=6):
  - `LAKE_2_N030` ended 2018-11-28.
  - TAC mapping rows have mid-period ends, e.g. 2016-07-17 and 2017-10-31.
  - A 2026 APnode had EFF_END_DT 2026-12-01.
- **Scheduling-point and tie reports** also carry START_DATE and END_DATE — [CAISO OASIS Interface Spec v5.1.2](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v5_1_2Clean_Fall2017Release.pdf).
- **GridStatus exposes `earliest_seen_utc` and `latest_seen_utc`,** i.e. dates observed in its own price data, for each pricing location — [GridStatus Pricing Locations API docs](https://docs.gridstatus.io/developers/api-reference/pricing-locations).

### Inferences
- **Store both sets of dates:** `atlas_eff_start` and `atlas_eff_end` (raw), plus `first_seen_dam` and `last_seen_dam` from the collected price data. Any disagreement between them is a data-consistency signal.
- **Attributes need their own effective dating.** A node's TAC or LAP membership can change while the node itself stays active, so store TAC, LAP and other mappings as separate effective-dated tables (SCD type 2) rather than single columns.

### Gaps
- It is unknown whether Atlas ever rewrites history, i.e. whether a 2016 query returns what was effective then or today's view of 2016. The results are consistent with effective-dated history, but this cannot be proven from one query.

## 7. Licensing and terms of use

### Takeaway
OASIS data comes with a disclaimer and is public and keyless, but CAISO's formal website terms of use were not retrieved. grgmiller/LMP_Shapefile is MIT-licensed. ToddG has no license. GridStatus and Yes Energy are commercial and need an API key or contract.

### Cited Findings
- **OASIS disclaimer.** OASIS XML responses carry: "The contents of these pages are subject to change without notice. Decisions based on information contained within the California ISO's web site are the visitor's sole responsibility." (observed in a live OASIS response, 2026-12-16) — [CAISO OASIS](https://oasis.caiso.com/).
- **grgmiller/LMP_Shapefile** lists an MIT license — [grgmiller/LMP_Shapefile](https://github.com/grgmiller/LMP_Shapefile).
- **ToddG/caiso-pnode-locations** shows no LICENSE file — [ToddG/caiso-pnode-locations](https://github.com/ToddG/caiso-pnode-locations).
- **GridStatus API** takes an `api_key` / `x-api-key`; plan and terms are not stated on the endpoint page — [GridStatus Pricing Locations API docs](https://docs.gridstatus.io/developers/api-reference/pricing-locations).
- **Yes Energy geo data** is a commercial product — [Yes Energy Power Market Geo Dataset PDF](https://info.yesenergy.com/hubfs/Yes%20Energy-%20Power%20Market%20Geo%20Dataset.pdf?hsLang=en).
- **NDA-restricted data:** CAISO Market Modeling Data, including the LDF report, needs a signed NDA, so the public route is limited to OASIS ATL_LDF "typical" LDFs and the illustrative LDFs in FNM mapping — [CAISO Network and resource modeling](https://www.caiso.com/market-operations/network-resource-modeling).

### Inferences
- **The price-map JSON is an undocumented backend for a public web page,** not a published API. Use it lightly (one fetch per snapshot), cache the result, and credit CAISO. Its terms are covered by the general CAISO website terms, which were not reviewed.
- **Republishing the coordinates.** Redistributing derived coordinates inside a research dataset is probably fine for internal model training. Publishing them openly should be checked against CAISO's terms.

### Gaps
- The CAISO website terms of use or legal page text was not fetched. Its URL and exact redistribution terms are unconfirmed.
- The exact terms of the OpenDataSoft zip-code dataset used by ToddG were not reviewed.
