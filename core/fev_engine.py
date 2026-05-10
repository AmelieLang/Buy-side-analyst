"""
FEV Engine — Fundamentals / Expectations / Valuation
The analytical core of Marc's framework.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class FundamentalsSnapshot:
    ticker: str
    revenue_growth_yoy: Optional[float] = None       # %
    gross_margin: Optional[float] = None              # %
    ebitda_margin: Optional[float] = None             # %
    fcf_yield: Optional[float] = None                 # %
    roic: Optional[float] = None                      # %
    net_debt_ebitda: Optional[float] = None
    revenue_ttm: Optional[float] = None               # $M
    ebitda_ttm: Optional[float] = None                # $M
    fcf_ttm: Optional[float] = None                   # $M
    capex_intensity: Optional[float] = None           # CapEx / Revenue %

    # Qualitative
    moat_rating: Optional[str] = None                 # Wide / Narrow / None
    management_quality: Optional[str] = None          # Strong / Adequate / Weak
    capital_allocation_score: Optional[str] = None    # Excellent / Good / Poor

    notes: list[str] = field(default_factory=list)


@dataclass
class ExpectationsSnapshot:
    ticker: str
    consensus_revenue_growth_nfy: Optional[float] = None   # % next fiscal year
    consensus_eps_nfy: Optional[float] = None
    consensus_price_target: Optional[float] = None
    consensus_rating: Optional[str] = None                 # Buy/Hold/Sell
    buy_pct: Optional[float] = None
    hold_pct: Optional[float] = None
    sell_pct: Optional[float] = None

    # Marc's expectations delta
    marc_vs_consensus_revenue: Optional[float] = None      # Marc - consensus, %pts
    marc_vs_consensus_margin: Optional[float] = None       # %pts
    expectations_bar: Optional[str] = None                 # High / Moderate / Low / Bombed-out

    notes: list[str] = field(default_factory=list)


@dataclass
class ValuationSnapshot:
    ticker: str
    current_price: float
    market_cap: Optional[float] = None               # $M
    enterprise_value: Optional[float] = None         # $M

    # Multiples
    ev_ebitda_ntm: Optional[float] = None
    pe_ntm: Optional[float] = None
    ps_ntm: Optional[float] = None
    fcf_yield_ntm: Optional[float] = None

    # Reverse DCF
    implied_revenue_cagr_5y: Optional[float] = None  # % implied at current price
    wacc: Optional[float] = None
    terminal_growth_rate: Optional[float] = None

    # Marc's scenario analysis
    bull_price: Optional[float] = None
    base_price: Optional[float] = None
    bear_price: Optional[float] = None
    bull_probability: Optional[float] = None         # 0-1
    base_probability: Optional[float] = None
    bear_probability: Optional[float] = None

    notes: list[str] = field(default_factory=list)

    @property
    def rr_ratio(self) -> Optional[float]:
        """Reward/Risk ratio — Marc's key decision gate."""
        if self.bull_price and self.bear_price and self.current_price:
            upside = self.bull_price - self.current_price
            downside = self.current_price - self.bear_price
            if downside > 0:
                return round(upside / downside, 2)
        return None

    @property
    def expected_value(self) -> Optional[float]:
        """Probability-weighted expected price."""
        if all([
            self.bull_price, self.base_price, self.bear_price,
            self.bull_probability, self.base_probability, self.bear_probability,
        ]):
            return round(
                self.bull_price * self.bull_probability
                + self.base_price * self.base_probability
                + self.bear_price * self.bear_probability,
                2,
            )
        return None

    @property
    def rr_signal(self) -> str:
        rr = self.rr_ratio
        if rr is None:
            return "N/A"
        if rr >= 3.0:
            return "STRONG BUY"
        if rr >= 2.0:
            return "BUY"
        if rr >= 1.0:
            return "WATCH"
        return "AVOID"


