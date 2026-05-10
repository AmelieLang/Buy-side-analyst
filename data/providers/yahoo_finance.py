"""
Yahoo Finance Provider — free, no API key required.
Primary source for price data and basic fundamentals.
"""

from datetime import date
from typing import Optional

import yfinance as yf

from data.providers.base_provider import BaseFinancialProvider


class YahooFinanceProvider(BaseFinancialProvider):
    name = "yahoo_finance"

    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        t = yf.Ticker(ticker)
        info = t.info or {}
        hist = t.history(period=period)

        current_price = info.get("currentPrice") or info.get("regularMarketPrice")
        if hist is not None and not hist.empty and current_price is None:
            current_price = float(hist["Close"].iloc[-1])

        # Calculate returns
        def _pct_return(n_days: int) -> Optional[float]:
            if hist is None or len(hist) < n_days:
                return None
            start = float(hist["Close"].iloc[-n_days])
            end = float(hist["Close"].iloc[-1])
            return self._safe_round((end - start) / start * 100)

        return {
            "ticker": ticker.upper(),
            "price": self._safe_round(current_price),
            "currency": info.get("currency", "USD"),
            "change_1d_pct": self._safe_round(info.get("regularMarketChangePercent")),
            "change_1w_pct": _pct_return(5),
            "change_1m_pct": _pct_return(21),
            "change_1y_pct": _pct_return(252),
            "high_52w": self._safe_round(info.get("fiftyTwoWeekHigh")),
            "low_52w": self._safe_round(info.get("fiftyTwoWeekLow")),
            "volume": info.get("regularMarketVolume"),
            "avg_volume_30d": info.get("averageVolume30Day") or info.get("averageVolume"),
            "market_cap_m": self._safe_round((info.get("marketCap") or 0) / 1e6),
            "shares_outstanding_m": self._safe_round(
                (info.get("sharesOutstanding") or 0) / 1e6
            ),
            "as_of": date.today().isoformat(),
            "source": self.name,
        }

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        t = yf.Ticker(ticker)

        if period == "annual":
            income = t.financials          # columns = fiscal year dates
            balance = t.balance_sheet
            cashflow = t.cashflow
        else:
            income = t.quarterly_financials
            balance = t.quarterly_balance_sheet
            cashflow = t.quarterly_cashflow

        def _get(df, *keys):
            """Try multiple row-name aliases for robustness."""
            if df is None or df.empty:
                return {}
            for key in keys:
                if key in df.index:
                    return dict(df.loc[key])
            return {}

        revenue_row = _get(income, "Total Revenue", "Revenue")
        gross_row = _get(income, "Gross Profit")
        ebitda_row = _get(income, "EBITDA", "Normalized EBITDA")
        net_income_row = _get(income, "Net Income", "Net Income Common Stockholders")
        eps_row = _get(income, "Diluted EPS", "Basic EPS")
        fcf_row = _get(cashflow, "Free Cash Flow")
        capex_row = _get(cashflow, "Capital Expenditure")
        cash_row = _get(balance, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
        debt_row = _get(balance, "Total Debt", "Long Term Debt")
        shares_row = _get(income, "Diluted Average Shares")

        periods_data = []
        if income is not None and not income.empty:
            cols = list(income.columns)[:years]
            for col in cols:
                label = str(col.date()) if hasattr(col, "date") else str(col)[:10]
                rev = revenue_row.get(col)
                gp = gross_row.get(col)
                ebitda = ebitda_row.get(col)
                ni = net_income_row.get(col)

                row = {
                    "period_label": label,
                    "revenue_m": self._safe_round((rev or 0) / 1e6),
                    "gross_profit_m": self._safe_round((gp or 0) / 1e6),
                    "ebitda_m": self._safe_round((ebitda or 0) / 1e6) if ebitda else None,
                    "net_income_m": self._safe_round((ni or 0) / 1e6) if ni else None,
                    "eps_diluted": self._safe_round(eps_row.get(col)),
                    "fcf_m": self._safe_round((fcf_row.get(col) or 0) / 1e6) if fcf_row.get(col) else None,
                    "capex_m": self._safe_round(abs((capex_row.get(col) or 0)) / 1e6),
                    "cash_m": self._safe_round((cash_row.get(col) or 0) / 1e6),
                    "total_debt_m": self._safe_round((debt_row.get(col) or 0) / 1e6),
                    "shares_diluted_m": self._safe_round((shares_row.get(col) or 0) / 1e6),
                }

                # Derived margins
                if rev and rev != 0:
                    row["gross_margin_pct"] = self._safe_round((gp or 0) / rev * 100)
                    row["ebitda_margin_pct"] = self._safe_round((ebitda or 0) / rev * 100) if ebitda else None
                    row["net_margin_pct"] = self._safe_round((ni or 0) / rev * 100) if ni else None

                periods_data.append(row)

        # YoY revenue growth
        for i in range(1, len(periods_data)):
            curr = periods_data[i - 1].get("revenue_m") or 0
            prev = periods_data[i].get("revenue_m") or 0
            if prev and prev != 0:
                periods_data[i - 1]["revenue_growth_yoy_pct"] = self._safe_round(
                    (curr - prev) / abs(prev) * 100
                )

        return {
            "ticker": ticker.upper(),
            "period_type": period,
            "periods": periods_data,
            "source": self.name,
        }

    def get_news(self, ticker: str, limit: int = 10) -> dict:
        t = yf.Ticker(ticker)
        news = t.news or []
        items = []
        for item in news[:limit]:
            items.append({
                "title": item.get("title", ""),
                "publisher": item.get("publisher", ""),
                "published": item.get("providerPublishTime", ""),
                "url": item.get("link", ""),
                "summary": item.get("summary", ""),
            })
        return {"ticker": ticker.upper(), "news": items, "source": self.name}
