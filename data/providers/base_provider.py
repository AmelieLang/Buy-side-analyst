"""
BaseFinancialProvider — Abstract interface all data sources must implement.
Any new provider (Bloomberg, Refinitiv, etc.) just inherits this and fills
in the methods. The registry handles priority/fallback automatically.
"""

from abc import ABC, abstractmethod
from typing import Optional


class BaseFinancialProvider(ABC):
    """
    All financial data providers implement this interface.
    Methods return dicts so Claude can consume them directly as tool results.
    Raise NotImplementedError for data types a provider doesn't support —
    the registry will fall through to the next provider.
    """

    name: str = "base"

    # ------------------------------------------------------------------
    # Required: subclasses must implement these
    # ------------------------------------------------------------------

    @abstractmethod
    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        """
        Current price, returns, volume, 52w high/low.
        Expected keys: price, change_1d_pct, change_1w_pct, change_1m_pct,
                       change_1y_pct, high_52w, low_52w, volume, avg_volume_30d,
                       market_cap_m, ticker, currency, as_of
        """
        ...

    @abstractmethod
    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        """
        Income statement, balance sheet, cash flow.
        Expected keys: ticker, periods (list of dicts with revenue, gross_profit,
                       ebitda, net_income, eps, fcf, capex, cash, total_debt,
                       shares_diluted, revenue_growth_yoy, gross_margin,
                       ebitda_margin, net_margin, period_label)
        """
        ...

    # ------------------------------------------------------------------
    # Optional: override if provider supports it
    # ------------------------------------------------------------------

    def get_estimates(self, ticker: str) -> dict:
        raise NotImplementedError(f"{self.name} does not support estimates")

    def get_news(self, ticker: str, limit: int = 10) -> dict:
        raise NotImplementedError(f"{self.name} does not support news")

    def search_filings(self, ticker: str, form_type: str = "10-K", limit: int = 5) -> dict:
        raise NotImplementedError(f"{self.name} does not support SEC filings")

    def get_transcript(self, ticker: str, quarter: Optional[str] = None) -> dict:
        raise NotImplementedError(f"{self.name} does not support transcripts")

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Returns True if provider has valid credentials and can respond."""
        try:
            self._check_credentials()
            return True
        except Exception:
            return False

    def _check_credentials(self) -> None:
        """Override in subclass to validate API key exists."""
        pass

    @staticmethod
    def _safe_round(value, decimals: int = 2):
        try:
            return round(float(value), decimals)
        except (TypeError, ValueError):
            return None