@dataclass
class FEVAnalysis:
    ticker: str
    date: str
    gate_level: str                                  # Hunch / Hypothesis / Thesis
    alpha_bucket: Optional[str] = None
    fundamentals: Optional[FundamentalsSnapshot] = None
    expectations: Optional[ExpectationsSnapshot] = None
    valuation: Optional[ValuationSnapshot] = None
    variant_view: Optional[str] = None              # What does the market miss?
    catalyst: Optional[str] = None
    invalidation: Optional[str] = None              # When is the thesis wrong?
    raw_response: Optional[str] = None              # Full Marc narrative

    def summary(self) -> dict:
        """Compact summary for logging / display."""
        return {
            "ticker": self.ticker,
            "date": self.date,
            "gate": self.gate_level,
            "alpha_bucket": self.alpha_bucket,
            "rr_ratio": self.valuation.rr_ratio if self.valuation else None,
            "rr_signal": self.valuation.rr_signal if self.valuation else "N/A",
            "bull": self.valuation.bull_price if self.valuation else None,
            "base": self.valuation.base_price if self.valuation else None,
            "bear": self.valuation.bear_price if self.valuation else None,
            "ev": self.valuation.expected_value if self.valuation else None,
            "variant_view": self.variant_view,
            "catalyst": self.catalyst,
            "invalidation": self.invalidation,
        }

    @classmethod
    def from_response(cls, ticker: str, date: str, raw_response: str) -> "FEVAnalysis":
        """Minimal constructor used when the full narrative is Marc's output."""
        return cls(
            ticker=ticker,
            date=date,
            gate_level="Thesis",
            raw_response=raw_response,
        )


class ReverseDCF:
    """
    Given a stock price, solve for the implied revenue CAGR the market
    is pricing in. Marc uses this to understand the expectations bar.
    """

    def __init__(
        self,
        current_price: float,
        shares_outstanding: float,      # millions
        net_debt: float,                # $M (negative = net cash)
        base_revenue: float,            # $M TTM
        base_margin: float,             # EBITDA margin % (0-1)
        wacc: float = 0.10,
        terminal_growth: float = 0.025,
        ev_terminal_multiple: float = 12.0,
        forecast_years: int = 5,
    ):
        self.price = current_price
        self.shares = shares_outstanding
        self.net_debt = net_debt
        self.base_revenue = base_revenue
        self.base_margin = base_margin
        self.wacc = wacc
        self.terminal_growth = terminal_growth
        self.ev_terminal_multiple = ev_terminal_multiple
        self.forecast_years = forecast_years

    @property
    def implied_ev(self) -> float:
        return self.price * self.shares + self.net_debt

    def dcf_value(self, revenue_cagr: float) -> float:
        """DCF equity value given a revenue growth assumption."""
        cash_flows = []
        revenue = self.base_revenue
        for year in range(1, self.forecast_years + 1):
            revenue *= 1 + revenue_cagr
            ebitda = revenue * self.base_margin
            # Simple: assume EBITDA ≈ FCF for this estimate
            pv = ebitda / (1 + self.wacc) ** year
            cash_flows.append(pv)

        terminal_rev = self.base_revenue * (1 + revenue_cagr) ** self.forecast_years
        terminal_ebitda = terminal_rev * self.base_margin
        terminal_value = (
            terminal_ebitda * self.ev_terminal_multiple / (1 + self.wacc) ** self.forecast_years
        )

        return sum(cash_flows) + terminal_value

    def solve_implied_cagr(self, tolerance: float = 0.001) -> float:
        """Binary search for the revenue CAGR that equates DCF to implied EV."""
        target = self.implied_ev
        lo, hi = -0.20, 1.00

        for _ in range(50):
            mid = (lo + hi) / 2
            val = self.dcf_value(mid)
            if abs(val - target) < tolerance * target:
                return round(mid, 4)
            if val < target:
                lo = mid
            else:
                hi = mid

        return round((lo + hi) / 2, 4)

    def report(self) -> dict:
        cagr = self.solve_implied_cagr()
        return {
            "current_price": self.price,
            "implied_ev_m": round(self.implied_ev, 0),
            "implied_revenue_cagr_5y_pct": round(cagr * 100, 1),
            "wacc_pct": round(self.wacc * 100, 1),
            "terminal_growth_pct": round(self.terminal_growth * 100, 1),
            "interpretation": (
                f"The market is pricing in {round(cagr * 100, 1)}% revenue CAGR "
                f"over {self.forecast_years} years at {self.price:.2f}/share."
            ),
        }
