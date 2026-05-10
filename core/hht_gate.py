"""
HHT Gate — Hunch → Hypothesis → Thesis
Time-gated conviction system from Marc's SKILL.md.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional


class GateLevel(str, Enum):
    HUNCH = "Hunch"
    HYPOTHESIS = "Hypothesis"
    THESIS = "Thesis"


# Time thresholds from Marc's cognitive OS
GATE_HOURS = {
    GateLevel.HUNCH: 3,
    GateLevel.HYPOTHESIS: 12,
    GateLevel.THESIS: 65,
}


@dataclass
class GateAssessment:
    level: GateLevel
    hours_required: int
    created_at: datetime = field(default_factory=datetime.now)
    evidence_count: int = 0
    checklist: list[str] = field(default_factory=list)
    can_express: bool = False
    blocking_reason: Optional[str] = None

    @property
    def maturation_deadline(self) -> datetime:
        return self.created_at + timedelta(hours=self.hours_required)

    @property
    def hours_remaining(self) -> float:
        delta = self.maturation_deadline - datetime.now()
        return max(0.0, delta.total_seconds() / 3600)

    def to_dict(self) -> dict:
        return {
            "level": self.level.value,
            "hours_required": self.hours_required,
            "hours_remaining": round(self.hours_remaining, 1),
            "evidence_count": self.evidence_count,
            "can_express": self.can_express,
            "blocking_reason": self.blocking_reason,
            "checklist": self.checklist,
        }


class HHTGate:
    """
    Evaluates a query/analysis request against Marc's HHT framework.

    Marc's rule: ideas move through Hunch → Hypothesis → Thesis only
    as evidence accumulates and time passes. This prevents premature
    conviction and Thesis Creep.
    """

    # Minimum evidence items required per level
    EVIDENCE_THRESHOLDS = {
        GateLevel.HUNCH: 1,
        GateLevel.HYPOTHESIS: 3,
        GateLevel.THESIS: 6,
    }

    # Checklist items required before expressing at each level
    CHECKLISTS = {
        GateLevel.HUNCH: [
            "Initial price/fundamental anomaly identified",
            "Not obviously explained by known news",
        ],
        GateLevel.HYPOTHESIS: [
            "FEV framework: Fundamentals directionally assessed",
            "FEV framework: Expectations anchor identified (consensus estimate)",
            "R/R ratio estimated (bull/bear price targets)",
            "Alpha bucket identified (which of Marc's 9 long buckets applies)",
        ],
        GateLevel.THESIS: [
            "FEV: Full fundamentals analysis complete",
            "FEV: Expectations delta quantified vs consensus",
            "FEV: Valuation — reverse DCF + scenario analysis",
            "R/R >= 2.0x confirmed at current price",
            "Catalyst identified with time horizon",
            "Variant view articulated (what does the market not see?)",
            "Position sizing relative to conviction",
            "Hard stop / invalidation condition defined",
        ],
    }

    def assess(self, query: str, evidence_items: list[str] = None) -> GateAssessment:
        """
        Assess what gate level a given analysis query warrants.
        Returns a GateAssessment that the agent uses to calibrate
        its response depth.
        """
        evidence = evidence_items or []
        evidence_count = len(evidence)

        # Determine appropriate gate level from evidence count
        if evidence_count >= self.EVIDENCE_THRESHOLDS[GateLevel.THESIS]:
            level = GateLevel.THESIS
        elif evidence_count >= self.EVIDENCE_THRESHOLDS[GateLevel.HYPOTHESIS]:
            level = GateLevel.HYPOTHESIS
        else:
            level = GateLevel.HUNCH

        hours_required = GATE_HOURS[level]
        checklist = self.CHECKLISTS[level]

        assessment = GateAssessment(
            level=level,
            hours_required=hours_required,
            evidence_count=evidence_count,
            checklist=checklist,
        )

        # Gate: can we express a full thesis?
        if level == GateLevel.THESIS:
            assessment.can_express = True
        elif level == GateLevel.HYPOTHESIS:
            assessment.can_express = True
            assessment.blocking_reason = (
                "Hypothesis level — directional view OK, "
                "full thesis requires more evidence and 65h maturation."
            )
        else:
            assessment.can_express = True
            assessment.blocking_reason = (
                "Hunch level — initial observation only. "
                "Marc will flag uncertainty prominently."
            )

        return assessment

    def format_gate_header(self, assessment: GateAssessment) -> str:
        """Returns the gate-level header Marc prepends to analysis output."""
        icons = {
            GateLevel.HUNCH: "🔍",
            GateLevel.HYPOTHESIS: "🧪",
            GateLevel.THESIS: "📋",
        }
        icon = icons[assessment.level]
        header = f"{icon} **[{assessment.level.value.upper()} LEVEL]**"
        if assessment.blocking_reason:
            header += f"\n> ⚠️ {assessment.blocking_reason}"
        return header
