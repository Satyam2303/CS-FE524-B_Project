import argparse
import json
import os
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup
from openai import OpenAI
from sec_edgar_downloader import Downloader


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FILINGS_DIR = DATA_DIR / "filings"
OUTPUT_DIR = DATA_DIR / "output"

DATA_DIR.mkdir(exist_ok=True)
FILINGS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

FALLBACK_MODELS = ("gpt-5-mini", "gpt-5.4-mini", "gpt-4o-mini")

OPENAI_API_KEY: Optional[str] = None
OPENAI_MODEL = "gpt-5o-mini"
SEC_COMPANY_NAME = "EquityAnalysisMVP"
SEC_EMAIL = "your.email@example.com"
SEC_HEADERS: Dict[str, str] = {}
client: Optional[OpenAI] = None


def clean_env_value(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.getenv(name, default)
    if value is None:
        return None
    return value.strip().strip('"').strip("'")


def refresh_runtime_config() -> None:
    global OPENAI_API_KEY, OPENAI_MODEL, SEC_COMPANY_NAME, SEC_EMAIL, SEC_HEADERS, client

    OPENAI_API_KEY = clean_env_value("OPENAI_API_KEY")
    OPENAI_MODEL = clean_env_value("OPENAI_MODEL", "gpt-5o-mini") or "gpt-5o-mini"
    SEC_COMPANY_NAME = (
        clean_env_value("SEC_COMPANY_NAME", "EquityAnalysisMVP") or "EquityAnalysisMVP"
    )
    SEC_EMAIL = (
        clean_env_value("SEC_EMAIL", "your.email@example.com")
        or "your.email@example.com"
    )
    SEC_HEADERS = {
        "User-Agent": f"{SEC_COMPANY_NAME} {SEC_EMAIL}",
        "Accept-Encoding": "gzip, deflate",
        "Accept": "application/json,text/html,*/*",
    }
    client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None


refresh_runtime_config()


def ensure_openai_client() -> OpenAI:
    if client is None:
        raise RuntimeError(
            "OPENAI_API_KEY is not set in your environment."
        )
    return client


def sec_get_json(url: str, sleep_seconds: float = 0.2) -> Dict[str, Any]:
    """
    Simple SEC GET helper. Keeps requests slow enough for an MVP.
    """
    time.sleep(sleep_seconds)
    resp = requests.get(url, headers=SEC_HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.json()


def normalize_cik(cik: str | int) -> str:
    return str(cik).zfill(10)


def get_ticker_cik_map() -> Dict[str, str]:
    """
    SEC ticker file maps tickers to CIKs.
    """
    url = "https://www.sec.gov/files/company_tickers.json"
    data = sec_get_json(url)
    mapping = {}
    for _, row in data.items():
        ticker = row["ticker"].upper()
        cik = normalize_cik(row["cik_str"])
        mapping[ticker] = cik
    return mapping


def cik_for_ticker(ticker: str) -> str:
    ticker = ticker.upper().strip()
    mapping = get_ticker_cik_map()

    if ticker not in mapping:
        raise ValueError(f"Ticker not found in SEC ticker map: {ticker}")

    return mapping[ticker]


def get_submissions(cik: str) -> Dict[str, Any]:
    cik = normalize_cik(cik)
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    return sec_get_json(url)


def latest_10q_metadata(ticker: str) -> Dict[str, Any]:
    """
    Finds the latest 10-Q metadata from SEC submissions.
    """
    ticker = ticker.upper().strip()
    cik = cik_for_ticker(ticker)
    submissions = get_submissions(cik)

    recent = submissions["filings"]["recent"]

    for idx, form in enumerate(recent["form"]):
        if form == "10-Q":
            accession = recent["accessionNumber"][idx]
            primary_doc = recent["primaryDocument"][idx]
            filing_date = recent["filingDate"][idx]
            report_date = recent["reportDate"][idx] or filing_date
            company_name = submissions.get("name", "")

            accession_no_dashes = accession.replace("-", "")
            cik_no_leading_zero = str(int(cik))
            filing_url = (
                f"https://www.sec.gov/Archives/edgar/data/"
                f"{cik_no_leading_zero}/{accession_no_dashes}/{primary_doc}"
            )

            return {
                "ticker": ticker,
                "cik": cik,
                "company_name": company_name,
                "accession": accession,
                "filing_date": filing_date,
                "report_date": report_date,
                "primary_doc": primary_doc,
                "filing_url": filing_url,
            }

    raise ValueError(f"No 10-Q found for ticker: {ticker}")


def download_latest_10q_with_sec_edgar_downloader(ticker: str) -> Path:
    """
    Downloads the latest 10-Q to local disk.

    sec-edgar-downloader has changed constructor signatures across versions,
    so this tries the modern signature first, then a fallback.
    """
    ticker = ticker.upper().strip()

    try:
        dl = Downloader(SEC_COMPANY_NAME, SEC_EMAIL, str(FILINGS_DIR))
    except TypeError:
        dl = Downloader(SEC_COMPANY_NAME, SEC_EMAIL)

    dl.get("10-Q", ticker, limit=1)

    candidates: List[Path] = []
    search_roots = [FILINGS_DIR, BASE_DIR, Path.cwd()]

    for root in search_roots:
        if root.exists():
            candidates.extend(root.rglob("*.htm"))
            candidates.extend(root.rglob("*.html"))
            candidates.extend(root.rglob("*.txt"))

    ticker_candidates = [
        path
        for path in candidates
        if ticker.lower() in str(path).lower() and "10-q" in str(path).lower()
    ]

    if not ticker_candidates:
        ticker_candidates = [
            path for path in candidates if "10-q" in str(path).lower()
        ]

    if not ticker_candidates:
        raise FileNotFoundError(f"Downloaded filing not found for {ticker}")

    latest_file = max(ticker_candidates, key=lambda path: path.stat().st_mtime)
    return latest_file


def clean_html_to_text(raw: str) -> str:
    soup = BeautifulSoup(raw, "lxml")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    text = soup.get_text("\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def read_filing_text(path: Path) -> str:
    raw = path.read_text(errors="ignore")
    return clean_html_to_text(raw)


def fetch_filing_text_from_url(filing_url: str) -> str:
    """
    Fallback if local downloader output is hard to find.
    """
    resp = requests.get(filing_url, headers=SEC_HEADERS, timeout=30)
    resp.raise_for_status()
    return clean_html_to_text(resp.text)


def scrape_public_transcript(transcript_url: str) -> str:
    headers = {
        "User-Agent": f"{SEC_COMPANY_NAME} {SEC_EMAIL}",
        "Accept": "text/html,*/*",
    }

    resp = requests.get(transcript_url, headers=headers, timeout=30)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")

    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()

    text = soup.get_text("\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)

    return text.strip()


def trim_transcript_for_sentiment(text: str, max_chars: int = 90_000) -> str:
    """
    Prefer prepared remarks for management sentiment.
    If the transcript has Q&A markers, keep mostly the section before Q&A.
    """
    qna_match = re.search(
        r"(question-and-answer|questions and answers|q&a|question and answer)",
        text,
        flags=re.IGNORECASE,
    )

    if qna_match and qna_match.start() > 5_000:
        prepared = text[: qna_match.start()]
    else:
        prepared = text

    return prepared[:max_chars]


def extract_relevant_windows(
    text: str,
    keywords: List[str],
    window_chars: int = 8_000,
    max_chars: int = 70_000,
) -> str:
    """
    Pulls text windows around likely financial statement sections.
    Keeps token costs low.
    """
    lower = text.lower()
    spans: List[Tuple[int, int]] = []

    for keyword in keywords:
        start = 0
        keyword_lower = keyword.lower()

        while True:
            idx = lower.find(keyword_lower, start)
            if idx == -1:
                break

            left = max(0, idx - window_chars // 2)
            right = min(len(text), idx + window_chars // 2)
            spans.append((left, right))
            start = idx + len(keyword_lower)

    if not spans:
        return text[:max_chars]

    spans.sort()
    merged = []

    for left, right in spans:
        if not merged or left > merged[-1][1]:
            merged.append([left, right])
        else:
            merged[-1][1] = max(merged[-1][1], right)

    chunks = []
    total = 0

    for left, right in merged:
        chunk = text[left:right]
        if total + len(chunk) > max_chars:
            remaining = max_chars - total
            if remaining > 0:
                chunks.append(chunk[:remaining])
            break

        chunks.append(chunk)
        total += len(chunk)

    return "\n\n--- WINDOW BREAK ---\n\n".join(chunks)


def parse_response_json(response: Any) -> Dict[str, Any]:
    output_text = getattr(response, "output_text", None)
    if output_text:
        return json.loads(output_text)

    output = getattr(response, "output", []) or []

    for item in output:
        for content in getattr(item, "content", []) or []:
            text_value = getattr(content, "text", None)
            if text_value:
                return json.loads(text_value)

    raise RuntimeError("OpenAI response did not contain JSON output.")


def call_openai_json(
    schema_name: str,
    schema: Dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    max_output_tokens: int = 1_200,
) -> Dict[str, Any]:
    """
    Calls the OpenAI Responses API with JSON schema output.
    Retries with fallback models if the default model name is unavailable.
    """
    api_client = ensure_openai_client()

    models_to_try = [OPENAI_MODEL]
    for fallback in FALLBACK_MODELS:
        if fallback not in models_to_try:
            models_to_try.append(fallback)

    last_exc: Optional[Exception] = None

    for model_name in models_to_try:
        try:
            response = api_client.responses.create(
                model=model_name,
                input=[
                    {
                        "role": "system",
                        "content": [
                            {
                                "type": "input_text",
                                "text": system_prompt,
                            }
                        ],
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": user_prompt,
                            }
                        ],
                    },
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "schema": schema,
                        "strict": True,
                    }
                },
                max_output_tokens=max_output_tokens,
            )
            return parse_response_json(response)
        except Exception as exc:
            last_exc = exc
            message = str(exc).lower()

            if "model" in message or "not found" in message or "does not exist" in message:
                continue

            raise

    raise RuntimeError(
        "OpenAI model failed. Tried: "
        f"{', '.join(models_to_try)}. "
        "Set OPENAI_MODEL to a model available in your account."
    ) from last_exc


KPI_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "period_end": {"type": ["string", "null"]},
        "revenue_millions_usd": {"type": ["number", "null"]},
        "gross_profit_millions_usd": {"type": ["number", "null"]},
        "gross_margin_pct": {"type": ["number", "null"]},
        "eps_diluted": {"type": ["number", "null"]},
        "eps_basic": {"type": ["number", "null"]},
        "source_units": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
        "notes": {"type": "string"},
    },
    "required": [
        "period_end",
        "revenue_millions_usd",
        "gross_profit_millions_usd",
        "gross_margin_pct",
        "eps_diluted",
        "eps_basic",
        "source_units",
        "confidence",
        "notes",
    ],
}


SENTIMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "management_sentiment_score": {
            "type": "number",
            "minimum": -100,
            "maximum": 100,
        },
        "sentiment_label": {
            "type": "string",
            "enum": [
                "very_negative",
                "negative",
                "neutral",
                "positive",
                "very_positive",
            ],
        },
        "drivers": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 5,
        },
        "risk_flags": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 5,
        },
        "confidence": {"type": "number"},
        "notes": {"type": "string"},
    },
    "required": [
        "management_sentiment_score",
        "sentiment_label",
        "drivers",
        "risk_flags",
        "confidence",
        "notes",
    ],
}


