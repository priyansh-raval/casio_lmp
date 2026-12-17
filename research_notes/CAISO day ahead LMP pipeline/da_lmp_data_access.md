# Accessing CAISO Day-Ahead Hourly LMPs (all nodes, 2016–2025): OASIS API, Historical OASIS Bulk Downloader (S3), and gridstatus

Notes on evidence types:
- "Documented": stated in a CAISO document, CAISO notice or library source code.
- "Observed": a test request I made on 2026-12-16 (US Pacific evening), from a single IP, a handful of requests spaced ≥6 s apart. The source link is the request URL or endpoint. One observation is not a guarantee of how the service behaves.
- Scratch copies of the observed responses were kept under `/private/tmp/claude-501/s/453916129499/scratchpad/` (oasis/, bulk/). That folder is temporary.

**The headline finding changes the design.** The live OASIS API keeps only about the last 39 months. As of Dec 2026, DAM LMPs before roughly autumn 2023 can no longer be downloaded from `oasisapi`, whether you call it directly or through gridstatus. Operating days 2016 through ~2023 have to come from CAISO's **Historical OASIS Data Downloader**, launched Nov 11, 2025. It is a requester-pays AWS S3 bucket holding one zip per operating day, and each zip is identical in format to the OASIS `GroupZip` DAM_LMP_GRP output. The plan that follows is: S3 for history, the OASIS API for recent days and gap-fill.

---

## 1. OASIS API mechanics for DAM LMPs (endpoint, query, parameters, response format, columns, components)

### Takeaway
DAM hourly LMPs come from `queryname=PRC_LMP&market_run_id=DAM&version=12` on `https://oasis.caiso.com/oasisapi/SingleZip`. `PRC_INTVL_LMP` is the RTM 5-minute report and does not apply. All-node pulls (`grp_type=ALL`) are served one operating day at a time: the server 302-redirects them to `GroupZip?groupid=DAM_LMP_GRP`. Results arrive as a zip holding long-format CSV with one row per (node, hour, component). The components are LMP, MCE, MCC, MCL and MGHG, and the five parts arrive as separate CSV files when you pull all nodes.

### Cited Findings
- CAISO's own DAM example query is `https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20250402T07:00-0000&enddatetime=20250403T07:00-0000&market_run_id=DAM&node=0096WD_7_N001,10TH_STW_1_1LNODE`. "If the user is looking to retrieve all nodes, simply replace the last section in query from node=NODENAME, to grp_type=ALL." "Remember, when retrieving ALL, the user is only able to retrieve one trade date at a time." — [CAISO OASIS FAQ (2025 examples)](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)
- Removing `resultformat=6&` returns XML instead of CSV. "The API uses GMT for its Time Zone." — [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)
- `PRC_INTVL_LMP` (market_run_id=RTM, version=2) is the 5-minute RTD report. With ALL it is limited to one hour per request. — [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)
- PRC_LMP is "Hourly Locational Marginal Prices for all PNodes and APNodes in $/MWh. For the DAM, posts the LMP, plus the Congestion, Loss and Energy Components… Oasis will include separate XML file for each price component within the same zip file." In the 2017 spec the listed data items are LMP_PRC, LMP_CONG_PRC, LMP_ENE_PRC and LMP_LOSS_PRC, with no GHG item listed for PRC_LMP. — [OASIS Interface Specification v4.3.5, Spring 2017](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- From the same spec: "The 'enddatetime' is ignored if the query is to pull 'ALL' or 'ALL_APNODES' nodes; ie query will return only 1-days' worth of data for all nodes at a time based on the 'startdatetime' supplied." `grp_type` can be `ALL` or `ALL_APNODES`. — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- GroupZip servlet: `http://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=...&version=...`. "The data content will be for entire day… you can only request for single day." Every request returns a zip file. — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- CSV (resultformat=6) has been long ("top down") format since the 2013 GMT release. The older hours-across pivot was dropped. — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- **Observed:** a `SingleZip … PRC_LMP … market_run_id=DAM&grp_type=ALL` request spanning 2025-10-01 to 2025-11-03 returned **HTTP 302** to `https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251001T07:00-0000&resultformat=6&version=12`, which keeps only the start date. Clients must follow redirects, and they must not expect a multi-day all-node response. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20251001T07:00-0000&enddatetime=20251103T08:00-0000&market_run_id=DAM&grp_type=ALL)
- **Observed:** CSV header, in this exact order: `INTERVALSTARTTIME_GMT, INTERVALENDTIME_GMT, OPR_DT, OPR_HR, OPR_INTERVAL, NODE_ID_XML, NODE_ID, NODE, MARKET_RUN_ID, LMP_TYPE, XML_DATA_ITEM, PNODE_RESMRID, GRP_TYPE, POS, MW, GROUP`. The price value is in the column named **`MW`**, even though it is $/MWh. Example row: `2025-11-02T21:00:00-00:00, 2025-11-02T22:00:00-00:00, 2025-11-02, 14, 0, 0096WD_7_N001, 0096WD_7_N001, 0096WD_7_N001, DAM, LMP, LMP_PRC, 0096WD_7_N001, ALL, 1, 3.78796, 1`. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20251102T07:00-0000&enddatetime=20251103T08:00-0000&market_run_id=DAM&node=TH_NP15_GEN-APND,0096WD_7_N001)
- **Observed:** the LMP_TYPE to XML_DATA_ITEM mapping is LMP→LMP_PRC, MCE→LMP_ENE_PRC, MCC→LMP_CONG_PRC, MCL→LMP_LOSS_PRC, MGHG→LMP_GHG_PRC. All five are present in version 12 DAM output. — same observed request as above
- **Observed:** the all-node GroupZip for operating day 2025-12-31 was a 15.6 MB zip. It held five CSVs of about 69–72 MB each: `20251231_20251231_PRC_LMP_DAM_{LMP,MCC,MCE,MCL,MGHG}_v12.csv`. The archive name was `20251231_20251231_DAM_LMP_GRP_N_N_v12_csv.zip`. GRP_TYPE values inside were `ALL` (351,984 rows per component) and `ALL_APNODES` (57,072 rows per component). — [observed GroupZip request](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12)
- gridstatus uses exactly this configuration for `lmp_day_ahead_hourly`: `path: SingleZip, resultformat: 6, queryname: PRC_LMP, version: 12, market_run_id: DAM, grp_type: [None, "ALL", "ALL_APNODES"]`. — [gridstatus caiso_constants.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso_constants.py)
- gridstatus pivots on LMP_TYPE and renames `MCE→Energy, MCC→Congestion, MCL→Loss, MGHG→GHG`, with `MW` as the value. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)

