"""
SEC EDGAR Provider — public API, no key required.
Fetches filing metadata and links. Full text extraction
happens in documents/ingestion.py after the user downloads.
"""

import os
import time
import requests
from typing import Optional

from data.providers.base_provider import BaseFinancialProvider


class SECEdgarProvider(BaseFinancialProvider):
    name = "sec_edgar"

    BASE_URL = "https://efts.sec.gov/LATEST/search-index"
    SUBMISSIONS_URL = "https://data.sec.gov/submissions"
    COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts"

    def __init__(self):
        self.user_agent = os.environ.get(
            "SEC_EDGAR_USER_AGENT", "Marc-Agent/1.0 user@example.com"
        )
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": self.user_agent})

    # Required by base class but not primary use case for SEC
    def get_price_data(self, ticker: str, period: str = "1y") -> dict:
        raise NotImplementedError("SEC EDGAR does not provide price data")

    def get_fundamentals(self, ticker: str, period: str = "annual", years: int = 4) -> dict:
        """Pull structured XBRL financials from SEC company facts."""
        cik = self._resolve_cik(ticker)
        if not cik:
            return {"error": f"Could not resolve CIK for {ticker}"}

        url = f"{self.COMPANY_FACTS_URL}/CIK{cik}.json"
        try:
            resp = self._get(url)
            facts = resp.json()
        except Exception as e:
            return {"error": str(e)}

        us_gaap = facts.get("facts", {}).get("us-gaap", {})

        def _extract(concept: str, unit: str = "USD") -> list[dict]:
            data = us_gaap.get(concept, {}).get("units", {}).get(unit, [])
            # Filter to 10-K only (annual), sort by end date descending
            annual = [d for d in data if d.get("form") == "10-K"]
            annual.sort(key=lambda x: x.get("end", ""), reverse=True)
            return annual[:years]

        revenues = _extract("Revenues") or _extract("RevenueFromContractWithCustomerExcludingAssessedTax")
        net_incomes = _extract("NetIncomeLoss")
        eps_diluted = _extract("EarningsPerShareDiluted", unit="USD/shares")

        periods = []
        for i, rev in enumerate(revenues):
            row = {
                "period_label": rev.get("end", "")[:7],
                "revenue_m": self._safe_round((rev.get("val") or 0) / 1e6),
                "filed": rev.get("filed", ""),
                "accn": rev.get("accn", ""),
            }
            if i < len(net_incomes):
                row["net_income_m"] = self._safe_round(
                    (net_incomes[i].get("val") or 0) / 1e6
                )
            if i < len(eps_diluted):
                row["eps_diluted"] = self._safe_round(eps_diluted[i].get("val"))
            periods.append(row)

        return {"ticker": ticker.upper(), "period_type": period, "periods": periods, "source": self.name}

    def search_filings(self, ticker: str, form_type: str = "10-K", limit: int = 5) -> dict:
        """Search SEC EDGAR full-text search for filings."""
        cik = self._resolve_cik(ticker)
        if not cik:
            return {"error": f"Cannot resolve CIK for {ticker}"}

        url = f"{self.SUBMISSIONS_URL}/CIK{cik}.json"
        try:
            data = self._get(url).json()
        except Exception as e:
            return {"error": str(e)}

        recent = data.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        dates = recent.get("filingDate", [])
        accns = recent.get("accessionNumber", [])
        descriptions = recent.get("primaryDocument", [])

        filings = []
        for form, filed, accn, doc in zip(forms, dates, accns, descriptions):
            if form_type.upper() in form.upper():
                clean_accn = accn.replace("-", "")
                url_filing = (
                    f"https://www.sec.gov/Archives/edgar/data/{cik.lstrip('0')}/"
                    f"{clean_accn}/{doc}"
                )
                filings.append({
                    "form": form,
                    "filed": filed,
                    "accession": accn,
                    "document": doc,
                    "url": url_filing,
                })
                if len(filings) >= limit:
                    break

        return {
            "ticker": ticker.upper(),
            "cik": cik,
            "form_type": form_type,
            "filings": filings,
            "source": self.name,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_cik(self, ticker: str) -> Optional[str]:
        """Map ticker → zero-padded 10-digit CIK."""
        try:
            resp = self._get(
                "https://efts.sec.gov/LATEST/search-index?q=%22"
                + ticker.upper()
                + "%22&dateRange=custom&startdt=2020-01-01&forms=10-K"
            )
            # Try company tickers JSON
            tickers_resp = self._get(
                "https://www.sec.gov/files/company_tickers.json"
            )
            tickers_data = tickers_resp.json()
            for entry in tickers_data.values():
                if entry.get("ticker", "").upper() == ticker.upper():
                    cik = str(entry["cik_str"]).zfill(10)
                    return cik
        except Exception:
            pass
        return None

    def _get(self, url: str) -> requests.Response:
        time.sleep(0.1)  # Respect SEC rate limits
        resp = self.session.get(url, timeout=15)
        resp.raise_for_status()
        return resp