def extract_kpis_from_10q_llm(
    ticker: str,
    filing_text: str,
    meta: Dict[str, Any],
) -> Dict[str, Any]:
    keywords = [
        "consolidated statements of operations",
        "consolidated statements of income",
        "net sales",
        "revenue",
        "revenues",
        "gross profit",
        "gross margin",
        "earnings per share",
        "diluted",
    ]

    focused_text = extract_relevant_windows(
        filing_text,
        keywords=keywords,
        window_chars=10_000,
        max_chars=70_000,
    )

    system_prompt = (
        "You are a precise financial data extraction engine. "
        "Extract only values explicitly supported by the filing text. "
        "Do not guess. Return null when a value is not present."
    )

    user_prompt = f"""
Ticker: {ticker}
Company: {meta.get("company_name")}
10-Q filing date: {meta.get("filing_date")}
10-Q report date: {meta.get("report_date")}
Accession: {meta.get("accession")}

Task:
Extract the current fiscal quarter KPI values from the 10-Q:
1. Revenue in USD millions
2. Diluted EPS
3. Basic EPS
4. Gross profit in USD millions
5. Gross margin percentage

Rules:
- Prefer the three-month current quarter, not six-month or nine-month year-to-date.
- Convert revenue and gross profit to USD millions.
- If the filing reports values in thousands, divide by 1,000.
- If the filing reports values in millions, use as-is.
- Gross margin percentage = gross profit / revenue * 100.
- If gross profit is unavailable, return gross_profit_millions_usd as null.
- If gross margin cannot be calculated, return gross_margin_pct as null.
- Keep notes short and mention any ambiguity.

Filing text:
{focused_text}
"""

    return call_openai_json(
        schema_name="kpi_extraction",
        schema=KPI_SCHEMA,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
    )