### Inferences
- Parse by column name, not position, and treat `MW` as the price field. Key each record on (NODE, INTERVALSTARTTIME_GMT, LMP_TYPE).
- Each all-node day file is about 350 MB of uncompressed CSV, which matters for memory-constrained hosts. Stream each inner CSV separately with chunked or pyarrow reads, and do not hold all five in pandas at once. Columns such as NODE_ID_XML, NODE_ID and PNODE_RESMRID repeat NODE and can be dropped right away.

### Gaps
- I could not retrieve the current (2024–2026) OASIS Interface Specification. CAISO says it is on developer.caiso.com, and access there requires an approved organizational email ([FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)). The version history of PRC_LMP v1 through v12, including when MGHG was added, is therefore unconfirmed.
- I did not check what the `POS` and `GROUP` columns mean.

---

## 2. Query limits, rate limiting, error responses, outages

### Takeaway
The documented hard limits are 31 days per request (error 1004), at most 10 explicit nodes per request (error 1017), and one operating day per request for ALL/ALL_APNODES. CAISO enforces a global rate limit per TCP source, and violations return HTTP 429. Older guidance and the community convention are about 1 request every 5 s. Errors come back as an XML file inside a normal HTTP 200 zip, so a status code of 200 does not mean you got data.

### Cited Findings
- The OASIS error code table includes: 1000 "No data returned for the specified selection"; 1001 invalid parameters; 1002 invalid datetime format; 1003 "Timed out waiting for query response"; **1004 "Data can be requested for period of 31 days only"**; 1005 report name does not exist; 1008 out of memory; 1010 system error; 1012 connection refused; 1013 resources unavailable; **1014 "Start Date is beyond the limit"**; **1015 "GroupZip DownLoad is in Processing, Please Submit request after Sometime"**; 1016 GROUPID does not exist; **1017 "Please select a maximum of 10 nodes or use the ALL option"**; 1018 multiple hours not allowed; 1020 version missing or invalid. — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf). Note that 1015 means a GroupZip file is still being built. It is not a "too many requests" code, so the "1015 = too many requests" idea in the brief is wrong according to the spec.
- **Observed:** a PRC_LMP DAM request for one node covering 2024-03-01 to 2024-04-20 (51 days) returned a zip containing XML with `<m:ERR_CODE>1004</m:ERR_CODE><m:ERR_DESC>Data can be requested for period of 31 days only</m:ERR_DESC>`. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20240301T08:00-0000&enddatetime=20240420T07:00-0000&market_run_id=DAM&node=TH_NP15_GEN-APND)
- **Observed:** a DAM request for 2020-01-01 returned HTTP 200 with a zip containing XML `ERR_CODE 1000 "No data returned for the specified selection"`. This is how the 39-month retention cutoff shows up. Out-of-retention dates do not get a distinct error code. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20200101T08:00-0000&enddatetime=20200102T08:00-0000&market_run_id=DAM&node=TH_NP15_GEN-APND)
- The FAQ says differing reports have differing date-range limits ("One report may limit a user to 1 full day, while another may limit a user to 31 days"), and that some failed reports still return partial data "from the starting point and run to the range limit." — [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)
- CAISO's 2024 Application Delivery Resiliency material says the global rate limit is "30 per second across all the WS below combined per TCP source… (1800 connections per minute)" and "The Global Rate Limit is enforced by namespace: WS (above), OASIS, and ADS." It points to "Technical-Specification-Rate-Limits-and-AUP-Implementation-v3.0.pdf" on developer.caiso.com. The same deck lists OASIS at `http://oasis.caiso.com` as part of the new-infrastructure cutover. — [CAISO Application Delivery Resiliency Forum, Feb 28 2024](https://www.caiso.com/documents/presentation-applicationdeliveryresiliencyforum-feb282024.pdf)
- A 2015 issue states "CAISO now limits access to 1 request every 5 seconds" and cites CAISO's Fall 2015 OASIS release notes v1.1. It also says requests should retry on a 429 status. — [WattTime/pyiso issue #43 (Oct 2015)](https://github.com/WattTime/pyiso/issues/43)
- gridstatus source comment: `# NOTE: OASIS rate-limits ~1 request per 5s; pace daily chunks to stay under it.` Its DAM wrapper uses `sleep=5` after every request. On HTTP 429 it logs "CAISO rate limit exceeded" and, by default, returns None. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- OASIS also has a staging host, `oasismap.caiso.com` (MAPStage). — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)

