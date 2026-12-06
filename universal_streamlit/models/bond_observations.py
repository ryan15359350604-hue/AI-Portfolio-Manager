"""Validate bond yield observations sourced by the connected AI."""

import math
from datetime import date, datetime, timezone
from urllib.parse import urlsplit


def validate_observation(observation, reviewed_tickers, source_urls):
    ticker = observation["ticker"].strip().upper()
    if ticker not in reviewed_tickers:
        raise ValueError("Apply the proposed ticker shortlist before submitting its YTM.")
    url = observation["source_url"]
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or url not in source_urls:
        raise ValueError("Use an HTTPS source returned by web search in this conversation turn.")
    if observation["metric"] != "yield_to_maturity":
        raise ValueError("Submit the published YTM metric.")
    value = observation["ytm"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not -1 < value < 1:
        raise ValueError("YTM must be a finite annual decimal.")
    as_of = date.fromisoformat(observation["as_of_date"])
    if not 0 <= (datetime.now(timezone.utc).date() - as_of).days <= 45:
        raise ValueError("The yield observation must have a publication date within 45 days.")
    if not observation["issuer"].strip() or not observation["evidence_quote"].strip():
        raise ValueError("Include the issuer and a short quotation identifying the fund and YTM.")
    return {
        **observation, "ticker": ticker, "ytm": float(value),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "validation": "Search provenance, date and numeric checks; extraction supplied by AI",
    }


def search_sources(response):
    urls = set()
    for item in response.output:
        data = item.model_dump() if hasattr(item, "model_dump") else item
        if data.get("type") == "web_search_call":
            for source in (data.get("action") or {}).get("sources", []):
                if source.get("url"):
                    urls.add(source["url"])
        for part in data.get("content", []):
            for annotation in part.get("annotations", []):
                if annotation.get("type") == "url_citation" and annotation.get("url"):
                    urls.add(annotation["url"])
    return urls