def score_management_sentiment_llm(
    ticker: str,
    transcript_text: str,
    period_end: Optional[str],
) -> Dict[str, Any]:
    focused_text = trim_transcript_for_sentiment(transcript_text)

    system_prompt = (
        "You are a financial sentiment analyst. "
        "Score management tone based only on management commentary. "
        "Ignore analyst opinions where possible."
    )

    user_prompt = f"""
Ticker: {ticker}
Period end: {period_end}

Task:
Score management sentiment from this earnings call transcript.

Scoring:
- -100 = extremely negative
- 0 = neutral
- +100 = extremely positive

Consider:
- Demand tone
- Margin tone
- Guidance tone
- Cost pressure
- Pricing power
- Capital allocation confidence
- Risk language
- Repeated cautious language

Return concise drivers and risk flags.

Transcript:
{focused_text}
"""

    return call_openai_json(
        schema_name="management_sentiment",
        schema=SENTIMENT_SCHEMA,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
    )


def get_company_facts(cik: str) -> Dict[str, Any]:
    cik = normalize_cik(cik)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    return sec_get_json(url)


def parse_iso_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None


def duration_days(fact: Dict[str, Any]) -> Optional[int]:
    start = parse_iso_date(fact.get("start"))
    end = parse_iso_date(fact.get("end"))

    if not start or not end:
        return None

    return (end - start).days


