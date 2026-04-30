# Equity Analysis MVP Project Documentation

## 1. Project Overview

This project is a lean Python-based equity research pipeline that automates a basic quarterly company analysis workflow.

The script does four main things:

1. Finds the latest SEC 10-Q filing for a public company ticker.
2. Downloads and cleans the filing text.
3. Uses OpenAI to extract quarterly KPIs from the filing.
4. Optionally scrapes a public earnings call transcript and scores management sentiment.

It then validates selected KPIs against SEC XBRL company facts and writes the final results into a CSV file.

This is intentionally designed as an MVP:

- No database
- No web app
- No background jobs
- No message queues
- No orchestration framework
- No multi-service architecture

Everything runs locally from one Python script.

## 2. Project Goal

The goal of the project is to create a simple but useful pipeline for equity analysis that combines:

- Official SEC filing data
- Filing text extraction
- LLM-based KPI extraction
- Optional management sentiment scoring
- Basic XBRL validation
- CSV output for downstream analysis

This gives a practical example of how structured finance data and LLM reasoning can be combined in one workflow.

## 3. What the Project Produces

For each ticker, the project produces one final row containing:

- Company identification details
- Filing metadata
- Revenue
- Basic EPS
- Diluted EPS
- Gross profit
- Gross margin
- Optional management sentiment metrics
- Extraction confidence
- XBRL validation values
- Notes about the extraction

The final output is saved as:

`data/output/equity_kpi_sentiment.csv`

## 4. End-to-End Workflow

The pipeline follows this sequence:

### Step 1. Read configuration from environment variables

The script expects `OPENAI_API_KEY` in the shell environment.

Optional variables:

- `OPENAI_MODEL`
- `SEC_COMPANY_NAME`
- `SEC_EMAIL`

These optional SEC values help create a cleaner SEC-compliant user-agent header.

### Step 2. Resolve the ticker to a CIK

The SEC identifies companies by CIK, not ticker.

The project:

- Calls the SEC ticker mapping file
- Converts the ticker to uppercase
- Maps the ticker to the company CIK
- Normalizes the CIK to a 10-digit string

### Step 3. Find the latest 10-Q filing

Using the SEC submissions API, the script:

- Pulls recent filing history for the company
- Looks through recent forms
- Selects the latest filing where `form == 10-Q`
- Builds the official SEC filing URL

### Step 4. Download the filing

The primary download path uses `sec-edgar-downloader`.

If the local download path is difficult to locate or fails, the script falls back to directly requesting the SEC filing URL and cleaning the response text.

### Step 5. Clean the filing text

The script uses BeautifulSoup and regex cleanup to:

- Remove script/style/noscript tags
- Convert HTML into plain text
- Normalize large whitespace blocks

This creates text that is easier for an LLM to read.

### Step 6. Extract KPI-relevant sections

Instead of sending the full filing to the model, the script reduces cost and noise by searching for finance-related keywords such as:

- Revenue
- Gross profit
- Gross margin
- Earnings per share
- Consolidated statements of operations

It then builds focused text windows around those matches.

### Step 7. Extract KPIs with OpenAI

The script sends the focused filing text to the OpenAI Responses API with a strict JSON schema.

It asks the model to extract:

- Period end
- Revenue in USD millions
- Gross profit in USD millions
- Gross margin percentage
- Basic EPS
- Diluted EPS
- Confidence
- Notes

The schema-based response reduces formatting inconsistency and makes the output easier to parse.

### Step 8. Validate with SEC XBRL facts

The script then calls SEC company facts and tries to match the same filing by:

- Accession number
- Report date
- 10-Q form type
- Duration close to one quarter

It pulls validation values for:

- Revenue
- Gross profit
- Basic EPS
- Diluted EPS
- Gross margin derived from revenue and gross profit

This is used as a sanity check rather than the primary extraction source.

### Step 9. Optional transcript sentiment scoring

If a public transcript URL is provided, the script:

- Downloads the transcript page
- Removes layout noise
- Trims the text to emphasize prepared remarks over Q&A
- Sends it to OpenAI for structured sentiment scoring

The model returns:

- `management_sentiment_score`
- `sentiment_label`
- `drivers`
- `risk_flags`
- `confidence`
- `notes`

### Step 10. Build the final row and save CSV

The script combines:

- Filing metadata
- LLM KPI extraction
- Optional sentiment output
- XBRL validation values

It converts all targets into a pandas DataFrame and writes the result to CSV.

## 5. Project Structure

