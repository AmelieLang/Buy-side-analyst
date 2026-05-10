"""
Financial Modeling Prep (FMP) Provider
Free tier: 250 calls/day. Best for: estimates, price targets, transcripts.
Get your key at: https://financialmodelingprep.com
"""

import os
import requests
from datetime import date

from data.providers.base_provider import BaseFinancialProvider


class FMPProvider(BaseFinancialProvider):
    name = "fmp"
    BASE_URL = "https://financialmodelingprep.com/api"

    def __init__(self):
        self.api_key = os.environ.get("FMP_API_KEY", "")

    def _check_credentials(self):
        if not self.api_key:
            raise ValueError("FMP_API_KEY not set")

    def _get(self, endpoint: str, params: dict = None) -> dict | list:
        params = params or {}
        params["apikey"] = self.api_key
        resp = requests.get(
            f"{self.BASE_URL}{endpoint}", params=params, timeout=15
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------

    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        try:
            quote = self._get(f"/v3/quote/{ticker.upper()}")
            if not quote:
                return {"error": "No quote data"}
            q = quote[0]
            return {
                "ticker": ticker.upper(),
                "price": self._safe_round(q.get("price")),
                "currency": "USD",
                "change_1d_pct": self._safe_round(q.get("changesPercentage")),
                "high_52w": self._safe_round(q.get("yearHigh")),
                "low_52w": self._safe_round(q.get("yearLow")),
                "volume": q.get("volume"),
                "avg_volume_30d": q.get("avgVolume"),
                "market_cap_m": self._safe_round((q.get("marketCap") or 0) / 1e6),
                "shares_outstanding_m": self._safe_round(
                    (q.get("sharesOutstanding") or 0) / 1e6
                ),
                "pe_ratio": self._safe_round(q.get("pe")),
                "eps": self._safe_round(q.get("eps")),
                "as_of": date.today().isoformat(),
                "source": self.name,
            }
        except Exception as e:
            return {"error": str(e)}

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        try:
            period_param = "annual" if period == "annual" else "quarter"
            income = self._get(
                f"/v3/income-statement/{ticker.upper()}",
                {"period": period_param, "limit": years}
            )
            balance = self._get(
                f"/v3/balance-sheet-statement/{ticker.upper()}",
                {"period": period_param, "limit": years}
            )
            cashflow = self._get(
                f"/v3/cash-flow-statement/{ticker.upper()}",
                {"period": period_param, "limit": years}
            )

            periods = []
            for i, inc in enumerate(income[:years]):
                bal = balance[i] if i < len(balance) else {}
                cf = cashflow[i] if i < len(cashflow) else {}

                rev = inc.get("revenue") or 0
                gp = inc.get("grossProfit") or 0
                ebitda = inc.get("ebitda") or 0
                ni = inc.get("netIncome") or 0
                fcf = cf.get("freeCashFlow") or 0
                capex = abs(cf.get("capitalExpenditure") or 0)

                row = {
                    "period_label": (inc.get("date") or "")[:7],
                    "revenue_m": self._safe_round(rev / 1e6),
                    "gross_profit_m": self._safe_round(gp / 1e6),
                    "ebitda_m": self._safe_round(ebitda / 1e6),
                    "net_income_m": self._safe_round(ni / 1e6),
                    "eps_diluted": self._safe_round(inc.get("epsdiluted")),
                    "fcf_m": self._safe_round(fcf / 1e6),
                    "capex_m": self._safe_round(capex / 1e6),
                    "cash_m": self._safe_round((bal.get("cashAndCashEquivalents") or 0) / 1e6),
                    "total_debt_m": self._safe_round((bal.get("totalDebt") or 0) / 1e6),
                    "shares_diluted_m": self._safe_round(
                        (inc.get("weightedAverageShsOutDil") or 0) / 1e6
                    ),
                    "gross_margin_pct": self._safe_round(gp / rev * 100) if rev else None,
                    "ebitda_margin_pct": self._safe_round(ebitda / rev * 100) if rev else None,
                    "net_margin_pct": self._safe_round(ni / rev * 100) if rev else None,
                    "fcf_margin_pct": self._safe_round(fcf / rev * 100) if rev else None,
                }

                if i + 1 < len(income):
                    prev_rev = income[i + 1].get("revenue") or 0
                    if prev_rev:
                        row["revenue_growth_yoy_pct"] = self._safe_round(
                            (rev - prev_rev) / abs(prev_rev) * 100
                        )

                periods.append(row)

            return {"ticker": ticker.upper(), "period_type": period, "periods": periods, "source": self.name}
        except Exception as e:
            return {"error": str(e)}

    def get_estimates(self, ticker: str) -> dict:
        try:
            # Analyst estimates
            estimates = self._get(f"/v3/analyst-estimates/{ticker.upper()}", {"limit": 4})
            # Price targets
            targets = self._get(f"/v4/price-target-consensus", {"symbol": ticker.upper()})
            # Ratings
            ratings = self._get(f"/v3/analyst-stock-recommendations/{ticker.upper()}", {"limit": 1})

            est_data = []
            for e in estimates[:4]:
                est_data.append({
                    "period": e.get("date", "")[:7],
                    "revenue_avg_m": self._safe_round((e.get("estimatedRevenueAvg") or 0) / 1e6),
                    "revenue_high_m": self._safe_round((e.get("estimatedRevenueHigh") or 0) / 1e6),
                    "revenue_low_m": self._safe_round((e.get("estimatedRevenueLow") or 0) / 1e6),
                    "ebitda_avg_m": self._safe_round((e.get("estimatedEbitdaAvg") or 0) / 1e6),
                    "eps_avg": self._safe_round(e.get("estimatedEpsAvg")),
                    "eps_high": self._safe_round(e.get("estimatedEpsHigh")),
                    "eps_low": self._safe_round(e.get("estimatedEpsLow")),
                })

            tgt = targets[0] if targets else {}
            rating_data = ratings[0] if ratings else {}

            return {
                "ticker": ticker.upper(),
                "consensus_target_high": self._safe_round(tgt.get("targetHigh")),
                "consensus_target_low": self._safe_round(tgt.get("targetLow")),
                "consensus_target_mean": self._safe_round(tgt.get("targetMean")),
                "consensus_target_median": self._safe_round(tgt.get("targetMedian")),
                "strong_buy": rating_data.get("analystRatingsStrongBuy"),
                "buy": rating_data.get("analystRatingsbuy"),
                "hold": rating_data.get("analystRatingsHold"),
                "sell": rating_data.get("analystRatingsSell"),
                "strong_sell": rating_data.get("analystRatingsStrongSell"),
                "estimates": est_data,
                "source": self.name,
            }
        except Exception as e:
            return {"error": str(e)}

    def get_news(self, ticker: str, limit: int = 10) -> dict:
        try:
            news = self._get(f"/v3/stock_news", {"tickers": ticker.upper(), "limit": limit})
            items = []
            for item in news:
                items.append({
                    "title": item.get("title", ""),
                    "publisher": item.get("site", ""),
                    "published": item.get("publishedDate", ""),
                    "url": item.get("url", ""),
                    "summary": item.get("text", "")[:300],
                    "sentiment": item.get("sentiment"),
                })
            return {"ticker": ticker.upper(), "news": items, "source": self.name}
        except Exception as e:
            return {"error": str(e)}

    def search_filings(self, ticker: str, form_type: str = "10-K", limit: int = 5) -> dict:
        try:
            filings = self._get(
                f"/v3/sec_filings/{ticker.upper()}",
                {"type": form_type, "limit": limit}
            )
            items = []
            for f in filings:
                items.append({
                    "form": f.get("type", ""),
                    "filed": f.get("fillingDate", ""),
                    "accepted": f.get("acceptedDate", ""),
                    "url": f.get("link", ""),
                    "report_url": f.get("finalLink", ""),
                })
            return {"ticker": ticker.upper(), "form_type": form_type, "filings": items, "source": self.name}
        except Exception as e:
            return {"error": str(e)}

    def get_transcript(self, ticker: str, quarter: str = None) -> dict:
        try:
            params = {"symbol": ticker.upper()}
            if quarter:
                params["quarter"] = quarter
            transcripts = self._get("/v3/earning_call_transcript", params)
            if not transcripts:
                return {"error": "No transcripts found"}
            t = transcripts[0]
            return {
                "ticker": ticker.upper(),
                "quarter": t.get("quarter"),
                "year": t.get("year"),
                "date": t.get("date"),
                "content": t.get("content", ""),
                "source": self.name,
            }
        except Exception as e:
            return {"error": str(e)}
