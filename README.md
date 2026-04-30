# Lean MVP Equity Analysis Pipeline

This project downloads the latest SEC 10-Q for a ticker, extracts quarterly KPIs with OpenAI, validates them against SEC XBRL when available, optionally scores management sentiment from a public transcript URL, and writes the results to CSV.

## Files

- `equity_pipeline.py`: main CLI pipeline
- `requirements.txt`: Python dependencies
- `targets.example.csv`: multi-ticker input example

## Environment Variables

At minimum, set:

```powershell
$env:OPENAI_API_KEY="your_openai_key"
```

Recommended:

```powershell
$env:OPENAI_MODEL="gpt-5-mini"
$env:SEC_COMPANY_NAME="YourCompanyName"
$env:SEC_EMAIL="your.email@domain.com"
```

`OPENAI_MODEL` defaults to `gpt-5o-mini` to match the original MVP spec, but the script automatically retries `gpt-5-mini`, `gpt-5.4-mini`, and `gpt-4o-mini` if that model name is unavailable.

## Install

```bash
pip install -r requirements.txt
```

## Run

Single ticker:

```bash
python equity_pipeline.py --ticker AAPL
```

Single ticker with transcript:

```bash
python equity_pipeline.py --ticker AAPL --transcript-url "https://your-public-transcript-url.com/aapl-qx-earnings-call"
```

Multiple tickers:

```bash
python equity_pipeline.py --targets-csv targets.example.csv
```

The default output file is:

```text
data/output/equity_kpi_sentiment.csv
```

## Output columns

```text
ticker
company_name
cik
accession
filing_date
report_date
filing_url
transcript_url
revenue_millions_usd
eps_diluted
eps_basic
gross_profit_millions_usd
gross_margin_pct
management_sentiment_score
sentiment_label
sentiment_drivers
sentiment_risk_flags
kpi_confidence
sentiment_confidence
extraction_notes
xbrl_revenue_millions_usd
xbrl_eps_diluted
xbrl_gross_margin_pct
```

## Notes

- Use public transcript pages where scraping is permitted.
- `OPENAI_API_KEY` must exist in your shell environment before you run the script.
- SEC requests work best when `SEC_COMPANY_NAME` and `SEC_EMAIL` are set to real environment-variable values.
- For the cheapest test run, start with one ticker and no transcript URL.