### Inferences
- The OASIS-specific per-IP limit in the current AUP spec is not public. Pace requests at no more than one every 5–6 s and run them one at a time, with no parallel workers per IP. Treat HTTP 429, 5xx, connection errors, an empty or invalid zip, and XML error codes 1003, 1010, 1012, 1013 and 1015 as retryable with exponential backoff and jitter, honouring Retry-After if present. Treat 1000 as "no data": possibly out of retention, possibly not yet published. Treat 1001, 1002, 1004, 1005, 1016, 1017 and 1020 as permanent bugs in the request.
- Always open the zip and check whether the payload is CSV or an XML error. Never decide success from the HTTP status alone.
- A SLURM job on a shared cluster may reach the internet through a shared NAT IP. Other users hitting OASIS from the same IP would then count against the same per-source limit.

### Gaps
- I found no public document describing OASIS scheduled maintenance windows, and no list of historical outages.
- I could not read the AUP v3.0 spec on developer.caiso.com, which requires registration, so the exact current OASIS limit is unconfirmed.

---

## 3. How far back DAM LMP history is available (is 2016 still downloadable?)

### Takeaway
2016–mid-2023 is **not** available from the live OASIS API, which keeps about 39 months. It **is** available from CAISO's Historical OASIS Data Downloader: a requester-pays S3 bucket `caiso-oasis-s3-prod-groupzips` in us-west-1, with one v12 CSV zip per operating day from 2016-01-01 onward. I found 3,650 of the 3,653 days for 2016–2025 there. 2025-04-03, 04-04 and 04-05 are missing, and those days are still inside the live OASIS window.