def select_fact_value(
    company_facts: Dict[str, Any],
    tags: List[str],
    units: List[str],
    accession: str,
    report_date: str,
) -> Optional[Dict[str, Any]]:
    us_gaap = company_facts.get("facts", {}).get("us-gaap", {})
    candidates = []

    for tag in tags:
        tag_obj = us_gaap.get(tag)
        if not tag_obj:
            continue

        for unit in units:
            unit_facts = tag_obj.get("units", {}).get(unit, [])

            for fact in unit_facts:
                if fact.get("form") != "10-Q":
                    continue

                if fact.get("accn") != accession:
                    continue

                if fact.get("end") != report_date:
                    continue

                copied = dict(fact)
                copied["_tag"] = tag
                copied["_unit"] = unit
                copied["_duration_days"] = duration_days(fact)
                candidates.append(copied)

    if not candidates:
        return None

    quarterly = [
        candidate
        for candidate in candidates
        if candidate.get("_duration_days") is not None
        and 60 <= candidate["_duration_days"] <= 110
    ]

    pool = quarterly if quarterly else candidates

    pool.sort(
        key=lambda candidate: (
            abs((candidate.get("_duration_days") or 90) - 90),
            candidate.get("filed", ""),
        )
    )

    return pool[0]


def extract_xbrl_validation_kpis(meta: Dict[str, Any]) -> Dict[str, Any]:
    facts = get_company_facts(meta["cik"])
    accession = meta["accession"]
    report_date = meta["report_date"]

    revenue_fact = select_fact_value(
        company_facts=facts,
        tags=[
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "Revenues",
        ],
        units=["USD"],
        accession=accession,
        report_date=report_date,
    )

    gross_profit_fact = select_fact_value(
        company_facts=facts,
        tags=["GrossProfit"],
        units=["USD"],
        accession=accession,
        report_date=report_date,
    )

    diluted_eps_fact = select_fact_value(
        company_facts=facts,
        tags=["EarningsPerShareDiluted"],
        units=["USD/shares", "USD / shares"],
        accession=accession,
        report_date=report_date,
    )

    basic_eps_fact = select_fact_value(
        company_facts=facts,
        tags=["EarningsPerShareBasic"],
        units=["USD/shares", "USD / shares"],
        accession=accession,
        report_date=report_date,
    )

    revenue_m = None
    gross_profit_m = None
    gross_margin_pct = None

    if revenue_fact and revenue_fact.get("val") is not None:
        revenue_m = float(revenue_fact["val"]) / 1_000_000

    if gross_profit_fact and gross_profit_fact.get("val") is not None:
        gross_profit_m = float(gross_profit_fact["val"]) / 1_000_000

    if revenue_m is not None and gross_profit_m is not None and revenue_m != 0:
        gross_margin_pct = gross_profit_m / revenue_m * 100

    return {
        "xbrl_revenue_millions_usd": revenue_m,
        "xbrl_gross_profit_millions_usd": gross_profit_m,
        "xbrl_gross_margin_pct": gross_margin_pct,
        "xbrl_eps_diluted": float(diluted_eps_fact["val"]) if diluted_eps_fact else None,
        "xbrl_eps_basic": float(basic_eps_fact["val"]) if basic_eps_fact else None,
        "xbrl_revenue_tag": revenue_fact.get("_tag") if revenue_fact else None,
        "xbrl_gross_profit_tag": gross_profit_fact.get("_tag") if gross_profit_fact else None,
    }