Below is the current structure of the project folder, including generated runtime folders:

```text
Project/
├── equity_pipeline.py
├── README.md
├── project.md
├── requirements.txt
├── targets.example.csv
├── data/
│   ├── filings/
│   │   └── sec-edgar-filings/
│   │       └── AAPL/
│   │           └── 10-Q/
│   │               └── 0000320193-26-000006/
│   │                   └── ...downloaded SEC filing files...
│   └── output/
│       └── equity_kpi_sentiment.csv
└── __pycache__/
    └── equity_pipeline.cpython-313.pyc
```

### Structure Explanation

- `equity_pipeline.py`
  Main application script. All pipeline logic lives here.

- `README.md`
  Short usage guide for setup and execution.

- `project.md`
  Detailed technical and functional documentation for the project.

- `requirements.txt`
  Python dependencies required to run the project.

- `targets.example.csv`
  Sample input file for batch processing multiple tickers.

- `data/filings/`
  Stores downloaded SEC filing files.

- `data/output/`
  Stores the generated result CSV.

- `__pycache__/`
  Python-generated bytecode cache folder.

## 6. Main Script Architecture

The script is organized into logical sections.

### A. Configuration and runtime setup

Important functions:

- `clean_env_value`
- `refresh_runtime_config`
- `ensure_openai_client`

Purpose:

- Read environment variables
- Clean whitespace from environment values
- Initialize the OpenAI client
- Build SEC request headers

### B. SEC helper functions

Important functions:

- `sec_get_json`
- `normalize_cik`
- `get_ticker_cik_map`
- `cik_for_ticker`
- `get_submissions`
- `latest_10q_metadata`

Purpose:

- Call SEC endpoints
- Resolve ticker to CIK
- Identify the latest 10-Q
- Build filing metadata

### C. Filing download and cleaning

Important functions:

- `download_latest_10q_with_sec_edgar_downloader`
- `clean_html_to_text`
- `read_filing_text`
- `fetch_filing_text_from_url`

Purpose:

- Download the latest filing locally
- Parse HTML and text files
- Clean filing content into plain text
- Provide a fallback if downloader output is not easily found

### D. Transcript scraping

Important functions:

- `scrape_public_transcript`
- `trim_transcript_for_sentiment`

Purpose:

- Pull transcript text from a public URL
- Reduce unnecessary content
- Focus sentiment scoring on management commentary

### E. LLM extraction and sentiment scoring

Important functions:

- `extract_relevant_windows`
- `parse_response_json`
- `call_openai_json`
- `extract_kpis_from_10q_llm`
- `score_management_sentiment_llm`

Purpose:

- Identify relevant text chunks
- Call the OpenAI Responses API
- Enforce strict structured outputs
- Extract finance KPIs
- Score management tone

### F. XBRL validation logic

Important functions:

- `get_company_facts`
- `parse_iso_date`
- `duration_days`
- `select_fact_value`
- `extract_xbrl_validation_kpis`

Purpose:

- Query SEC company facts
- Match the correct quarterly facts
- Pull validation values for revenue, EPS, and gross profit
- Derive XBRL gross margin

### G. Final output assembly

Important pieces:

- `EquityAnalysisRow`
- `safe_float`
- `build_extraction_notes`
- `run_pipeline_for_target`
- `load_targets`
- `main`

Purpose:

- Standardize the final row structure
- Convert values safely
- Merge extraction and validation output
- Process one or many tickers
- Save final CSV output

## 7. Input and Output Design

### Input Modes

The project supports two input styles:

#### Single ticker mode

Example:

```bash
python equity_pipeline.py --ticker AAPL
```

#### Single ticker with transcript mode

Example:

```bash
python equity_pipeline.py --ticker AAPL --transcript-url "https://example.com/transcript"
```

#### Batch mode

Example:

```bash
python equity_pipeline.py --targets-csv targets.example.csv
```

The batch CSV should contain:

- `ticker`
- `transcript_url`

### Output Columns

The final output includes these fields:

- `ticker`
- `company_name`
- `cik`
- `accession`
- `filing_date`
- `report_date`
- `filing_url`
- `transcript_url`
- `revenue_millions_usd`
- `eps_diluted`
- `eps_basic`
- `gross_profit_millions_usd`
- `gross_margin_pct`
- `management_sentiment_score`
- `sentiment_label`
- `sentiment_drivers`
- `sentiment_risk_flags`
- `kpi_confidence`
- `sentiment_confidence`
- `extraction_notes`
- `xbrl_revenue_millions_usd`
- `xbrl_eps_diluted`
- `xbrl_gross_margin_pct`

