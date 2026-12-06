"""Retrieve dated bond ETF YTM observations from published issuer pages."""

import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen

BOND_SOURCES = {
    "IEF": "https://www.blackrock.com/uk/professionals/en/products/239456/ishares-710-year-treasury-bond-etf",
    "LQD": "https://www.blackrock.com/uk/professionals/en/products/239566/ishares-iboxx-investment-grade-corporate-bond-etf-lqd",
    "AGG": "https://www.blackrock.com/uk/professionals/en/products/239458/ishares-core-u-s-aggregate-bond-etf-agg",
}


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def parse_ytm(html, ticker, source_url):
    parser = _VisibleText()
    parser.feed(html)
    text = " ".join(parser.parts)
    # Match the dated fund metric, excluding distribution and SEC yield labels.
    match = re.search(
        r"Average Yield to Maturity\s+(?:as of\s+)?"
        r"(\d{1,2}/[A-Za-z]+/\d{4})\s+(-?\d+(?:\.\d+)?)\s*%",
        text, re.IGNORECASE,
    )
    if not match:
        raise ValueError(f"Published dated YTM unavailable for {ticker}; choose another supported bond ETF.")
    date_text = match.group(1).replace("/Sept/", "/Sep/")
    as_of = datetime.strptime(date_text, "%d/%b/%Y").date()
    today = datetime.now(timezone.utc).date()
    if not 0 <= (today - as_of).days <= 45:
        raise ValueError(f"{ticker} issuer YTM is stale or future-dated ({as_of}).")
    value = float(match.group(2)) / 100
    if not -1 < value < 1:
        raise ValueError(f"{ticker} issuer YTM is outside the supported range.")
    return {
        "ytm": value, "as_of_date": as_of.isoformat(),
        "source_url": source_url, "source": "BlackRock published Average Yield to Maturity",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_bond_ytm(ticker):
    url = BOND_SOURCES.get(ticker)
    if url is None:
        raise ValueError(
            f"Automatic YTM is unavailable for {ticker}. Select a supported bond ETF: "
            + ", ".join(BOND_SOURCES)
        )
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-GB,en;q=0.9"})
    with urlopen(request, timeout=30) as response:
        html = response.read(5_000_000).decode("utf-8", errors="replace")
    return parse_ytm(html, ticker, url)