### Cited Findings
- "The OASIS data retention for the majority of the reports available is the previous 39 months." — [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf)
- In gridstatus issue #809 (Mar 2026), a request for Jan–Feb 2020 DAM LMPs failed with "No data found". The maintainer said this was OASIS retention, not a bug, and that "the earliest DAM LMP data still available was from about November 24, 2023" as of Mar 6 2026. He pointed users to the hosted Grid Status API for older data. — [gridstatus issue #809](https://github.com/gridstatus/gridstatus/issues/809)
- CAISO notice dated 11/11/2025: the "Historical OASIS Data Downloader" is live, linked from the OASIS homepage under System Help. It covers Day-Ahead and Real-Time market pricing data with bulk download. Files are stored in AWS S3. Users "create and set up their own AWS account". Credentials are not needed to search but are needed to download, download costs fall on the user (AWS Requester Pays), and the site "is not intended for operational use." The URL is `https://oasis-bulk.caiso.com/`, and there is a User Guide at `https://caiso.bravais.com/s/432/In-Application_Link`. — [CAISO notice: New tool now available on CAISO OASIS website](https://www.caiso.com/notices/new-tool-now-available-on-caiso-oasis-website)
- **Observed (from the downloader's public JavaScript bundle `static/js/main.57e99faa.js`):** the app downloads with the AWS SDK using `Bucket:"caiso-oasis-s3-prod-groupzips"`, `region:"us-west-1"` and `RequestPayer:"requester"`. Its connection test fetches the key `DAM_LMP/2024/04/20240401_20240401_DAM_LMP_GRP_N_N_v12_csv.zip`. — [oasis-bulk.caiso.com](https://oasis-bulk.caiso.com/)
- **Observed:** the app calls unauthenticated JSON endpoints. `GET https://oasis-bulk.caiso.com/prod/bucketmetadata` lists 24 groups with date coverage. `GET https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=YYYY-MM-DD&endDate=YYYY-MM-DD` returns objects with `key`, `size`, `fileName`, `lastModified`, `groupName`, `oprDate` and `oprHour`. A full calendar year can be requested in one call. — [bucketmetadata endpoint](https://oasis-bulk.caiso.com/prod/bucketmetadata); [search endpoint](https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2016-01-01&endDate=2016-01-05)
- **Observed:** bucketmetadata gives `DAM_LMP: dateFrom 01-Jan-2016, dateTo 17-Dec-2026, fileCount 4001`. Other groups include DAM_MPM_LMP, DAM_SPTIE_LMP, RUC_LMP, RTM_LMP, RTPD_LMP, HASP_LMP, DAM_PRC_AS (from 2009) and RTM_LAP (from 2018-04). DAM_ALL and RTM_ALL have fileCount 0. The bucket holds price groups only, with no load or demand groups. — [bucketmetadata endpoint](https://oasis-bulk.caiso.com/prod/bucketmetadata)
- **Observed:** search results by year for DAM_LMP. Each year has one file per day, all `*_DAM_LMP_GRP_N_N_v12_csv.zip`, with no duplicates.
  - 2016: 366 files, 2.75 GB, 6.25–9.84 MB per day
  - 2017: 365 files, 3.25 GB
  - 2018: 365 files, 3.38 GB
  - 2019: 365 files, 3.38 GB
  - 2020: 366 files, 3.71 GB
  - 2021: 365 files, 3.62 GB
  - 2022: 365 files, 4.27 GB
  - 2023: 365 files, 4.75 GB
  - 2024: 366 files, 4.91 GB
  - 2025: **362 files, missing 2025-04-03, 2025-04-04 and 2025-04-05**, 5.01 GB, 11.8–16.2 MB per day
  - **Total for 2016–2025: about 39.0 GB zipped.** — [search endpoint, e.g. 2025](https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2025-01-01&endDate=2025-12-31)
- **Observed:** the bulk files have the same name as the live GroupZip output (`20251231_20251231_DAM_LMP_GRP_N_N_v12_csv.zip`, and the same 15,627,591-byte size for 2025-12-31). This strongly suggests the bucket archives cached GroupZip results with the same inner CSV layout as section 1. `lastModified` for 2016 files is either 26-Dec-2024 or 10-Mar-2026, so some old days were regenerated in 2026. — [search endpoint](https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2016-01-01&endDate=2016-01-05); [observed GroupZip](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12)
- **Observed:** an anonymous S3 list request returns 403 "Anonymous users cannot invoke requests against Requester Pays buckets. Please authenticate." Downloading needs AWS credentials plus `RequestPayer=requester`, for example `aws s3 cp --request-payer requester` or boto3 `get_object(..., RequestPayer='requester')`. — [S3 endpoint](https://caiso-oasis-s3-prod-groupzips.s3.us-west-1.amazonaws.com/?list-type=2&prefix=DAM_LMP/2016/01/&max-keys=2)
- Third-party sources describe OASIS LMP history from April 2009 (ISO-DART) or as far back as 2009 (PCI). These refer to what OASIS used to serve before retention was enforced, and the retention statement above contradicts them. — [ISO-DART CAISO guide](https://software.llnl.gov/ISO-DART/isos/caiso/overview.html); [PCI Energy Solutions](https://www.pcienergysolutions.com/2025/05/01/how-to-find-historical-busbar-nodal-prices-in-u-s-electricity-markets/); contradicted by [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf) and [gridstatus #809](https://github.com/gridstatus/gridstatus/issues/809)

### Inferences
- Recommended source plan:
  - **S3 bulk** for every day it has: 3,650 GETs, about 39 GB, a single-digit to low-double-digit USD egress bill at standard S3 internet egress rates (verify current AWS pricing). Use the `/prod/search` listing, or `ListObjectsV2` with requester-pays, as the manifest. Record the size of every file and verify it after download.
  - **The OASIS GroupZip API** for the three missing April 2025 days, and for anything after the bulk coverage. Those days are inside the ~39-month window until about mid-2028.
- The retention window rolls forward. A pipeline that depends on the OASIS API for 2023–2025 will lose access to those dates over time, so move all historical downloads to S3 early. Bulk files are regenerated now and then (2026 `lastModified`), so record `lastModified` and size in the manifest to detect re-publication.
- A cluster job needs AWS credentials, through an environment variable, `~/.aws/credentials` or a profile, kept out of the repo. AWS account creation is a human step the user must do.

### Gaps
- I could not open a 2016 bulk file without AWS credentials. That 2016–2020 files have exactly the same columns and all five components, including an MGHG file, is inferred from the "v12" file name and is not verified.
- The User Guide's content (bravais link) was not retrieved. Whether the bulk tool has a documented API, terms of use or rate limits is unknown. The `/prod/search` endpoint is undocumented and could change.
- Whether the bulk archive is complete for all nodes on all days is unverified, beyond file counts and sizes.

---

## 4. How the node set changes over time (counts, node lists, additions/retirements)

### Takeaway
On 2025-12-31 the DAM all-node file held **17,047 distinct NODE values**: about 14.7k pnodes (GRP_TYPE=ALL) and 2,378 APnodes (GRP_TYPE=ALL_APNODES), including trading hubs and DLAPs. The node count grew strongly over the decade. Daily zip size roughly doubled from 2016 (~7.5 MB) to 2025 (~13.7 MB). Node metadata is available from OASIS ATLAS queries ATL_PNODE, ATL_APNODE and ATL_PNODE_MAP, version 1.

### Cited Findings
- **Observed (2025-12-31 DAM GroupZip):** 17,047 nodes; 409,056 rows per component; 17,041 nodes with all 24 hours, 3 nodes with only 8 hours and 3 with only 16 hours. Name patterns: about 7,912 contain `LNODE`, about 3,776 end in `_N###`, 2,381 end in `-APND`, and 9 start with `TH_`. Rows per component: GRP_TYPE ALL 351,984 (=14,666 × 24) and ALL_APNODES 57,072 (=2,378 × 24). — [observed GroupZip](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12)
- gridstatus node reference queries:
  - `ATL_PNODE_MAP` (version 1, `pnode_id=ALL`) returns APNODE_ID and PNODE_ID mapping.
  - `ATL_PNODE` (version 1, `Pnode_type=ALL`) lists pricing nodes.
  - `ATL_APNODE` (version 1, `APnode_type=ALL`) lists aggregated pricing nodes.
  - gridstatus drops duplicates in these because "OASIS repeats effective records across consecutive 31-day query windows". — [gridstatus caiso_constants.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso_constants.py); [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- gridstatus labels Location Type by name pattern: "AP Node" if the name ends in `-APND`, "Trading Hub" for `TH_NP15_GEN-APND`, `TH_SP15_GEN-APND` and `TH_ZP26_GEN-APND`, "DLAP" if it starts with `DLAP_`, and otherwise "Node". — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- Bulk DAM_LMP zip sizes rose year by year: 2016 total 2.75 GB to 2025 total 5.01 GB (the 2025 total is for 362 days). — [bulk search endpoint](https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2016-01-01&endDate=2016-12-31)

### Inferences
- If node count scales with zip size, 2016 had roughly 9–10k nodes and 2025 about 17k. This is an estimate only. The real per-year count should be computed from the downloaded files as the union of NODE per day.
- The union of nodes across 10 years will be larger than any single day's count, plausibly well over 20k, because of renames and retirements. A wide "one column per node" table will be mostly NaN for nodes that did not exist for the whole period. Keep a node-activity table with first and last seen date and hours present, built from the data itself.
- Partial-day nodes exist even inside one day (8 or 16 of 24 hours). The pipeline must not assume every node has every hour.
- ATL_* reference queries are also limited to 31 days and fall under 39-month retention. Effective-dated node history back to 2016 may not be obtainable from OASIS. Deriving node lifetimes from the price files themselves is the most reliable route.

### Gaps
- I have no verified per-year node counts for 2016–2024.
- I did not test the ATL_* queries myself, so I have no data on their retention or on whether they carry BAA, zone or coordinates. A parallel researcher may cover this.

---

## 5. Non-CAISO nodes (WEIM/EDAM) in DAM results and how to filter to the CAISO BA

### Takeaway
The DAM all-node file is not limited to CAISO-BA nodes. On 2025-12-31 it included at least 325 nodes of WEIM BAAs (AVA_, AZPS_, BPAT, PACE/PACW, NEVP and others) whose DAM prices were all exactly 0 for every component. EDAM went live on May 1, 2026 with PacifiCorp, so 2026+ DAM files will include real day-ahead prices outside the CAISO BA. That is outside the 2016–2025 scope but matters for future extensions.

### Cited Findings
- **Observed:** in the 2025-12-31 DAM file, 325 nodes match WEIM-BAA prefixes (AVA_, AVRN_, AZPS_, BPAT, PACE, PACW, NEVP, PSEI, SRP_, TEPC, WALC, NWMT, BANC, IPCO, PNM and similar), for example `AVA_AVA.COLSTRIP-APND`, `AZPS_FOURCORNE500_TEPC-APND`. All had LMP=0.0. At HE12 there were exactly two distinct MCE values: 46.43461 at 16,719 nodes and 0.0 at 325 nodes. — [observed GroupZip](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12). The prefix list is my heuristic, not a CAISO classification.
- The spec describes the RT interval LMP report as including "Pnodes and APnodes in ISO, EIM and non-EIM external networks", and GHG items as "GHG price for EIM pnode and apnode". — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- EDAM launched May 1, 2026 with PacifiCorp. Portland General Electric is scheduled to join in October 2026, with four more utilities in 2027. — [PacifiCorp news release](https://www.pacificorp.com/about/newsroom/news-releases/extended-day-ahead-market-live.html)
- EDAM parallel operations began the week of Feb 3, 2026. — [CAISO Energy Matters blog](https://www.caiso.com/about/news/energy-matters-blog/parallel-operations-another-milestone-on-the-way-to-edam-go-live)

### Inferences
- Recommended CAISO-BA filter, from most to least reliable:
  1. Use the node-to-BAA attribute from ATL_PNODE / ATL_APNODE / ATL_PNODE_MAP, if available. A parallel researcher may cover this.
  2. Drop nodes whose DAM LMP and all components are identically 0 for every hour of the day. Pre-EDAM, those are the non-participating WEIM nodes in DAM.
  3. Use a name-prefix exclusion list as a fallback.
- Record the filter decision per node in the node-mapping file so it can be audited. Inside CAISO, legitimate prices can also be exactly 0 at some hours, so the all-zero rule must use the whole day and all components, not single hours.
- When the year range is extended into 2026+, EDAM nodes will have non-zero DAM prices from 2026-05-01. A zero-price filter would then let them through, so a BAA-based filter is needed.

### Gaps
- I did not check whether 2016-era DAM files also contain zero-price EIM nodes. The EIM began Nov 2014, so it is plausible.
- I found no CAISO document that says which BAAs' nodes appear in DAM PRC_LMP output.

---

## 6. Component changes over time: GHG, sums, rounding, caps/floors, corrections

### Takeaway
LMP equals MCE + MCC + MCL + MGHG exactly to the published 5 decimals. DAM MGHG was 0 for every node on the sampled 2025 day, since GHG pricing applied to EIM real-time and not the CAISO DAM before EDAM. Price-cap regimes changed on trade date 2021-03-20, when FERC Order 831 raised the hard energy bid cap to $2,000/MWh with a $1,000 soft cap. DAM prices are provisional until the price-correction window closes, three business days after the trade date. Corrected prices simply overwrite the old values on OASIS.

### Cited Findings
- **Observed:** for all 409,056 node-hours on 2025-12-31, |LMP − (MCE+MCC+MCL+MGHG)| ≤ 1e-4. There were zero mismatches, and MGHG was 0 for every row. The 2025-11-02 two-node sample also had zero mismatches. Values carry up to 5 decimals (e.g. 3.78796). — [observed GroupZip](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12)
- In the 2017 spec, PRC_LMP (DAM) listed only the congestion, energy, loss and total LMP items. GHG items (`LMP_GHG_PRC`, "GHG price for EIM pnode and apnode") were listed for the real-time reports (HASP, RTPD, INTVL) and for SPTIE. — [OASIS Interface Spec v4.3.5](https://www.caiso.com/Documents/OASIS-InterfaceSpecification_v4_3_5Clean_Spring2017Release.pdf)
- Order 831 compliance was deployed effective trade date March 20, 2021, with a $2,000/MWh hard energy bid cap and a $1,000/MWh soft cap. — [CAISO notice: FERC Order 831 compliance deployment, trade date 03/20/21](https://www.caiso.com/documents/fercorder831complianceinitiativedeploymenteffective-tradedate032021.html). FERC's letter order gives a tariff effective date of March 21, 2021. — [Sep 21 2020 letter order ER19-2757](https://www.caiso.com/Documents/Sep21-2020-Letter-Order-Accepting-FERC-Order-No-831-Revisions-ER19-2757.pdf)
- Phase 2 (import bidding and market parameters) deployed effective trade date June 13, 2021. — [CAISO notice](https://www.caiso.com/documents/fercorderno831marketparameters-importbiddingenhancementsdeploymenteffective-tradedate061321.html)
- Tariff Section 35: all prices are provisional until the price-correction process completes. For the DAM, the price-correction process for a Trading Day must end no later than the end of the third Business Day after it. — [CAISO Tariff Section 35 (as of May 1 2026)](https://www.caiso.com/documents/section-35-market-validation-and-price-correction-as-of-may-1-2026.pdf)
- Since trade date Oct 28, 2024, OASIS has a daily "Price Correction Summary" report under ATLAS REFERENCE > Messages. Once corrected prices replace invalid ones, "OASIS will not display the invalid prices". Corrections overwrite earlier values, and there is no history of versions. — [CAISO readiness notes: new Price Correction Summary report in OASIS](https://www.caiso.com/documents/readiness-notes-new-price-correction-summary-report-in-oasis.pdf)
- CAISO publishes weekly price-correction reports, for example 2017, 2019, 2022–2024. — [Weekly Price Correction Report Sep 25–29 2017](https://www.caiso.com/Documents/WeeklyPriceCorrectionReportSep25-29_2017.pdf); [Sep 16–20 2024](https://www.caiso.com/documents/weekly-price-correction-report-sep-16-20-2024.pdf)

### Inferences
- For a training dataset, include a `validation` check of |LMP − Σcomponents| ≤ 1e-3 per row. Expect MGHG ≈ 0 throughout the CAISO-BA DAM for 2016–2025, so it can be stored but will carry no signal.
- Data for 2016–2025 is long past its correction window, so it is final. Only re-pull or verify recent days if they are collected within a few business days of the trade date. The bulk file `lastModified` can flag regeneration.
- Price-distribution regime breaks (cap change 2021-03-20, and EDAM in 2026) should be noted in the dataset docs. Sanity bounds should be wide, roughly −$2,000 to +$2,500/MWh, so that real scarcity or penalty prices are not flagged as errors.

### Gaps
- I could not verify the energy bid floor of −$150/MWh or the exact LMP penalty-price bounds before and after 2021. The search found no confirming CAISO source.
- I could not confirm when (which OASIS version) MGHG became a column in DAM PRC_LMP output, or whether 2016 bulk files contain an MGHG CSV.

---

## 7. Time conventions (OPR_DT/OPR_HR, GMT, DST)

### Takeaway
OPR_DT is the Pacific operating date and OPR_HR is hour-ending 1–24 in Pacific prevailing time. INTERVALSTARTTIME_GMT and INTERVALENDTIME_GMT are UTC (`-00:00`). On spring-forward days there are 23 rows and **OPR_HR 3 is skipped** (1, 2, 4, …, 24). On fall-back days there are 25 rows and **the repeated hour is labelled OPR_HR=25**, sitting chronologically between HE2 and HE3. Sort and key on INTERVALSTARTTIME_GMT, never on (OPR_DT, OPR_HR).

### Cited Findings
- **Observed (2025-11-02, fall back):** HE1=07:00Z, HE2=08:00Z, **HE25=09:00Z**, HE3=10:00Z, … HE24=2025-11-03T07:00Z. That is 25 hours in total. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20251102T07:00-0000&enddatetime=20251103T08:00-0000&market_run_id=DAM&node=TH_NP15_GEN-APND,0096WD_7_N001)
- **Observed (2024-03-10, spring forward):** 23 rows; 08:00Z→HE1, 09:00Z→HE2, 10:00Z→**HE4**. HE3 does not exist. — [observed request](https://oasis.caiso.com/oasisapi/SingleZip?resultformat=6&queryname=PRC_LMP&version=12&startdatetime=20240310T08:00-0000&enddatetime=20240311T07:00-0000&market_run_id=DAM&node=TH_NP15_GEN-APND)
- Request datetimes are in GMT, format `yyyymmddThh24:mi-0000`. An operating day starts at 07:00Z during PDT and 08:00Z during PST, e.g. `20250402T07:00-0000`. — [CAISO OASIS FAQ](https://www.caiso.com/documents/oasis-frequently-asked-questions.pdf); gridstatus uses `"%Y%m%dT%H:%M-0000"` — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- The CSV feed's `OPR_INTERVAL` is 0 for DAM hourly rows. — observed, same request as above

### Inferences
- Canonical time key: `interval_start_utc` (tz-aware UTC). Derive `interval_start_local` as tz-aware America/Los_Angeles, keep `opr_date` and `opr_hour` (1–25 as published), and add a `local_hour_ending` that is DST-correct. Each year has 8,760 or 8,784 hourly UTC rows with no duplicates or gaps. The 10-year span 2016–2025 has 87,672 hours (3 leap years × 8,784 + 7 × 8,760).
- For a GroupZip/ALL request, the start datetime for an operating day D must be local midnight converted to UTC (07:00Z or 08:00Z depending on DST on D).

### Gaps
- I did not check the bulk archive's 2016 DST days directly, though they should follow the same convention.

---

## 8. The gridstatus library and the gridstatus.io hosted API

### Takeaway
gridstatus 0.37.0 (Oct 23 2026) wraps the same OASIS calls: one day per request for all nodes, a 5 s sleep, and 3 retries. It **cannot reach anything older than about 39 months**, because it only calls the live OASIS API. It also holds a full pivoted day in memory and returns None on 429 by default. For a 10-year pull, gridstatus adds little over calling S3 and OASIS directly with your own retry and checkpoint logic. The hosted gridstatus.io API has the history, but its free tier is 500k rows per month, far too small for billions of rows.

### Cited Findings
- The latest gridstatus on PyPI is 0.37.0, uploaded 2026-10-23, requiring Python >=3.10,<3.15. — [PyPI gridstatus JSON](https://pypi.org/pypi/gridstatus/json)
- `get_lmp` is deprecated in favour of `get_lmp_day_ahead_hourly`, which calls `_get_lmp(locations="ALL", sleep=5)`. Locations can be `None` (the three trading hubs by default), a list (sent as `node=`), `"all"` (`grp_type=ALL`) or `"all_ap_nodes"` (`grp_type=ALL_APNODES`). — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- Chunking from `_determine_lmp_frequency`: DAM with all nodes uses `"1D"`, RT with all nodes uses `"1h"`, and explicit nodes use `"31D"`. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- Retry logic in `_get_oasis`: default `max_retries=3`. On a non-200 response it sleeps `sleep` and multiplies `sleep *= retry_num`. On 429 with `raise_on_oasis_error=False` it logs and returns None. It sleeps after every successful parse, and an empty result raises `NoDataFoundException`. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- Output columns: `Time, Interval Start, Interval End, Market, Location, Location Type, LMP, Energy, Congestion, Loss, GHG`. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py)
- gridstatus issue #809: pre-retention requests fail, and the maintainer recommends the hosted API for history. — [gridstatus #809](https://github.com/gridstatus/gridstatus/issues/809)
- gridstatus.io hosted API free plan: 500,000 rows per month. Usage is metered on rows returned, and paid limits are per account via `/api_usage`. — [gridstatusio client README](https://github.com/gridstatus/gridstatusio); [Grid Status docs llms-full](https://docs.gridstatus.io/llms-full.txt)

### Inferences
- One all-node DAM day is about 409k node-hours, or about 2.05M long rows across five components. A single day exceeds the hosted free tier. The hosted API only makes sense on a paid or enterprise plan.
- If gridstatus is used at all, use it only for the recent window and the local test script (small live pull), with `raise_on_oasis_error=True` and the pipeline's own retry wrapper. Its default of returning None on 429 could silently drop days unless the caller checks.

### Gaps
- I did not confirm the exact hosted-API dataset ID for CAISO DA hourly LMP (likely something like `caiso_lmp_day_ahead_hourly`) or its historical start date.
- I did not review gridstatus GitHub issues on DST or memory beyond #809. The issue search page showed only #809, #523 and #26 for "caiso lmp".

---

## 9. Data volume and download-time estimate

### Takeaway
For 2016–2025, all DAM nodes, five components: about 39 GB zipped (measured from the bulk listing). That is roughly 0.85–0.9 TB of uncompressed CSV and on the order of 4–5 billion long-format rows (≈0.9–1.0 billion node-hours). Download time is dominated by bandwidth, not rate limits, when S3 is used: 3,650 objects. Through OASIS it would be at least 3,653 sequential requests at ≥5 s plus transfer time, about 1–2 days of wall clock, but only for the window OASIS still holds.

### Cited Findings
- Measured bulk sizes: total 39.0 GB zipped for 2016–2025; 2016 ≈ 7.5 MB per day, 2025 ≈ 13.8 MB per day. — [bulk search endpoint](https://oasis-bulk.caiso.com/prod/search?prefix=DAM_LMP&startDate=2025-01-01&endDate=2025-12-31)
- Measured for one day (2025-12-31): a 15.6 MB zip expanding to 5 CSVs totalling ≈350 MB. That is 409,056 node-hours × 5 = 2,045,280 rows, for 17,047 nodes. — [observed GroupZip](https://oasis.caiso.com/oasisapi/GroupZip?groupid=DAM_LMP_GRP&startdatetime=20251231T08:00-0000&resultformat=6&version=12)
- OASIS pacing convention: about 1 request per 5 s. — [gridstatus caiso.py](https://raw.githubusercontent.com/gridstatus/gridstatus/main/gridstatus/caiso/caiso.py); [pyiso #43](https://github.com/WattTime/pyiso/issues/43)

### Inferences
- Scaling rows by zip bytes (2.05M rows per 15.6 MB) gives 39.0 GB ≈ 5.1 B long rows, or ≈1.0 B node-hours. This is approximate, because compression ratio varies with node-name mix.
- Parquet with a dictionary-encoded node ID and float32 or float64 prices should be far smaller than CSV. A rough guess is tens of GB for the long format. A wide table of ~87,672 hourly rows by more than 20k nodes × 5 components is well over 100k columns, which is impractical in one Parquet file. Split it by year, month or node group, or keep long format as the master. A separate output-format researcher may cover this.
- Memory: process one day (≈350 MB of CSV) at a time and write to Parquet per day or month. Peak RAM for a pandas read of one component file (~70 MB, 409k rows) is modest, on the order of a few hundred MB. Avoid concatenating years in memory.

### Gaps
- I have no measured download throughput from the Cornell Tech cluster. Whether its compute nodes have outbound internet and AWS access is unknown and was flagged by the user.

---

## 10. Other bulk sources of the same data

### Takeaway
The only official complete bulk source for 2016+ is CAISO's Historical OASIS Data Downloader (S3). Third-party options are the gridstatus.io hosted API (paid for this volume), and tools like ISO-DART or community downloaders that call the same retention-limited OASIS API. I found no complete free academic or Kaggle mirror of all-node DAM LMP for 2016–2025.

### Cited Findings
- Historical OASIS Data Downloader: S3, requester-pays, DAM and RT prices from 2016. — [CAISO notice](https://www.caiso.com/notices/new-tool-now-available-on-caiso-oasis-website); [bulk metadata](https://oasis-bulk.caiso.com/prod/bucketmetadata)
- The gridstatus maintainer points users to the hosted Grid Status API for data older than OASIS retention. — [gridstatus #809](https://github.com/gridstatus/gridstatus/issues/809)
- LLNL ISO-DART: a Python tool for the CAISO OASIS API covering LMP for all markets, load forecasts and more. It uses the same OASIS endpoints. — [ISO-DART CAISO guide](https://software.llnl.gov/ISO-DART/isos/caiso/overview.html)
- Community downloaders exist, for example romilandc/CAISO-OASIS-LMP-downloader ("download years worth of LMP data…") and JoshEichman/CAISO-Data-Tools (MATLAB). Both call OASIS and are therefore subject to the 39-month limit. — [romilandc/CAISO-OASIS-LMP-downloader](https://github.com/romilandc/CAISO-OASIS-LMP-downloader); [JoshEichman/CAISO-Data-Tools](https://github.com/JoshEichman/CAISO-Data-Tools/blob/master/OASIS-API/CASIO_data_download.m)
- A third-party marketplace summary says OASIS keeps ~39 months online and that older data back to 2016 is in the Historical OASIS Data Downloader. This is consistent with the CAISO notice. — [Fibric CAISO OASIS integration page](https://www.fibric.io/integrations/c/sg-caiso-oasis)

### Inferences
- Use S3 bulk as the primary source and OASIS as gap-fill. There is no need to depend on paid third parties.

### Gaps
- I did not search Kaggle, EIA, LBNL or Zenodo specifically. EIA publishes hub-level wholesale prices, not nodal, but I did not verify that here. No complete nodal mirror is known to me with a citation.