@dataclass
class EquityAnalysisRow:
    ticker: str
    company_name: str
    cik: str
    accession: str
    filing_date: str
    report_date: str
    filing_url: str
    transcript_url: Optional[str]

    revenue_millions_usd: Optional[float]
    eps_diluted: Optional[float]
    eps_basic: Optional[float]
    gross_profit_millions_usd: Optional[float]
    gross_margin_pct: Optional[float]

    management_sentiment_score: Optional[float]
    sentiment_label: Optional[str]
    sentiment_drivers: str
    sentiment_risk_flags: str

    kpi_confidence: Optional[float]
    sentiment_confidence: Optional[float]
    extraction_notes: str

    xbrl_revenue_millions_usd: Optional[float]
    xbrl_eps_diluted: Optional[float]
    xbrl_gross_margin_pct: Optional[float]


def safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None

    try:
        return float(value)
    except Exception:
        return None


def build_extraction_notes(
    kpi_result: Dict[str, Any],
    xbrl_validation: Dict[str, Any],
) -> str:
    notes = (kpi_result.get("notes") or "").strip()
    revenue = safe_float(kpi_result.get("revenue_millions_usd"))
    xbrl_revenue = safe_float(xbrl_validation.get("xbrl_revenue_millions_usd"))

    if (
        revenue is not None
        and xbrl_revenue is not None
        and abs(revenue - xbrl_revenue) > 1
    ):
        mismatch_note = (
            f"Revenue mismatch vs XBRL: extracted={revenue:.2f}M, "
            f"xbrl={xbrl_revenue:.2f}M."
        )
        notes = f"{notes} {mismatch_note}".strip()

    return notes


