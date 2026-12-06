"""Yahoo adjusted-price history for Universal's forecasting adapter."""

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

from .bond_yields import BOND_SOURCES, fetch_bond_ytm
from .bond_observations import validate_observation


def _download(tickers, start, end):
    data = yf.download(
        tickers, start=start, end=end, auto_adjust=False,
        progress=False, threads=False, timeout=30,
    )
    if data.empty:
        raise ValueError("Yahoo returned no prices. Retry or check the selected tickers.")
    prices = data["Adj Close"]
    if isinstance(prices, pd.Series):
        prices = prices.to_frame(tickers[0])
    prices.index = pd.to_datetime(prices.index).tz_localize(None).normalize()
    prices = prices.sort_index()
    missing = [ticker for ticker in tickers if ticker not in prices or prices[ticker].dropna().empty]
    if missing:
        raise ValueError(f"Yahoo has no adjusted prices for: {', '.join(missing)}.")
    return prices


def run(payload: dict) -> dict:
    try:
        market = payload["market"]
        base_currency = payload["client"]["base_currency"]
        tickers = list(dict.fromkeys(market["reviewed_tickers"]))
        if not tickers or any(not isinstance(t, str) or not t for t in tickers):
            raise ValueError("Apply a reviewed ticker shortlist first.")
        end = datetime.now(timezone.utc).date().isoformat()
        start = (pd.Timestamp(end) - pd.DateOffset(years=5)).date().isoformat()
        symbols = list(dict.fromkeys([*tickers, "SPY", "^GSPC"]))
        currencies = {"SPY": "USD", "^GSPC": "USD"}
        classes = {}
        supplied_classes = market.get("asset_classes", {})
        ai_yields = payload.get("results", {}).get("bond_yields", {}).get("observations", {})
        bond_observations = {}
        for ticker in tickers:
            info = yf.Ticker(ticker).get_info()
            currency = info.get("currency")
            if not currency:
                raise ValueError(f"Yahoo did not identify {ticker}'s price currency.")
            currencies[ticker] = currency
            asset_class = "Bond" if ticker in BOND_SOURCES or ticker in ai_yields else supplied_classes.get(ticker)
            if asset_class is None:
                if info.get("quoteType") == "EQUITY":
                    asset_class = "Equity"
                elif info.get("quoteType") == "ETF":
                    category = str(info.get("category", "")).lower()
                    if "bond" in category or "fixed income" in category or "treasury" in category:
                        asset_class = "Bond"
                    elif any(word in category for word in ("stock", "equity", "large", "mid-cap", "small", "sector")):
                        asset_class = "Equity"
            if asset_class not in {"Equity", "Bond"}:
                raise ValueError(f"Provide market.asset_classes for {ticker}; Yahoo classification is ambiguous.")
            classes[ticker] = asset_class
            if asset_class == "Bond":
                if ticker in ai_yields:
                    item = ai_yields[ticker]
                    bond_observations[ticker] = validate_observation(
                        item, tickers, {item["source_url"]}
                    )
                else:
                    bond_observations[ticker] = fetch_bond_ytm(ticker)

        prices = _download(symbols, start, end)[symbols]
        for currency in set(currencies.values()):
            if currency == base_currency:
                continue
            fx_symbol = f"{currency}{base_currency}=X"
            fx = _download([fx_symbol], start, end)[fx_symbol]
            fx = fx.reindex(prices.index.union(fx.index)).sort_index().ffill().reindex(prices.index)
            for ticker in symbols:
                if currencies[ticker] == currency:
                    prices[ticker] = prices[ticker] * fx
        prices = prices.dropna()
        if len(prices) < 4 or not np.isfinite(prices.to_numpy()).all() or (prices <= 0).any().any():
            raise ValueError("Insufficient common, positive adjusted prices after currency conversion.")

        rate = market["risk_free_rate"]
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not np.isfinite(rate) or rate <= -1:
            raise ValueError("Supply a finite annual decimal risk-free rate.")
        rows = prices.rename_axis("date").reset_index()
        rows["date"] = rows["date"].dt.strftime("%Y-%m-%d")
        result = {
            "status": "ok",
            "source": "Yahoo Finance via yfinance",
            "currency": base_currency,
            "risk_free_currency": base_currency,
            "risk_free_source": "Workspace annual risk-free assumption, constant across the estimation window",
            "asset_classes": classes,
            "bond_ytm": {ticker: item["ytm"] for ticker, item in bond_observations.items()},
            "bond_ytm_sources": bond_observations,
            "adjusted_close": rows.to_dict("records"),
            "risk_free_rates": [{"date": day, "rate": float(rate)} for day in rows["date"]],
            "as_of_date": rows["date"].iloc[-1],
            "observations": len(rows),
        }
        result["message"] = "Adjusted prices and published bond YTMs are ready for return estimation."
        json.dumps(result, allow_nan=False)
        return result
    except Exception as error:
        return {"status": "error", "message": f"Market data unavailable: {type(error).__name__}: {error}"}
