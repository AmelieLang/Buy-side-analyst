"""
DataProviderRegistry — auto-selects the best available provider per data type.
Reads priority order from configs/providers.yaml and falls back automatically.
"""

import yaml
from pathlib import Path
from typing import Optional

from data.providers.base_provider import BaseFinancialProvider
from data.providers.yahoo_finance import YahooFinanceProvider
from data.providers.fmp import FMPProvider
from data.providers.finnhub import FinnhubProvider
from data.providers.sec_edgar import SECEdgarProvider
from data.providers.capital_iq import CapitalIQProvider


_BASE = Path(__file__).parent.parent

# Maps provider name → class
PROVIDER_CLASSES: dict[str, type[BaseFinancialProvider]] = {
    "yahoo_finance": YahooFinanceProvider,
    "fmp": FMPProvider,
    "finnhub": FinnhubProvider,
    "sec_edgar": SECEdgarProvider,
    "capital_iq": CapitalIQProvider,
}


class DataProviderRegistry:
    """
    Manages instantiation and fallback across all data providers.

    Usage:
        registry = DataProviderRegistry()
        data = registry.get_price_data("RIVN")           # auto-selects best source
        data = registry.get_fundamentals("RIVN", "annual")
    """

    def __init__(self, config_path: Optional[Path] = None):
        config_path = config_path or (_BASE / "configs" / "providers.yaml")
        with open(config_path) as f:
            self.config = yaml.safe_load(f)

        # Instantiate all providers once
        self._instances: dict[str, BaseFinancialProvider] = {}
        for name, cls in PROVIDER_CLASSES.items():
            try:
                self._instances[name] = cls()
            except Exception as e:
                print(f"[Registry] Could not instantiate {name}: {e}")

    # ------------------------------------------------------------------
    # Public API — each method mirrors BaseFinancialProvider
    # ------------------------------------------------------------------

    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        return self._call("price_data", "get_price_data", ticker, period)

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        return self._call("fundamentals", "get_fundamentals", ticker, period, years)

    def get_estimates(self, ticker: str) -> dict:
        return self._call("estimates", "get_estimates", ticker)

    def get_news(self, ticker: str, limit: int = 10) -> dict:
        return self._call("news", "get_news", ticker, limit)

    def search_filings(self, ticker: str, form_type: str = "10-K", limit: int = 5) -> dict:
        return self._call("filings", "search_filings", ticker, form_type, limit)

    def get_transcript(self, ticker: str, quarter: Optional[str] = None) -> dict:
        return self._call("transcripts", "get_transcript", ticker, quarter)

    def list_available(self) -> dict:
        """Returns which providers are available (credentials present)."""
        return {
            name: inst.is_available()
            for name, inst in self._instances.items()
        }

    # ------------------------------------------------------------------
    # Internal fallback logic
    # ------------------------------------------------------------------

    def _call(self, data_type: str, method: str, *args) -> dict:
        """
        Try providers in priority order for the given data_type.
        Falls back on NotImplementedError or error dict result.
        """
        providers_config = self.config.get(data_type, [])
        errors = []

        for entry in sorted(providers_config, key=lambda x: x.get("priority", 99)):
            if not entry.get("enabled", True):
                continue

            provider_name = entry["provider"]
            provider = self._instances.get(provider_name)

            if not provider:
                continue

            if not provider.is_available():
                errors.append(f"{provider_name}: credentials not available")
                continue

            try:
                fn = getattr(provider, method)
                result = fn(*args)

                # If the provider returned an error dict, fall through
                if isinstance(result, dict) and "error" in result:
                    errors.append(f"{provider_name}: {result['error']}")
                    continue

                return result

            except NotImplementedError as e:
                errors.append(f"{provider_name}: {e}")
                continue
            except Exception as e:
                errors.append(f"{provider_name}: {e}")
                continue

        # All providers failed
        return {
            "error": f"All providers failed for {data_type}",
            "details": errors,
            "data_type": data_type,
        }
