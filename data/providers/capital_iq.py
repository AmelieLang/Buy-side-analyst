"""
Capital IQ Provider — stub for enterprise users.
Requires S&P Global Capital IQ subscription.

To activate:
1. Set CAPITAL_IQ_USERNAME and CAPITAL_IQ_PASSWORD in api_keys.env
2. Install: uv add requests-html
3. Implement _authenticate() using Capital IQ's API or web scraping approach
4. Flip enabled: true for relevant data types in configs/providers.yaml
"""

import os
from data.providers.base_provider import BaseFinancialProvider


class CapitalIQProvider(BaseFinancialProvider):
    name = "capital_iq"

    def __init__(self):
        self.username = os.environ.get("CAPITAL_IQ_USERNAME", "")
        self.password = os.environ.get("CAPITAL_IQ_PASSWORD", "")
        self._session = None

    def _check_credentials(self):
        if not self.username or not self.password:
            raise ValueError("CAPITAL_IQ_USERNAME and CAPITAL_IQ_PASSWORD not set")

    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        self._check_credentials()
        # TODO: Implement via Capital IQ API or scraper
        raise NotImplementedError(
            "Capital IQ price data not yet implemented. "
            "Use yahoo_finance or fmp as primary for price data."
        )

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        self._check_credentials()
        # TODO: Capital IQ has richer segment-level data than free providers
        # Implement here once credentials are available
        raise NotImplementedError(
            "Capital IQ fundamentals not yet implemented. "
            "Capital IQ supports segment-level revenue, adjusted EBITDA, "
            "and 10+ years of clean historical data."
        )

    def get_estimates(self, ticker: str) -> dict:
        self._check_credentials()
        # Capital IQ estimates are the most comprehensive: full model consensus
        raise NotImplementedError("Capital IQ estimates not yet implemented.")

    def get_transcript(self, ticker: str, quarter: str = None) -> dict:
        self._check_credentials()
        raise NotImplementedError("Capital IQ transcripts not yet implemented.")

    # ------------------------------------------------------------------
    # Implementation guide
    # ------------------------------------------------------------------
    # Capital IQ does not have a formal public API.
    # Options:
    # 1. Capital IQ Excel Plugin (Windows only) — COM automation via pywin32
    # 2. Capital IQ Pro Webclient — session-based requests
    # 3. S&P Global Market Intelligence API (enterprise tier)
    #
    # Once you have API access, implement _authenticate() and
    # _query(mnemonic, identifiers) following S&P's API spec.
    # ------------------------------------------------------------------