def run_pipeline_for_target(
    ticker: str,
    transcript_url: Optional[str],
) -> EquityAnalysisRow:
    ticker = ticker.upper().strip()

    print(f"Processing {ticker}...")

    meta = latest_10q_metadata(ticker)

    try:
        filing_path = download_latest_10q_with_sec_edgar_downloader(ticker)
        filing_text = read_filing_text(filing_path)
    except Exception as exc:
        print(f"Local download failed for {ticker}: {exc}")
        print("Falling back to direct SEC filing URL fetch.")
        filing_text = fetch_filing_text_from_url(meta["filing_url"])

    kpi_result = extract_kpis_from_10q_llm(ticker, filing_text, meta)

    try:
        xbrl_validation = extract_xbrl_validation_kpis(meta)
    except Exception as exc:
        print(f"XBRL validation failed for {ticker}: {exc}")
        xbrl_validation = {
            "xbrl_revenue_millions_usd": None,
            "xbrl_gross_profit_millions_usd": None,
            "xbrl_gross_margin_pct": None,
            "xbrl_eps_diluted": None,
            "xbrl_eps_basic": None,
        }

    sentiment_result = None

    if transcript_url:
        transcript_text = scrape_public_transcript(transcript_url)
        sentiment_result = score_management_sentiment_llm(
            ticker=ticker,
            transcript_text=transcript_text,
            period_end=kpi_result.get("period_end") or meta.get("report_date"),
        )

    drivers = []
    risk_flags = []

    if sentiment_result:
        drivers = sentiment_result.get("drivers", [])
        risk_flags = sentiment_result.get("risk_flags", [])

    extraction_notes = build_extraction_notes(kpi_result, xbrl_validation)

    return EquityAnalysisRow(
        ticker=ticker,
        company_name=meta.get("company_name", ""),
        cik=meta["cik"],
        accession=meta["accession"],
        filing_date=meta["filing_date"],
        report_date=meta["report_date"],
        filing_url=meta["filing_url"],
        transcript_url=transcript_url,
        revenue_millions_usd=safe_float(kpi_result.get("revenue_millions_usd")),
        eps_diluted=safe_float(kpi_result.get("eps_diluted")),
        eps_basic=safe_float(kpi_result.get("eps_basic")),
        gross_profit_millions_usd=safe_float(kpi_result.get("gross_profit_millions_usd")),
        gross_margin_pct=safe_float(kpi_result.get("gross_margin_pct")),
        management_sentiment_score=(
            safe_float(sentiment_result.get("management_sentiment_score"))
            if sentiment_result
            else None
        ),
        sentiment_label=sentiment_result.get("sentiment_label") if sentiment_result else None,
        sentiment_drivers=" | ".join(drivers),
        sentiment_risk_flags=" | ".join(risk_flags),
        kpi_confidence=safe_float(kpi_result.get("confidence")),
        sentiment_confidence=(
            safe_float(sentiment_result.get("confidence")) if sentiment_result else None
        ),
        extraction_notes=extraction_notes,
        xbrl_revenue_millions_usd=safe_float(
            xbrl_validation.get("xbrl_revenue_millions_usd")
        ),
        xbrl_eps_diluted=safe_float(xbrl_validation.get("xbrl_eps_diluted")),
        xbrl_gross_margin_pct=safe_float(xbrl_validation.get("xbrl_gross_margin_pct")),
    )


def load_targets(args: argparse.Namespace) -> List[Dict[str, Optional[str]]]:
    if args.targets_csv:
        df = pd.read_csv(args.targets_csv)

        if "ticker" not in df.columns:
            raise ValueError("targets CSV must contain a ticker column")

        if "transcript_url" not in df.columns:
            df["transcript_url"] = None

        return [
            {
                "ticker": str(row["ticker"]).upper().strip(),
                "transcript_url": (
                    str(row["transcript_url"]).strip()
                    if pd.notna(row["transcript_url"])
                    else None
                ),
            }
            for _, row in df.iterrows()
        ]

    if not args.ticker:
        raise ValueError("Provide either --ticker or --targets-csv")

    return [
        {
            "ticker": args.ticker.upper().strip(),
            "transcript_url": args.transcript_url,
        }
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Lean MVP Equity Analysis Pipeline")

    parser.add_argument("--ticker", help="Ticker, for example AAPL")
    parser.add_argument(
        "--transcript-url",
        help="Public earnings call transcript URL",
        default=None,
    )
    parser.add_argument(
        "--targets-csv",
        help="CSV with columns: ticker, transcript_url",
        default=None,
    )
    parser.add_argument(
        "--output",
        help="Output CSV path",
        default=str(OUTPUT_DIR / "equity_kpi_sentiment.csv"),
    )

    args = parser.parse_args()

    targets = load_targets(args)
    rows = []

    refresh_runtime_config()
    print(f"Model preference: {OPENAI_MODEL}")

    if SEC_EMAIL == "your.email@example.com":
        print(
            "Warning: SEC_EMAIL is using the default placeholder value. "
            "Set SEC_EMAIL and SEC_COMPANY_NAME as environment variables for best results."
        )

    for target in targets:
        row = run_pipeline_for_target(
            ticker=target["ticker"],
            transcript_url=target.get("transcript_url"),
        )
        rows.append(asdict(row))

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(rows)
    df.to_csv(output_path, index=False)

    print(f"Saved output to: {output_path}")
    print(df)


if __name__ == "__main__":
    main()
