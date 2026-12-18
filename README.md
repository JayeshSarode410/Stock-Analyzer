# Stock Analyzer

**A self-hosted research terminal that analyses any NSE or US-listed company through four investing philosophies, values it, and checks what management promised against what it delivered.**

| Status | Version | Runs on | Tests |
|---|---|---|---|
| In development | 1.0.0 | Windows, Node.js 20.19+, Python 3.11+ | 54 passing |

> Personal research software. Its outputs are model estimates, not investment advice or recommendations.

![Company overview](docs/screenshots/overview.png)

## Contents

1. [Overview](#overview)
2. [Problem statement](#problem-statement)
3. [Objectives](#objectives)
4. [Key features](#key-features)
5. [System architecture](#system-architecture)
6. [Technology stack](#technology-stack)
7. [How an analysis works](#how-an-analysis-works)
8. [Project structure](#project-structure)
9. [Installation and setup](#installation-and-setup)
10. [Configuration](#configuration)
11. [Usage guide](#usage-guide)
12. [Screenshots](#screenshots)
13. [Results and performance](#results-and-performance)
14. [Security considerations](#security-considerations)
15. [Testing](#testing)
16. [Limitations](#limitations)
17. [Roadmap](#roadmap)
18. [Challenges and technical decisions](#challenges-and-technical-decisions)
19. [Contributing](#contributing)
20. [License](#license)
21. [Acknowledgements and references](#acknowledgements-and-references)

## Overview

Stock Analyzer is a web app you run on your own computer. Type a company name and it gathers public data, then builds a full research report in under a minute: scores, five-year forecasts, a valuation, a risk register, peer comparison, news, deals and an analysis of recent earnings calls.

**Who it is for:** individual investors and students of investing who want to do their own research on Indian and US stocks.

**What makes it different**

- It scores every company through four named frameworks (Peter Lynch, Basant Maheshwari, Aswath Damodaran and Philip Fisher) and shows where they disagree.
- It reads the last six earnings-call transcripts and checks past guidance against the results that followed.
- Every number is computed by ordinary code. The AI only explains those numbers, and it can run locally and free through Ollama.
- It reads only public pages whose robots.txt allows it, and records the source of each response.

## Problem statement

Researching one company properly means reading financial statements, filings, call transcripts, news and peer data on many different sites, then building a valuation by hand. This takes hours per company, and it is hard to apply the same standard to every company on a list.

Common alternatives each leave a gap:

- **Screeners** filter on ratios, but rarely explain a result or value the business.
- **General AI chatbots** write fluent answers, but can state wrong numbers with no source.
- **Professional terminals** are thorough, but cost more than most individuals can justify.

Few tools make it easy to ask whether management did what it said it would do.

## Objectives

- Apply one transparent, repeatable method to any listed NSE or US company.
- Show the source or calculation behind each figure.
- Hold management accountable by matching past guidance to later results.
- Shortlist a handful of stocks from lists of up to 1,000.
- Keep private notes, files and assumptions separate from verified data, on the user's own computer.

## Key features

**Company analysis**

- Four philosophy lenses, eight factor scores and an overall research priority
- Five-year bear, base and bull forecasts with an 80% range
- Valuation by discounted cash flow (residual income for banks), reverse DCF, sensitivity tables and a 4,000-run simulation
- Risk and opportunity register, with hard warnings that exclude a stock rather than lower its score
- Live price and an interactive price chart with 1, 3 and 5-year views and full screen

**Management accountability (Indian companies)**

- **Management Commentary:** tone, topics, concerns and guidance across the last six earnings calls
- **Promises vs Results:** each checkable promise marked delivered, partly delivered, missed, delayed or too early to judge

**Market context (Indian companies)**

- **Peers & Policy:** the closest listed peers by size, plus government tailwinds and headwinds with sources
- **News & Trading:** news next to the share's move, bulk and block deals, insider trades and delivery volumes

**Research tools**

- **Top 5 Picker:** ranks up to 1,000 stocks and limits overlap between sectors and correlated shares
- **Ask AI:** a chat assistant that answers from the app's own data and lists its sources
- **Your Research:** notes, uploaded files and your own valuation assumptions
- **Slide decks:** download a PowerPoint deck for one company or a whole shortlist

**Accounts and access**

- Password reset by email, or with a link created by an administrator
- Sign-up open to anyone, to invited people only, or to nobody
- **People and access** page for administrators

## System architecture

```mermaid
flowchart TB
    U["Browser<br/>HTML, CSS, JavaScript"]
    G["Gateway · Node.js + Express · port 3000<br/>sign-in, validation, rate limits, audit log"]
    E["Analysis engine · Python + FastAPI · port 8010<br/>data, forecasts, valuation, scoring"]
    DB[("MongoDB<br/>or local JSON files")]
    J["Background jobs<br/>built in, or Celery + Redis"]
    AI["AI model, optional<br/>Ollama on this computer, or Claude API"]
    S["Public sources<br/>NSE, SEC EDGAR, Screener, Tijori,<br/>StockAnalysis, ValuePickr, news feeds"]

    U -- "JSON API with access token" --> G
    G -- "internal key + user id" --> E
    G --> DB
    E --> DB
    E --> J
    E -- "computed results only" --> AI
    E -- "robots.txt checked, rate limited" --> S
```

- **The browser** only ever talks to the gateway.
- **The gateway** signs users in, checks every request and passes it to the engine with a shared internal key and the user's id.
- **The engine** collects data, runs the models and stores results. Long work runs as background jobs, and the browser follows their progress.
- **MongoDB, Redis and the AI model are all optional.** Without them the app uses JSON files, an in-process job pool and rule-based text.

## Technology stack

| Category | Technologies |
|---|---|
| Frontend | HTML, CSS and JavaScript (no framework), Chart.js, TradingView Lightweight Charts, PptxGenJS |
| Gateway | Node.js, Express, Helmet, express-rate-limit, JSON Web Tokens, bcrypt, Nodemailer, Multer |
| Analysis engine | Python, FastAPI, Pydantic, HTTPX |
| Modelling | NumPy, SciPy, LightGBM, CVXPY, LangGraph |
| Data extraction | Beautiful Soup, PyMuPDF, python-docx, openpyxl |
| AI | Ollama (tested with `qwen3:8b`) or the Claude API |
| Storage | MongoDB, or JSON files when MongoDB is not running |
| Background jobs | In-process pool, or Celery with Redis |
| Testing | pytest, Node.js test runner |
| Deployment | Docker Compose, Caddy |

## How an analysis works

1. **Identify** the company from a name, ticker or ISIN.
2. **Collect** statements, filings, call transcripts, discussions, news and prices from permitted sources. Data is reused for 12 hours, but the price is always updated.
3. **Normalise and check** the statements, and flag gaps or inconsistencies.
4. **Read the earnings calls** and match earlier guidance to later results.
5. **Diagnose** growth, margins, returns, cash flow and debt.
6. **Forecast** sales by blending several methods, weighted by how well each predicted this company's past.
7. **Value** the business and run 4,000 simulations around the base case.
8. **Score** sentiment, business quality, management quality and risks.
9. **Apply the four lenses**, combine the factor scores and list the disagreements.
10. **Write the bull and bear case** with the AI model, using only the figures computed above.

The Top 5 Picker runs this in two stages for long lists: every company is screened on its financial statements, then the best candidates get the full analysis. See the [detailed guide](docs/guide.md#top-5-picker-at-scale-up-to-1000-stocks).

## Project structure

```
stock-analyzer/
├── frontend/                 website served by the gateway
│   ├── index.html
│   ├── pages/                company, rankings, research, methodology, login, access
│   ├── components/           shared header and footer
│   └── assets/               css, js, images
├── backend-node/             gateway
│   ├── src/
│   │   ├── routes/           API routes and validation rules
│   │   ├── controllers/      request handlers
│   │   ├── middleware/       sign-in check, rate limits, audit, errors
│   │   ├── services/         tokens, engine client
│   │   └── config/           environment, database
│   ├── scripts/              create secret keys, create a user
│   ├── tests/                accounts and security tests
│   └── .env.example
├── ai-engine/                analysis engine
│   ├── main.py
│   ├── app/
│   │   ├── data_sources/     polite HTTP client and one module per source
│   │   ├── normalization/    one common shape for Indian and US statements
│   │   ├── analysis/         financials, quality, calls, peers, policy, deals
│   │   ├── forecasting/      sales forecasts and scenarios
│   │   ├── valuation/        DCF, residual income, simulation, multiples
│   │   ├── sentiment/  risk/  ranking/
│   │   ├── agents/           lenses, committee, AI clients
│   │   ├── rag/              document parsing and search
│   │   ├── api/              HTTP endpoints
│   │   ├── pipeline.py       runs one analysis from start to finish
│   │   └── assistant.py      Ask AI
│   ├── requirements.txt
│   └── .env.example
├── workers/                  optional Celery tasks
├── shared/schemas/           JSON schema for analysis output
├── tests/                    pytest suite
├── docs/                     detailed guide and screenshots
├── deploy/                   HTTPS settings for a public site
├── scripts/                  helper to store a Claude API key safely
└── docker-compose.yml
```

## Installation and setup

**You need**

- [Node.js](https://nodejs.org) 20.19 or newer
- [Python](https://www.python.org/downloads/) 3.11 or newer
- Optional: [Ollama](https://ollama.com) for free local AI, MongoDB, Docker

The commands below are for Windows PowerShell. Run them from the project folder.

**1. Install the engine**

```powershell
cd ai-engine; python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt; cd ..
```

**2. Install the gateway**

```powershell
cd backend-node; npm install; cd ..
```

**3. Create the settings files with strong keys**

```powershell
cd backend-node; npm run secrets -- --admin you@example.com; cd ..
```

Use the email you will sign up with. This creates both `.env` files, fills in random secret keys without showing them, and makes your account the administrator.

**4. Optional: add local AI**

```powershell
ollama pull qwen3:8b
```

Keep `AI_PROVIDER=ollama` in `ai-engine\.env`. Without an AI model, everything still works except the written narrative and free-form chat.

### Put it online with Docker

Docker Compose defines the whole site: Caddy for HTTPS, the gateway, the engine, a worker, MongoDB and Redis. Only Caddy is reachable from outside.

1. Point your domain at the server and open ports 80 and 443.
2. Run `npm run secrets -- --url https://your-domain` in `backend-node`.
3. Start it:

   ```powershell
   $env:DOMAIN = "your-domain"; docker compose up --build -d
   ```

4. Run `docker compose logs gateway` and open the one-time link to create the administrator account.

Caddy gets and renews the HTTPS certificate by itself. **This Docker setup has not been tested yet.** Read [Security considerations](#security-considerations) and the note on terms of use under [Limitations](#limitations) before opening the site to others.

## Configuration

Settings live in two files that Git ignores. **Never commit a real `.env` file.**

**`backend-node/.env`**

| Variable | Purpose | Default |
|---|---|---|
| `PORT` | Website and API port | `3000` |
| `AI_ENGINE_URL` | Address of the engine | `http://127.0.0.1:8010` |
| `INTERNAL_API_KEY`, `JWT_SECRET` | Secret keys, created by `npm run secrets` | none |
| `NODE_ENV` | `production` on a public site; refuses weak keys and plain HTTP | `development` |
| `PUBLIC_URL` | Address people open; used in emailed links | `http://localhost:3000` |
| `REGISTRATION` | Who can sign up: `open`, `invite` or `closed` | `open` locally, `invite` in production |
| `ADMIN_EMAILS` | Accounts that can manage people and access | empty |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `MAIL_FROM` | Mail server for reset links and invitations | empty |
| `TRUST_PROXY` | Proxy in front of the gateway | `loopback` |
| `TLS_CERT_FILE`, `TLS_KEY_FILE` | Serve HTTPS without a proxy | empty |
| `MONGODB_URI` | Database address; JSON files are used if it is unreachable | `mongodb://127.0.0.1:27017` |
| `MAX_UPLOAD_MB` | Largest upload | `25` |

**`ai-engine/.env`**

| Variable | Purpose | Default |
|---|---|---|
| `INTERNAL_API_KEY` | Same value as above | none |
| `APP_ENV` | `production` on a public site | `development` |
| `AI_PROVIDER` | `ollama`, `anthropic` or `auto` | `ollama` |
| `OLLAMA_MODEL` | Local model; empty uses the best one installed | empty |
| `OLLAMA_API_KEY` | Optional; lets Ask AI search the web through ollama.com | empty |
| `ANTHROPIC_API_KEY` | Only for the Claude API, which is billed per use | empty |
| `SEC_USER_AGENT` | Your app name and contact, as the SEC asks of automated clients | app name only |
| `MONGODB_URI`, `REDIS_URL` | Optional database and job queue | JSON files, built-in jobs |

Valuation defaults, cache times and picker limits can be changed too. The [detailed guide](docs/guide.md#optional-configuration-ai-engineenv) lists every setting.

## Usage guide

**Start the app** in two terminals.

```powershell
.\ai-engine\.venv\Scripts\python.exe -m uvicorn main:app --app-dir ai-engine --port 8010
```

```powershell
node backend-node\src\server.js
```

In VS Code, the **Start app** task (Ctrl+Shift+B) starts both.

Open <http://localhost:3000> and create an account. The header shows the engine as **online** once both parts are running.

| To do this | Go to |
|---|---|
| Analyse a company | **Analyse**, then type a name or ticker such as `Polycab`, `NSE:TCS` or `US:AAPL` |
| Check management's record | The **Management Commentary** and **Promises vs Results** tabs |
| Compare peers, policy, news and deals | The **Peers & Policy** and **News & Trading** tabs |
| Shortlist stocks from a list | **Top 5 Picker**; paste names or upload a CSV |
| Test your own assumptions | The **Your Research** tab on a company page |
| Ask a question | The **Ask AI** button, bottom right |
| Export a report | **Download slide deck** on a company page or ranking |
| Invite people or help with a lost password | Your name, top right, then **People and access** (administrators) |

**Forgot your password?** Use the link on the sign-in page. If no mail server is set up, an administrator can create a reset link. On your own computer, the link also appears in the window where the gateway runs.

## Screenshots

All screenshots show real data from 18 December 2026, except the picker run from 15 December 2026. They illustrate the app and are not recommendations.

**Management Commentary**

![Management Commentary](docs/screenshots/commentary.png)

**Promises vs Results**

![Promises vs Results](docs/screenshots/promises.png)

**Peers & Policy**

![Peers and Policy](docs/screenshots/peers-policy.png)

**News & Trading**

![News and Trading](docs/screenshots/news-trading.png)

**Valuation**

![Valuation](docs/screenshots/valuation.png)

**Top 5 Picker**

![Top 5 Picker](docs/screenshots/picker.png)

**Home page**

![Home page](docs/screenshots/home.png)

## Results and performance

### Forecast accuracy

Each method predicted sales growth one year ahead using only earlier years. The test covers 383 predictions for 72 companies.

| Method | Median error (percentage points) | Mean error (percentage points) | Within 10 points |
|---|---|---|---|
| **Reversion to a long-run average** | **9.3** | **17.4** | **53%** |
| Equal blend of the three methods | 9.8 | 18.1 | 51% |
| Damped trend | 10.1 | 18.6 | 49% |
| Historical growth rate | 11.0 | 19.7 | 47% |
| *Baseline: repeat last year's growth* | *11.3* | *22.1* | *45%* |

The methods beat the simple baseline, but only modestly: about half of the predictions miss by 10 points or more. The app weights each method by its record on the company in question and also uses recent quarters, which this test does not cover. The companies were ones already analysed in the app, not a random sample.

**The overall scores and shortlists have not been tested against later share-price returns.**

### Data accuracy

P/E ratios for nine large US companies were compared with StockAnalysis on 18 December 2026. All nine were within about 2%.

| Company | Stock Analyzer | StockAnalysis |
|---|---|---|
| NVIDIA | 14.6 | 14.5 |
| Apple | 36.9 | 37.0 |
| Microsoft | 23.2 | 23.2 |
| Alphabet | 14.5 | 14.5 |
| Amazon | 21.2 | 21.2 |
| Berkshire Hathaway B | 15.8 | 16.0 |
| JPMorgan Chase | 12.7 | 12.7 |
| Visa | 34.4 | 35.1 |
| Walmart | 46.5 | 46.3 |

### Speed

Measured on the development PC. The deliberate 1.5-second pause between requests to the same site accounts for much of the time.

| Task | Time |
|---|---|
| Analysis without AI text | 17 s (median of 40 runs) |
| Analysis with six earnings calls and AI text | 44 s (one run) |
| Peers & Policy, first load | 6 s |
| News & Trading, first load | 12 to 20 s |
| Ranking 130 companies, 15 of them in full | about 5 min |

## Security considerations

**In place**

- **HTTPS:** a public site redirects every page to HTTPS, refuses API calls without it, marks cookies as secure and tells browsers to remember it.
- **Secret keys** are generated, never printed, and must be strong. A public site will not start with weak or default keys.
- **Sign-up** can be open, by invitation or closed. Invitations work once and expire after 7 days.
- **Password reset** links work once and expire after 30 minutes. Using one signs the account out on every device. The form gives the same answer whether or not an account exists.
- **Only hashes** of passwords, sessions, invitations and reset codes are stored.
- **Sessions** use 15-minute access tokens and a refresh token in an HTTP-only, same-site cookie that changes on every use.
- **Private data** such as notes, uploads, rankings and chats is tied to the signed-in user.
- **Requests** are validated and rate limited, with stricter limits on sign-in and reset. Important actions go to an audit log without their contents.
- **Browser protection:** a strict content security policy allows scripts only from the app itself, and scraped text is escaped before it is shown.
- **Uploads** are limited by size and type.
- **Outgoing requests** to data sources carry no cookies or logins and never work around a site that refuses access.

**Still to consider before going public**

- Keep the engine's port private. It trusts anyone who has the internal key.
- Email addresses are not verified, so keep sign-up on invitation unless you add that.
- There is no two-factor sign-in, and no way yet to disable an account from the app.
- Data is not encrypted on disk. Back it up and protect the server.
- With the Claude API or Ollama web search turned on, questions and related data leave the server.
- Nobody outside the project has reviewed its security.

## Testing

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"; .\ai-engine\.venv\Scripts\python.exe -m pytest tests -q
```

```powershell
cd backend-node; npm test; cd ..
```

There are 47 engine tests and 7 gateway tests. Each suite takes about 10 seconds.

| Area | What is tested |
|---|---|
| Calculations | DCF against a hand-worked answer, reverse DCF, simulation range, forecast identities |
| Earnings calls | Guidance extraction, promise checking, comparison with later quarters |
| Prices and US data | Live quotes, derived fourth quarter, share-class adjustment |
| Market data | Deals, insider filings, delivery signals, peers, policy matching, headline labels |
| Scale and assistant | Large rankings, name matching, Ask AI behaviour |
| Crawling rules | robots.txt wildcards |
| Accounts | Password reset, invitations, administrator rights, HTTPS rules, key strength |

Not covered by automated tests: the browser interface (checked by hand), the rest of the gateway, a real MongoDB server, the Docker setup, and formal security testing.

## Limitations

- **Coverage:** NSE and US listings only. Earnings calls, peers, policy, deals, insider trades and delivery data are for Indian companies only. Deals made only on BSE are missing.
- **Valuation:** the DCF uses cautious Indian discount rates of roughly 12 to 13%, so high-quality, highly priced stocks often look expensive. Treat the result as what the price requires.
- **Sources can change:** if a site changes its pages, that part of the report goes missing until its connector is updated. Failed sources are reported.
- **Policy list:** kept by hand and dated in the app. It needs a review every few months.
- **AI text:** small local models can still word things badly. Trust the tables over the text.
- **Text analysis:** call tone and headline labels are rule-based and can misread nuance.
- **Scanned PDFs** are flagged but not read.
- **Windows Smart App Control** blocks some native libraries. The app detects this and uses equivalent fallbacks.
- **Terms of use:** robots.txt permission is not a licence to republish. Check each site's terms before hosting the app publicly or using it commercially.

## Roadmap

- [ ] Test scores and shortlists against later share-price returns
- [ ] Extend automated tests to the whole gateway and the browser interface
- [ ] Verify the Docker setup
- [ ] Bring back a list of past analyses on the company page
- [ ] Extend earnings-call analysis and peer comparison to US companies
- [ ] Read scanned PDFs with OCR
- [ ] Add email verification, two-factor sign-in and a way to disable accounts
- [ ] Remove unused dependencies

## Challenges and technical decisions

**Two services instead of one.** Python has the stronger numerical libraries, while Node.js suits sign-in and serving the site. Splitting them keeps the engine private and lets either side change on its own.

**Code computes, AI explains.** Early AI summaries quoted the base-case growth rate as the bear case and misread a margin of safety. The model now receives each scenario in plain words, and the app removes sentences that attach one scenario's growth rate to another.

**A simulation that ran wild.** The first version repeated one random growth surprise every year for ten years, which put NVIDIA's top 10% of outcomes above $2,600 a share. Each of the five forecast years now gets its own surprise, matching the forecast chart, and the middle of the range stays on the base case.

**The missing US fourth quarter.** US companies file three quarterly reports and one annual report, so adding up the "last four quarters" silently used a year-old quarter. The fourth quarter is now the annual figure minus the other three.

**Share classes.** SEC filings count Berkshire Hathaway in Class A shares, which made a Class B share look worth over $1 million. Per-share figures are now restated to the class being analysed.

**A data feed that went quiet.** NSE stopped filling its old insider-trading table around April 2026. Reading only that table would have suggested insiders had stopped trading, so the app also reads the newer filings.

**Scraping with restraint.** Python's built-in robots.txt parser ignores wildcard rules, so the project has its own. This rules out some convenient sources, including Yahoo Finance and BSE's API.

**Optional infrastructure.** MongoDB, Redis and the AI model each have a fallback, so the app runs on an ordinary PC with only Python and Node.js installed.

## Contributing

Bug reports and suggestions are welcome as GitHub issues. Because all rights are reserved, please open an issue and get the author's agreement before working on code. Then:

1. Create a branch in your fork, used only to prepare the agreed change.
2. Keep calculations in Python code, never in an AI prompt.
3. For a new data source, use the shared HTTP client in `ai-engine/app/data_sources/fetcher.py` so that robots.txt and rate limits apply.
4. Add a test that needs no internet access, and run the full suite.
5. Open a pull request that explains what changed and why.

Never include `.env` files, saved data or personal information.

## License

All rights reserved. You may read this code, but you may not copy, modify, distribute or use it without the author's written permission.

Third-party libraries and data remain under their own licenses and terms.

## Acknowledgements and references

**Investment ideas.** The lenses are this project's own reading of approaches made popular by Peter Lynch, Basant Maheshwari, Aswath Damodaran and Philip Fisher. None of them endorses this project or is connected with it. Damodaran publishes valuation data and teaching material on [his website](https://pages.stern.nyu.edu/~adamodar/).

**Data sources**

- [NSE India](https://www.nseindia.com) and [SEC EDGAR](https://www.sec.gov/edgar)
- [Screener.in](https://www.screener.in), [Tijori Finance](https://www.tijorifinance.com) and [StockAnalysis](https://stockanalysis.com)
- [ValuePickr](https://forum.valuepickr.com)
- News feeds from The Economic Times, Mint, Business Standard and Moneycontrol
- Policy references are linked next to each item in the app

**Open-source software.** [FastAPI](https://fastapi.tiangolo.com), [Express](https://expressjs.com), [Chart.js](https://www.chartjs.org), [Lightweight Charts](https://github.com/tradingview/lightweight-charts) by TradingView, [PptxGenJS](https://gitbrent.github.io/PptxGenJS/), [LightGBM](https://lightgbm.readthedocs.io), [CVXPY](https://www.cvxpy.org), [LangGraph](https://github.com/langchain-ai/langgraph), [PyMuPDF](https://pymupdf.readthedocs.io) and [Ollama](https://ollama.com).



