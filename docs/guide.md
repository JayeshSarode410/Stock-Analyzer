# Detailed guide

How the larger features work, every setting, and where the data comes from. Start with the [README](../README.md).

- [Top-5 picker at scale](#top-5-picker-at-scale-up-to-1000-stocks)
- [Management Commentary and Promises vs Results](#management-commentary-and-promises-vs-results)
- [Peers, policy, news and trading activity](#peers-policy-news-and-trading-activity)
- [Ask AI](#ask-ai-site-wide-chat-assistant)
- [All settings](#optional-configuration-ai-engineenv)
- [Data sources and policy](#data-sources-and-policy)
- [Methodology summary](#methodology-summary)

## Top-5 picker at scale (up to 1,000 stocks)

Paste up to 1,000 NSE symbols, BSE codes, ISINs or company names (e.g. "Dr. Reddy's Laboratories Ltd.",
"Dixon Technologies (India) Ltd."), one per line, or load a CSV (an index-constituent CSV from NSE works:
the Symbol column is used, then ISIN, then Company Name). Names are matched to listed companies (Indian listing
first; US only for names without an Indian suffix), duplicates are merged, and anything not recognised (REITs,
InvITs, header rows) is listed under "Excluded" instead of silently dropped. The box shows the match count
before you run. Choose how many to pick (1-50). Lists longer than about 15 stocks run in two stages:

1. **Screen** - every company is analysed on its financial statements only (one polite Screener request each,
   several companies in parallel, cached for `SCREEN_CACHE_HOURS`). Hard-warning gates apply here.
2. **Full analysis** - the best survivors (`DEEP_MULTIPLIER` x shortlist size, and at least `DEEP_FRACTION` of the
   list, capped at `DEEP_MAX`) also get Tijori, ValuePickr, news, price history and the last `COMMENTARY_QUARTERS`
   earnings-call transcripts, and the shortlist (gates, sector/correlation limits, weights) is chosen from them.
   Banks, NBFCs, insurers, AMCs and brokers count as one "Financials" group for the sector cap.

Every site is still limited to one request per `SCRAPE_MIN_INTERVAL_SEC` (1.5 s), and the app slows down further if
a site answers "too many requests". So 1,000 Indian stocks take roughly 30-40 minutes the first time; re-runs
within a day are much faster. **Stop early** finishes with the companies done so far. The results include the
full screening table with a CSV download. The sector cap and weight limits scale with the shortlist size.

## Management Commentary and Promises vs Results

The **Management Commentary** and **Promises vs Results** tabs on the company (Analyse) page are the main place to see this. A saved
analysis that has no call section yet, or one from an older version of the reader, gets it filled in automatically
when the page opens (`POST /api/v1/stocks/:id/commentary`, which re-reads only the calls and updates the saved
analysis) - no Refresh needed. Cached transcripts make this instant after the first time.

Two multi-stock pages (not in the header; open `/pages/earnings-calls.html` or `/pages/said-vs-did.html`) take a list of stocks (NSE symbols, names, ISINs, a
watchlist or a CSV; up to 1,000) and build one report for all of them: a comparison table (tone, trend, topics,
guidance count / execution score, delivered vs missed) plus each company's full call-by-call or promises-vs-results record.
The same report can be viewed on either page and downloaded as CSV. Ticking "AI summary" adds a local-model summary
of each latest call and AI-checked verdicts (about 25 s per company, one at a time). The company page also has the
two tabs described below.

For Indian companies the engine reads the last `COMMENTARY_QUARTERS` (6) concall transcripts that Screener links
to (BSE PDFs, cached after the first read) and shows two tabs on the company page, sections in the dossier and a
deck slide:

* **Management Commentary** - management tone per quarter and its trend, the topics that got more or less airtime,
  what analysts pressed on, highlights, concerns, guidance quotes and dated commitments. With the AI model on,
  a short summary of the latest call is added (labelled as AI; the quotes are the evidence).
* **Promises vs Results** - each numeric guidance (revenue / profit growth, EBITDA margin, working-capital days,
  debt-free) is checked against the reported results for the target year: delivered, partly, missed, on track,
  behind or too early. Segment-level targets are listed but not scored. Dated commitments (plants, launches,
  JVs, approvals) are matched with what management said on later calls; a plan that is restated with a later
  date counts as delayed. Guidance raised or cut for the same year is shown as a revision.
  The result is an execution score that is 20% of the management-quality score.
* **Outlook vs later quarterly results** (on Promises vs Results, and in the company page's Promises vs Results tab) - every
  company-wide guidance figure and every forward statement with a direction ("EBITDA margins should improve
  from next quarter", "demand to recover in H2", "growth to moderate in coming quarters", "margins in '26-'27")
  is lined up against each quarter reported after the call: revenue and profit as YoY growth, EBITDA margin as
  reported, compared with the quarter the statement was made in. Each cell is in line / better than said /
  close / fell short, each statement borne out / mixed / not borne out / awaiting, and the company gets a
  credibility score plus a bias (over-promises, conservative, balanced). Segment-level, conditional
  ("once the plant is running…"), negated, past-tense and analysts' own statements are left out. The score is
  10% of the management-quality score. `app/analysis/outlook.py`; tests in `tests/test_outlook.py`.
  The extraction version is `c9`, so cached transcripts are read again once (about 1.5 s per call).

Rankings use the rule-based reading only (no AI call per company). Set `COMMENTARY_IN_RANKING=0` to skip
transcripts in rankings; old analyses get the sections after **Refresh**.

## Peers, policy, news and trading activity

Two company-page tabs load live data when opened (Indian stocks only). Nothing in them feeds into scores or rankings.

* **Peers & Policy** (`GET /api/v1/stocks/:id/peers`, cached 12 h) - the closest listed peers by size from Screener's
  industry page against their median; government tailwinds and headwinds; recent policy headlines; policy remarks from
  the earnings calls. The policy list is hand-checked in `ai-engine/app/analysis/policy.py`: review it each quarter and
  update `CHECKED`. The page warns when the list is over 90 days old.
* **News & Trading** (`GET /api/v1/stocks/:id/activity`, cached 2 h) - NSE filings and headlines next to the share's move
  against the Nifty 500, bulk and block deals, insider trades, large-holder changes and delivery volumes. NSE stopped
  filling its old insider table around April 2026, so newer filings are read from its XBRL feed.

Add `?refresh=true` (the "Update now" button) to skip the cache. BSE-only deals are not covered.

## Ask AI (site-wide chat assistant)

Every signed-in page has an **Ask AI** button (bottom right). It streams answers, knows which company or ranking you
are viewing, and saves conversations (History button). The same AI also writes the committee narrative on company
pages and answers the research chat. Choose the backend with `AI_PROVIDER` in `ai-engine/.env`:

**`AI_PROVIDER=ollama` (current default) - local, free, private.** Uses the Ollama app on this computer
(`http://127.0.0.1:11434`) and the best installed model, or `OLLAMA_MODEL` if set.
- Models that support tool calling (e.g. `qwen3:8b`, `llama3.1:8b`) look things up themselves: saved analyses,
  rankings, filings/transcripts/notes, ticker search, and running a fresh analysis.
- Models without tool calling (e.g. `gemma3:4b`) get the relevant app data put into the prompt: the company you are
  viewing or name, your latest ranking, and matching document excerpts.
- Latest news, no key needed: a company's BSE filings (via Screener) and headlines from the Economic Times, Mint,
  Business Standard and Moneycontrol feeds (US: SEC filings from the saved analysis). Ask "any recent news on Polycab?".
- Web search (optional): create a free key at ollama.com/settings/keys and add `OLLAMA_API_KEY=<key>` to
  `ai-engine/.env`, then restart the engine. Ask AI can then search the web and read pages through Ollama's hosted web
  search; links appear under each answer and the panel header shows "web search". Your search queries and the pages
  read go through ollama.com; the answer is still written on your computer. Without the key (or with
  `CHAT_WEB_SEARCH=off`) it uses only the app's data and the news feeds. Web results are long, so
  `OLLAMA_NUM_CTX=16384` helps if your computer has the memory.
- Ollama must be running; the first answer after a while is slower while the model loads.

**`AI_PROVIDER=anthropic` - Claude API.** Adds web search and stronger reasoning, but needs an API key with credit
(billed by Anthropic, separately from any claude.ai plan). Set the key with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\set-claude-key.ps1
```

Usage is billed to your Anthropic account; each answer shows its token use. Web search must be enabled for your
Anthropic organisation - if it is not, the assistant answers without it.

## Optional configuration (`ai-engine/.env`)

| Variable | Effect |
|---|---|
| `ANTHROPIC_API_KEY` | Enables the Ask Claude assistant, the AI committee narrative (bull/bear thesis, disagreements) and synthesised, cited research-chat answers using `claude-opus-5-5`. Without it everything still runs deterministically and chat is extractive. |
| `AI_PROVIDER`, `OLLAMA_MODEL`, `OLLAMA_URL`, `OLLAMA_NUM_CTX` | AI backend (`ollama`, `anthropic` or `auto`), the local model to use (currently `qwen3:8b`; empty = best installed), Ollama address and context window (8192 keeps an 8B model fully on an 8 GB GPU - larger spills to CPU and is ~10x slower). |
| `OLLAMA_THINK_ON_ANSWER`, `OLLAMA_THINK` | qwen3 reasoning: `OLLAMA_THINK_ON_ANSWER=on` (default) reasons only when writing the answer from looked-up data (better comparisons, ~25 s answers); `off` is faster (~10 s) but makes more reasoning slips. `OLLAMA_THINK=on` reasons on every step (slowest). |
| `CHAT_MODEL`, `CHAT_EFFORT`, `CHAT_WEB_SEARCH` | Claude-backend chat model (default `claude-opus-5-5`; `claude-sonnet-5-5` is cheaper), effort (`low`/`medium`/`high`) and web search on/off. |
| `RANK_MAX_TICKERS`, `RANK_WORKERS`, `DEEP_MULTIPLIER`, `SCREEN_CACHE_HOURS` | Picker scale: max tickers per run (1000), parallel workers (6), how many survivors per pick get the full analysis (3), how long screening data is reused (24 h). |
| `DEEP_FRACTION`, `DEEP_MAX` | Full-analysis pool for big lists: at least this share of the list (0.08), at most this many companies (60). |
| `COMMENTARY_QUARTERS`, `COMMENTARY_IN_RANKING` | Earnings-call transcripts read per company (6); read them during rankings too (1 = yes). |
| `FILE_STORE_FLUSH_SEC` | File store writes changes in the background at most this often (2 s; large files less often). |
| `ALPHAVANTAGE_API_KEY` | Optional backup for price history. Prices need no key: US ones come from StockAnalysis' public API, Indian history from Tijori and the latest Indian price from NSE. |
| `SEC_USER_AGENT` | Identify yourself to SEC EDGAR as its fair-access policy requests, e.g. `MyResearchApp you@example.com`. |
| `MONGODB_URI`, `ATLAS_VECTOR_INDEX` | Use MongoDB / Atlas Vector Search instead of the file store. |
| `REDIS_URL` | Run jobs on Celery workers (requires MongoDB). |
| `EMBEDDING_MODEL` | `hashing` (offline default) or a sentence-transformers id such as `BAAI/bge-m3`. |
| `RISK_FREE_*`, `ERP_MATURE`, `CRP_INDIA`, `TERMINAL_GROWTH_*` | Valuation defaults; can also be overridden per company via assumption sets. |

## Data sources and policy

| Class | Source | Used for |
|---|---|---|
| 1 official | NSE (equity list, latest prices, filings, deals, insider trades, delivery), SEC EDGAR XBRL + filings, BSE announcements (as listed on Screener), earnings-call transcripts | identity, US statements, disclosures, management commentary |
| 2 research platforms | Screener.in company pages, Tijori Finance (overview, forensics, price chart), StockAnalysis (US prices), Alpha Vantage (optional backup) | India statements & ratios, shareholding, catalysts, forensic checks, prices |
| 3 news / community | ET, Mint, Business Standard, Moneycontrol RSS feeds; ValuePickr threads | sentiment and leads |
| 4 you | notes, uploads, assumption sets | labelled hypotheses, revised scenarios |

The fetcher honours robots.txt **including wildcard rules** (Python's built-in parser ignores
them), rate-limits per host, never sends credentials, and does not retry around 401/403. Because of
this, Google News search, Yahoo Finance, Screener's search API, ValuePickr search and BSE's API are
**not** used. Each response is recorded with URL, retrieval time and SHA-256 hash.

## Methodology summary

* **Forecast:** growth ensemble (historical CAGR, mean reversion, Holt damped trend, recent momentum;
  pooled LightGBM panel once ≥120 company-years are stored) weighted by walk-forward backtest error →
  deterministic driver model for revenue, EBITDA margin, EBIT, PAT, EPS, cash flow, ROCE/ROE in three
  scenarios with an 80% interval.
* **Valuation:** FCFF DCF (10 years, terminal growth ≤ risk-free), residual income for banks, reverse
  DCF, WACC × growth and growth × margin sensitivity grids, 4,000-run Monte Carlo (independent yearly sales errors, as in the forecast band), PEG/EV-EBITDA etc.
* **Ranking:** business quality 18 / management 14 (incl. delivery on past guidance) / growth 17 /
  financial strength 13 / valuation 13 / investor lenses 15 (average of the Lynch, Maheshwari, Damodaran and
  Fisher scores) / sentiment 6 / risk 4 (adjustable); hard warnings exclude rather than average; ≤2 picks per sector,
  pairwise correlation ≤0.8; capped mean-variance weights (CVXPY or SciPy).