## 8. Technologies Used

This project uses:

- `Python`
- `openai`
- `pandas`
- `requests`
- `beautifulsoup4`
- `lxml`
- `sec-edgar-downloader`

### Why each tool is used

- `openai`
  For structured extraction of KPIs and sentiment.

- `pandas`
  For building and exporting the final CSV.

- `requests`
  For SEC API calls and transcript downloads.

- `beautifulsoup4`
  For parsing filing HTML and transcript HTML.

- `lxml`
  Fast parser backend used by BeautifulSoup.

- `sec-edgar-downloader`
  For downloading SEC filings locally.

## 9. How the OpenAI Integration Works

The project uses the OpenAI Responses API.

Key design choices:

- JSON-schema structured outputs
- Strict response formatting
- Retry logic across fallback models

Default model behavior:

- Starts with `gpt-5o-mini`
- Falls back to `gpt-5-mini`
- Falls back to `gpt-5.4-mini`
- Falls back to `gpt-4o-mini`

This makes the script more resilient if the preferred model ID is unavailable in the account.

## 10. How the SEC Integration Works

The project uses two SEC data paths:

### SEC metadata and XBRL APIs

Used for:

- Ticker-to-CIK resolution
- Submission history lookup
- Company facts validation

### SEC filing downloads

Used for:

- Getting the latest 10-Q filing files
- Reading raw text and HTML from the filing

The SEC integration is valuable because it gives both:

- Official filing text
- Official structured validation data

## 11. Error Handling and Resilience

The script includes practical fallback behavior:

- If the local SEC download path is hard to find, it fetches the filing directly from the SEC URL.
- If XBRL validation fails, the pipeline still completes and writes the row.
- If the requested OpenAI model fails because it is unavailable, the script tries fallback models.
- If no transcript URL is provided, the script still completes KPI extraction and leaves sentiment fields blank.

This is appropriate for an MVP because it keeps the workflow moving even if one optional part fails.

## 12. Example of Current Working Result

The project has already been tested successfully for `AAPL`.

That run produced:

- A downloaded Apple 10-Q under `data/filings/`
- A CSV row in `data/output/equity_kpi_sentiment.csv`

The generated CSV includes extracted quarterly values and XBRL validation fields.

## 13. Current Limitations

This project works well as a course or prototype project, but it still has several limitations:

- It is a single-script architecture.
- It does not store results in a database.
- It does not cache SEC API responses.
- It depends on transcript pages being public and scrapeable.
- It relies on LLM extraction, which can still be imperfect.
- It validates only selected KPI fields.
- It does not include a testing suite yet.
- It does not include a user interface.

## 14. Possible Future Improvements

Good next-step improvements would be:

- Add unit tests for helper functions
- Add logging instead of only using `print`
- Add caching for SEC API responses
- Add transcript vendor support
- Add more KPI fields such as operating income, net income, and free cash flow
- Add batch summaries across multiple companies
- Add a Streamlit or Flask dashboard
- Add database persistence
- Add retry/backoff behavior for all network calls
- Add more detailed reconciliation between LLM extraction and XBRL values

## 15. How to Run the Project

### Install dependencies

```bash
pip install -r requirements.txt
```

### Set required environment variable

PowerShell:

```powershell
$env:OPENAI_API_KEY="your_openai_key"
```

Optional:

```powershell
$env:OPENAI_MODEL="gpt-5-mini"
$env:SEC_COMPANY_NAME="YourCompanyName"
$env:SEC_EMAIL="your.email@domain.com"
```

### Run for one company

```bash
python equity_pipeline.py --ticker AAPL
```

### Run for one company with transcript sentiment

```bash
python equity_pipeline.py --ticker AAPL --transcript-url "https://your-public-transcript-url.com/aapl-qx-earnings-call"
```

### Run for multiple companies

```bash
python equity_pipeline.py --targets-csv targets.example.csv
```

## 16. Summary

This project is a practical equity analysis automation pipeline that combines SEC filings, XBRL data, and OpenAI structured extraction in one local Python workflow.

It is simple enough to run as a class project, but strong enough to demonstrate:

- API integration
- Data extraction
- Text cleaning
- LLM-based structured output
- Financial KPI analysis
- Optional sentiment scoring
- CSV-based reporting

In short, it is a compact financial data engineering and LLM application project built around real-world public market data.
