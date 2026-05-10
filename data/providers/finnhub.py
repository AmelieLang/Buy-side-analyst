"""
Finnhub Provider
Free tier: 60 calls/min. Best for: real-time news, earnings surprises, sentiment.
Get your key at: https://finnhub.io
"""

import os
import requests
from datetime import date, timedelta

from data.providers.base_provider import BaseFinancialProvider


class FinnhubProvider(BaseFinancialProvider):
    name = "finnhub"
    BASE_URL = "https://finnhub.io/api/v1"

    def __init__(self):
        self.api_key = os.environ.get("FINNHUB_API_KEY", "")

    def _check_credentials(self):
        if not self.api_key:
            raise ValueError("FINNHUB_API_KEY not set")

    def _get(self, endpoint: str, params: dict = None) -> dict | list:
        params = params or {}
        params["token"] = self.api_key
        resp = requests.get(f"{self.BASE_URL}{endpoint}", params=params, timeout=15)
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------

    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        try:
            quote = self._get("/quote", {"symbol": ticker.upper()})
            profile = self._get("/stock/profile2", {"symbol": ticker.upper()})
            return {
                "ticker": ticker.upper(),
                "price": self._safe_round(quote.get("c")),           # current
                "change_1d_pct": self._safe_round(quote.get("dp")),  # % change
                "high_52w": self._safe_round(quote.get("h")),        # day high (use 52w from profile)
                "low_52w": self._safe_round(quote.get("l")),
                "open": self._safe_round(quote.get("o")),
                "prev_close": self._safe_round(quote.get("pc")),
                "volume": None,                                        # not in basic quote
                "market_cap_m": self._safe_round((profile.get("marketCapitalization") or 0)),
                "currency": profile.get("currency", "USD"),
                "exchange": profile.get("exchange"),
                "industry": profile.get("finnhubIndustry"),
                "as_of": date.today().isoformat(),
                "source": self.name,
            }
        except Exception as e:
            return {"error": str(e)}

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        try:
            freq = "annual" if period == "annual" else "quarterly"
            financials = self._get(
                "/stock/financials-reported",
                {"symbol": ticker.upper(), "freq": freq}
            )
            data = financials.get("data", [])[:years]
            periods = []
            for report in data:
                ic = report.get("report", {}).get("ic", [])  # income concepts
                cf = report.get("report", {}).get("cf", [])
                bs = report.get("report", {}).get("bs", [])

                def _find(items, *concepts):
                    for c in concepts:
                        for item in items:
                            if item.get("concept", "").lower() == c.lower():
                                return item.get("value")
                    return None

                rev = _find(ic, "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
                ni = _find(ic, "NetIncomeLoss")
                fcf = _find(cf, "NetCashProvidedByUsedInOperatingActivities")

                periods.append({
                    "period_label": report.get("endDate", "")[:7],
                    "revenue_m": self._safe_round((rev or 0) / 1e6) if rev else None,
                    "net_income_m": self._safe_round((ni or 0) / 1e6) if ni else None,
                    "operating_cf_m": self._safe_round((fcf or 0) / 1e6) if fcf else None,
                    "filed": report.get("filed"),
                })

            return {"ticker": ticker.upper(), "period_type": period, "periods": periods, "source": self.name}
        except Exception as e:
            return {"error": str(e)}

    def get_estimates(self, ticker: str) -> dict:
        try:
            rec = self._get("/stock/recommendation", {"symbol": ticker.upper()})
            price_target = self._get("/stock/price-target", {"symbol": ticker.upper()})
            eps_surprise = self._get("/stock/earnings", {"symbol": ticker.upper(), "limit": 4})

            recent_rec = rec[0] if rec else {}
            total = (
                (recent_rec.get("strongBuy") or 0)
                + (recent_rec.get("buy") or 0)
                + (recent_rec.get("hold") or 0)
                + (recent_rec.get("sell") or 0)
                + (recent_rec.get("strongSell") or 0)
            )

            surprises = []
            for e in (eps_surprise or [])[:4]:
                surprises.append({
                    "period": e.get("period"),
                    "actual_eps": self._safe_round(e.get("actual")),
                    "estimated_eps": self._safe_round(e.get("estimate")),
                    "surprise_pct": self._safe_round(e.get("surprisePercent")),
                })

            return {
                "ticker": ticker.upper(),
                "consensus_target_mean": self._safe_round(price_target.get("targetMean")),
                "consensus_target_high": self._safe_round(price_target.get("targetHigh")),
                "consensus_target_low": self._safe_round(price_target.get("targetLow")),
                "analyst_count": price_target.get("lastUpdated"),
                "strong_buy": recent_rec.get("strongBuy"),
                "buy": recent_rec.get("buy"),
                "hold": recent_rec.get("hold"),
                "sell": recent_rec.get("sell"),
                "strong_sell": recent_rec.get("strongSell"),
                "total_analysts": total,
                "period": recent_rec.get("period"),
                "eps_surprises": surprises,
                "source": self.name,
            }
        except Exception as e:
            return {"error": str(e)}

    def get_news(self, ticker: str, limit: int = 10) -> dict:
        try:
            from_date = (date.today() - timedelta(days=30)).isoformat()
            to_date = date.today().isoformat()
            news = self._get(
                "/company-news",
                {"symbol": ticker.upper(), "from": from_date, "to": to_date}
            )
            items = []
            for item in (news or [])[:limit]:
                items.append({
                    "title": item.get("headline", ""),
                    "publisher": item.get("source", ""),
                    "published": item.get("datetime"),
                    "url": item.get("url", ""),
                    "summary": item.get("summary", "")[:300],
                    "sentiment": item.get("sentiment"),
                    "category": item.get("category"),
                })
            return {"ticker": ticker.upper(), "news": items, "source": self.name}
        except Exception as e:
            return {"error": str(e)}
