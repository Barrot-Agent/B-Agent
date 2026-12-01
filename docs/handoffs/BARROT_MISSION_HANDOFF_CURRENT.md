# Barrot — Canonical Operational Handoff

**As of:** 2026-12-01  
**Repository:** https://github.com/Barrot-Agent/B-Agent  
**Canonical current state:** this file. The two root-level append-only handoff files are historical logs; their full content is preserved in Git history at [the pre-summary branch commit](https://github.com/Barrot-Agent/B-Agent/tree/edd46f73ef72197cef958277f55aa9b1317f80a6). Do not append to those near-1-MiB logs again.

## 1. Mission portfolio and shared architecture

Three co-equal priority-1 missions; none is subordinate:
1. XRP intelligence and measured prediction-engine mastery.
2. Professional audio production.
3. Long-horizon continuity and capability development.

Barrot V3 remains the shared execution, orchestration, provenance, safety, verification and governance foundation. Mission-specific XRP, audio and continuity code/evaluation remain separate. The main mission manifest and packaged manifest preserve all three priorities. The main scheduler's round-robin selection persists across fresh processes; `tests/test_mission_portfolio_cross_process.py` verifies two complete three-mission cycles and cursor/history integrity.

**DESIGNED:** co-equal portfolio, shared V3 governance, separate domain acceptance.  
**EXECUTED / VERIFIED:** main registry and cross-process scheduler test passed on current main.  
**Not yet verified:** independent-host state transfer, automatic encrypted/network synchronization, complete cross-host stale/conflict resolution.

## 2. Repository and integration state

- **Current main SHA:** `0de1c73760b3dde244cc1b9986da29719409e85c`.
- Recursive main tree: **3,281 entries**, response not truncated.
- Latest main CI after the three-mission merge [#46645659656](https://github.com/Barrot-Agent/B-Agent/actions/runs/46645659656): **4,862 passed, 4 skipped, 11 warnings, 21 subtests; 74.77% coverage**. Main dependency audit [#46645659750](https://github.com/Barrot-Agent/B-Agent/actions/runs/46645659750) and Money audit [#46645659638](https://github.com/Barrot-Agent/B-Agent/actions/runs/46645659638) passed. Merge #1721 triggered automatic GitHub Pages publication [#46645645936](https://github.com/Barrot-Agent/B-Agent/actions/runs/46645645936); no manual deployment was performed.
- Open PR inventory: **#1728 and #1727 only**.
  - **#1728 — active audio integration:** branch `integration/audio-brief-sample-playback-successor-20261201`; last fully tested head before this handoff-file addition: `edd46f73ef72197cef958277f55aa9b1317f80a6`; non-draft, mergeable, 11 commits ahead / 0 behind, 6 changed files before this new handoff file. Classification: **technically ready; merge blocked by unknown approval/protection policy**.
  - **#1727 — draft predecessor:** 2 commits, 76 behind, same sample-playback objective. Classification: **superseded source**. Keep open until #1728 is merged and its content is verified on main; then close only #1727 with an explicit cross-reference.
- Exact-head checks on #1728 at `edd46f73`: full repository suite [#46663907651](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907651) **4,875 passed, 4 skipped, 11 warnings, 21 subtests; 74.86% coverage**. Money audit [#46663907577](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907577), dependency audit [#46663907638](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907638), conflict-integrity [#46663907751](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907751), PR-event merge readiness [#46663907571](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907571), and audio integration [#46663907704](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907704) passed. A separate push-event readiness run failed closed because the push event had no PR context; it is not a test failure.
- **Do not merge #1728 yet.** It has zero submitted reviews and zero requested reviewers. GitHub branch-protection read returns HTTP 403; the visible `Fall Back` ruleset is disabled, so the effective required approval count and active protection rules are unknown. The read-only merge-readiness workflow explicitly does not impose approvals or branch protection. Green CI is not approval evidence. Never bypass protection. No merge or source-PR closure occurred in this run.

## 3. XRP intelligence and prediction

### Ingestion and model readiness
- Latest main ingestion [#46655121574](https://github.com/Barrot-Agent/B-Agent/actions/runs/46655121574), data cutoff **2026-12-01T13:20:05.936780Z**, snapshot `831999fada1ed0a94916e37ca06a0e812828dbaac618f02b4da41a794099af2b`.
- 34 source receipts: 21 retained raw payloads, 13 digest-only; receipt-chain sequence 264; 355 feature records across 12 source groups; 264 snapshots; 60,557 history records; SQLite integrity `ok`. There were 18 source failures, including region/provider restrictions. Do not proxy or bypass 403/451 responses.
- Drift remains `INSUFFICIENT_DATA` (0/206 features evaluated); walk-forward output has 1,008 rows at the 1-hour horizon only and remains partial/blocked. Model eligibility is false. **No directional forecast issued, no paper trade and no real-money action.**
- Main Cross Analysis [#46661199260](https://github.com/Barrot-Agent/B-Agent/actions/runs/46661199260) succeeded, but its latest sentiment input was stale (last entry 2026-10-27; about 850 hours old) and descriptive only.
- Event capture correction: the 13:20 hourly run had zero receipt-linked events because it did not run the daily event-source capture. The scheduled daily capture [#46548912497](https://github.com/Barrot-Agent/B-Agent/actions/runs/46548912497), started 2026-12-01T00:53:36Z, captured 7 of 13 curated primary pages and linked **7 unique event receipts** to 7 of 159 timeline events. It produced 11 digest-only receipts; completeness remains false. Four SBI pages failed marker validation (SBI/Circle investment, SBI/Circle JV, SBI/Startale Open Standard, SBI VC Trade/RLUSD); two pages returned HTTP 403 (Coinbase RLUSD blog, PNC/Coinbase USDC release). Preserve these gaps; do not weaken markers or evade access controls.

### Japan SBIC identity — resolved from primary sources
Japan's **SBIC East / Central / West** are three regional *Small and Medium Business Investment & Consultation* companies, not SBI Holdings, Inc. METI lists Tokyo, Nagoya and Osaka as separate corporations supporting SME investment and growth under the special-law framework. Official company pages identify:
- Tokyo SBIC East: Tokyo Small and Medium Business Investment & Consultation Co., Ltd.; established 1963-11-15; eastern territory of 18 prefectures.
- Nagoya SBIC Central: Nagoya Small and Medium Business Investment & Consultation Co., Ltd.; established 1963-11-18; Aichi, Gifu, Mie, Toyama and Ishikawa.
- Osaka SBIC West: Osaka Small and Medium Business Investment & Consultation Co., Ltd.; established 1963-11-20; western territory of 24 prefectures.
Primary references: [METI's three-company listing](https://www.meti.go.jp/intro/koueki_houjin/a_index_05.html), [Tokyo](https://www.sbic.co.jp/company/profile/), [Nagoya](https://www.sbic-cj.co.jp/company/about/), [Osaka](https://www.sbic-wj.co.jp/profiles/profile/), and the [SME Agency's investment-system guide](https://www.chusho.meti.go.jp/pamflet/g_book/2025/download/2025gbookall.pdf#page=39). No evidence links these three SBIC companies to SBI Holdings; acronym similarity is not affiliation.

### SBI / Circle / Ripple / Coinbase relationships
- SBI Holdings and SBI Shinsei Bank disclosed a combined **US$50m Circle equity investment** at Circle's June 2025 NYSE listing, split US$25m each. The same SBI release stated that SBI Group held approximately 9% of Ripple at that time and had formed SBI Ripple Asia with Ripple; it also described USDC distribution and the planned Circle JV. [SBI primary release, 2025-06-09](https://www.sbigroup.co.jp/news/2025/0609_15491.html).
- SBI Holdings disclosed establishment of the Circle Internet Holdings JV on 2025-08-22 for Japanese USDC use and digital-finance use cases. [SBI primary release](https://www.sbigroup.co.jp/news/2025/0822_15679.html).
- SBI VC Trade and Ripple announced RLUSD availability in Japan on 2026-06-24. VCTRADE support is **Ethereum-only**, not XRPL. [SBI VC Trade/Ripple primary release](https://www.sbigroup.co.jp/news/pr/2026/0624_16424.html).
- SBI Holdings and Startale joined Open Standard in October 2026 and said they were considering JPYSC/OUSD interoperability testing; the release does not announce a production service. [SBI primary release](https://www.sbigroup.co.jp/news/2026/1016_16665.html).
- Coinbase announced RLUSD access on Coinbase Prime, Exchange and app across XRPL, Base and Ethereum on 2026-10-28; it said Coinbase Global Exchange collateral support would follow and Ripple would provide liquidity on Base. This is a direct Coinbase–Ripple/RLUSD link, **not proof that XRP itself is collateral or that RLUSD usage creates XRP demand**. [Coinbase primary release](https://www.coinbase.com/blog/rlusd-is-now-available-on-coinbase).
- PNC's 2026-11-09 incoming USDC pilot is on Ethereum and powered by Coinbase Payment products. This is a Coinbase/USDC bank-payment rail, not an XRP or XRPL deployment. [PNC primary release](https://pnc.mediaroom.com/2026-11-09-PNC-Bank-Launches-Incoming-Stablecoin-Payments-for-Corporate-and-Institutional-Banking-Clients).

### Exact phrases and Kamilah Stevenson
- Exact-phrase research located `"actual capital"` in a 2026-04-10 24/7 Wall Street XRP-ETF article; its 84% retail / 15.9% institutional claim is an older Q4-2025-style snapshot and is now superseded by later Q3-2026 13F evidence. No reliable XRP-context match for `"ASK Coin"` or `"SBIC, ChatGPT SBIC"` was verified. One unrelated Permission Coin (ASK) result is not treated as the requested entity. Continue both as unresolved.
- The main public channel `@drkamilahstevenson` identifies as Kamilah Stevenson (about 142K subscribers / 1.2K videos); its description links to a Prescribe Wealth page, and the official site identifies Dr. Kamilah Stevenson as founder of MKS Health LLC. A separate `@KamilahStevensonXrpStocks` channel (2 subscribers / 14 videos) has no verified connection and is excluded. Sampled public video: [“This NEW Bank Deal Shows Exactly Where XRP Is Headed”](https://www.youtube.com/watch?v=vRlw4BV-cGE), dated 2026-10-20. It includes affiliate disclosures; treat as creator commentary, not primary evidence. Full 1.2K-video inventory is not complete.

## 4. Professional audio production

- Exact-head audio workflow [#46663907704](https://github.com/Barrot-Agent/B-Agent/actions/runs/46663907704) passed. Sample-backed pipeline: **32 bars, 95 BPM, F minor, 4/4, 80.842109 sec**, 44.1 kHz / 24-bit / stereo; 5 aligned stems, 5 MIDI files, 7 sample receipts. Peak -8 dBFS, 4x linear true-peak estimate -8 dBTP, premaster peak -6 dBFS, zero clipped samples. No mastering applied. Sample rights are `UNVERIFIED_INTERNAL_EVALUATION_ONLY`; commercial use not cleared; sample-derived audio was not uploaded.
- Existing FluidR3 full-song bundle: 80 bars, 110 BPM, D minor, 175.545 sec, 9 stems, 10 sections; prior QC recorded zero clipped samples and approximately -22.46 LUFS / -6 dBTP. It is a WAV mix + aligned stems + Standard MIDI + JSON markers, **not a native DAW session**.
- No blind/level-matched human listening, vocal-space/device translation, native DAW project, professional mastering or artistic-quality acceptance has been completed. No claim of professional-quality improvement.

## 5. Nine-platform map and continuity

- Only ChatGPT-to-GitHub repository access has tested authentication and data flow. Claude, Grok, Gemini, Copilot, Codex, Hugging Face, Kaggle and Databricks remain untested.
- Pillars Consistency Check [#46652476318](https://github.com/Barrot-Agent/B-Agent/actions/runs/46652476318) failed because the Hugging Face Space reported `BUILD_ERROR`; repository source markers were present but deployed revision was not checked. GitHub App and Databricks probes were skipped by manual-opt-in gates. No Space restart or provider mutation.
- Verified continuity is local durable mission registry plus fresh-process round-robin recovery. Independent-host state transfer and network synchronization remain unverified.

## 6. Commercial / Sellbird

- Sellbird is the exact upstream AGPL-3.0 prospecting platform, not an execution/approval framework. It is not installed or authenticated.
- Scope is **Barrot technology only**. No music, vocals, TrekFlex or separate venture prospecting.
- Current verified funnel: 0 qualified prospects, 0 verified buyer contacts, 0 approved campaigns, 0 messages sent, 0 replies, 0 meetings, 0 proposals, 0 revenue.
- Candidate offer to validate before marketing: a bounded technical evaluation of Barrot's public-source ingestion/provenance and evidence-ledger workflow for research/analytics teams. This is a pricing/ICP hypothesis, not a proven product or customer result. Keep sending paused until Sellbird, mailbox, compliance, suppression, personalization and campaign approvals are verified.

## 7. Next concrete actions

1. Keep #1728 open. Confirm effective branch-protection rules and required approvals; merge only after those are independently verified and satisfied. Do not close #1727 before the verified successor merge.
2. XRP: resolve the four SBI marker failures without weakening evidence; investigate the two 403 sources only through permitted routes; expand point-in-time event/receipt linkage and multi-hour walk-forward evaluation. No forecast until eligibility and out-of-sample calibration pass.
3. Audio: obtain level-matched human listening; clear sample rights or replace samples with licensed/original assets; create a native DAW project and validate export/translation before claiming professional readiness.
4. Continuity: demonstrate recovery and conflict resolution across an independent host, not only fresh local processes.
5. Platforms: diagnose the HF Space build error without restarting it; verify authentication/data flow for other providers before claiming connectivity.
6. Commercial: validate the Barrot-only pilot scope, proof, pricing and ICP; prospect research may proceed separately, but outbound remains paused.

**Run state:** no merge, deployment, secret rotation, Space restart, Kaggle submission, outbound sending, paper trade, fund movement or real-money action was performed in this run.


## RUN 88 ADDENDUM — spot microstructure, reported institutional capital and audio-license evidence

### XRP spot / order-book snapshot
The 2026-12-01 13:19:53–13:19:57Z receipts provide a synchronized descriptive snapshot, not a forecast. Top-of-book:
- Coinbase XRP-USD: 0.95230 / 0.95240, mid 0.952350, spread 1.050 bp.
- Kraken XRP-USD: 0.952230 / 0.952370, mid 0.952300, spread 1.470 bp.
- Bitstamp XRP-USD: 0.952110 / 0.952120, mid 0.952115, spread 0.105 bp.
- OKX XRP-USDT: 0.953300 / 0.953400, mid 0.953350 USDT; contemporaneous USDT/USD mid 0.998595 implies 0.952011 USD.
- Bitbank XRP-JPY: 152.320 / 152.321 JPY, mid 152.3205 JPY; no JPY/USD conversion was applied.
The four USD-normalized mids have a 3.565 bp range and 0.9522075 median. Displayed bid/ask depth (notional in each pair's quote currency; bid/ask imbalance in parentheses):
- Coinbase: 10 bp $0.348M/$0.354M (-0.010); 50 bp $1.928M/$1.025M (+0.306); 100 bp $4.456M/$1.402M (+0.521).
- Kraken: 10 bp $0.405M/$0.451M (-0.053); 50 bp $2.460M/$2.068M (+0.087). Its 100-level book does not reach 100 bp, so the 100 bp figure is censored and equals the 50 bp figure.
- Bitstamp: 10 bp $0.462M/$0.327M (+0.171); 50 bp $0.932M/$0.727M (+0.124); 100 bp $0.936M/$0.762M (+0.103).
- OKX: 10 bp 0.286M/0.203M USDT (+0.169); 50 bp 0.965M/0.900M USDT (+0.035); 100 bp 1.080M/1.066M USDT (+0.007).
- Bitbank: 10 bp 18.597M/20.336M JPY (-0.045); 50 bp 38.159M/24.375M JPY (+0.220); 100 bp 43.931M/36.346M JPY (+0.094).
The 10 bp picture is mixed; deeper displayed books skew bid-heavy on several venues. Do not sum fragmented books, infer durable demand from one snapshot, or treat displayed depth as guaranteed executable liquidity. Pair-specific 24h base volumes in the same capture: Coinbase 70.12M XRP, Kraken 21.88M, Bitstamp 9.99M, OKX 23.12M; these are not a consolidated market total.
Deribit XRP-USDC perpetual returned last 0.95234, mark 0.95237, index 0.95238, raw open interest 7.79M contracts and funding 0.0. Contract units were not validated and bid/ask were absent, so it remains raw-only. Binance endpoints returned 451 and Bybit endpoints 403; do not bypass regional restrictions.

### ETF holdings and institutional positions — separate stocks from flows
Issuer pages directly disclosed at least **695.286M XRP** across three funds as of 2026-11-30/12-01:
- Bitwise XRP ETF: 406,753,409.8 XRP as of Nov 30; market value about $376.09M.
- Canary XRPC: 237,061,041.284 XRP as of Dec 1; market value about $219.264M.
- Grayscale GXRP: 51,471,988.7317 XRP as of Nov 30; market value about $47.65M.
Franklin XRPZ's issuer page reports 310,430,333.34 XRP and $403.94M net assets **as of Nov 4**; treat as stale, not current. 21Shares TOXR reports $99.019M AUM as of Nov 30 and lists Anchorage, BitGo and Coinbase Custody; its page does not disclose a current token quantity. REX XRPR reports $30.608M fund assets as of Nov 27, without a current XRP quantity. Do not add AUM figures as if they were token holdings.
Primary issuer pages: [Bitwise](https://bitwiseinvestments.com/crypto-funds/xrp), [Canary](https://canaryetfs.com/xrpc/), [Grayscale](https://etfs.grayscale.com/gxrp), [Franklin](https://www.franklintempleton.com/investments/options/exchange-traded-funds/products/47318/SINGLCLASS/franklin-xrp-etf/XRPZ), [21Shares](https://www.21shares.com/en-us/products-us/toxr), [REX](https://www.rexshares.com/xrpr/).
Goldman Sachs Group's SEC 13F information tables show ETF-share positions across five XRP funds: Q4 2025 **$152.168M**; Q1 2026 no XRP ETF entries; Q2 2026 **$86.506M**; Q3 2026 **$144.000M** (as of Sep 30, filed Nov 16). Q3 line values: 21Shares $10.082M, Bitwise $38.375M, Canary $33.259M, Franklin $47.783M, Grayscale $14.501M. This is actual reported manager position value, not proof of proprietary conviction, beneficial ownership, token holdings or primary-market net inflow. [Q4 2025 SEC table](https://www.sec.gov/Archives/edgar/data/886982/000088698226000093/SubmissionFile2.0.html), [Q1 2026 SEC table](https://www.sec.gov/Archives/edgar/data/886982/000088698226000286/InfoTable_20260513_FinalV.html), [Q2 2026 SEC table](https://www.sec.gov/Archives/edgar/data/886982/000088698226000488/InfoTable_2026-08-13_Final_1.html), [Q3 2026 SEC table](https://www.sec.gov/Archives/edgar/data/886982/000088698226000647/InfoTable_2026-11-13_Final.html).
A third-party Q3 13F aggregator reports 167 managers and $347.5M across five XRP ETFs; treat that total as an estimate, not a primary SEC aggregate. The April 2026 "actual capital" commentary claiming 84% retail / 15.9% institutional is stale relative to Q3 filings. The Coinbase/EY-Parthenon survey (351 institutional decision-makers) reported 18% current XRP exposure and 25% planned XRP allocation in 2026; 65% of planned increasers cited regulatory clarity as a driver, while 66% still cited regulatory uncertainty as a concern. This is self-reported intent, not deployed capital; the report itself restricts reliance and disclaims independent verification. [Survey PDF](https://www.coinbase.com/institutional/research-insights/reports/2026-institutional-investor-survey.pdf).

### SBIC / ChatGPT exact-phrase context
A primary Tokyo SBIC East course on 2025-06-12/13 explicitly taught ChatGPT use as part of a generative-AI / machine-learning course for investee companies; a separate SBIC Tokyo seminar on 2025-02-26 was titled “The present and future of generative AI (ChatGPT).” These are educational programs, not evidence of an OpenAI partnership, SBI Holdings relationship, or separate “ChatGPT SBIC” entity. [SBIC course](https://www.sbic.co.jp/training/20250612co/), [SBIC seminar PDF](https://www.sbic.co.jp/wordpress/file/20250226_%E7%94%9F%E6%88%90AI%E3%81%AE%E7%8F%BE%E5%9C%A8%E3%81%A8%E6%9C%AA%E6%9D%A5%E3%80%90%E6%8A%95%E8%B3%87%E8%82%B2%E8%AA%AC%E6%98%8E%E3%81%82%E3%82%8A%E3%80%91.pdf#page=1).

### Audio license and soundfont-routing evidence
The full-song FluidR3 bundle QC confirms MIT license notice included and the SoundFont binary not bundled. The routed comparison used two FreePats CC0-1.0 piano SoundFonts; license provenance was recorded but not independently legally audited. The keys stem changed (difference RMS 0.0398) while note events and section markers matched; level matching used linear gain only, with no EQ/compression/limiting. Listening was not performed and the native DAW project remains unavailable. This is a verified timbre-routing experiment, **not** verified artistic improvement. The sample-backed full-song pipeline remains internal-only because its seven sample rights receipts are unresolved.

### CI correction and lesson
The first run after adding the canonical handoff failed the documentation-index test because the new file was not listed in `docs/INDEX.md`. The index was updated. On exact head `42298ef6b4bd7dfb12df39c9a3c9978085336126`, the full suite passed **4,875 passed, 4 skipped, 11 warnings, 21 subtests; 74.86% coverage**, and Money audit, dependency audit, merge-tree, PR-event readiness and audio integration passed. The separate push-event readiness check failed closed because a push has no PR context; the PR-event check passed. This new handoff-only commit must receive its own exact-head checks.
