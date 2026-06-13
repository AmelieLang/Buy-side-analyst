"""
MarcAgent — The main agent loop.
Wraps Claude API with Marc's SKILL.md, data providers, and document library.
"""

import os
import json
import asyncio
from pathlib import Path
from datetime import date
from typing import Optional, AsyncIterator

import anthropic
import yaml
from dotenv import load_dotenv

from core.hht_gate import HHTGate
from core.fev_engine import FEVAnalysis
from data.registry import DataProviderRegistry
from documents.retrieval import DocumentRetriever

# --------------------------------------------------------------------------
# Bootstrap
# --------------------------------------------------------------------------

_BASE = Path(__file__).parent.parent
# override=True ensures our key always wins over any empty/stale system env vars
load_dotenv(_BASE / "configs" / "api_keys.env", override=True)


def _load_skill() -> str:
    skill_path = _BASE / "core" / "skill.md"
    return skill_path.read_text(encoding="utf-8")


def _load_settings() -> dict:
    with open(_BASE / "configs" / "marc_settings.yaml") as f:
        return yaml.safe_load(f)


# --------------------------------------------------------------------------
# Agent
# --------------------------------------------------------------------------

class MarcAgent:
    """
    Single-agent tool_use loop powering Marc.

    Design principles:
    - Marc reasons with Claude Opus using his full SKILL.md as system prompt.
    - All financial data flows through the provider registry (best-source auto-selection).
    - Documents are retrieved via vector search, not brute-force context stuffing.
    - HHT Gate calibrates response depth based on evidence available.
    """

    MAX_TOOL_ROUNDS = 20  # Safety cap on recursive tool calls

    def __init__(self):
        self.settings = _load_settings()
        # AsyncAnthropic is the correct client for async Chainlit apps.
        # Using the sync Anthropic client inside run_in_executor loses auth context in SDK 0.90+
        self.client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        # Keep a sync client for MCP / analyze_sync callers
        self.sync_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        self.skill = _load_skill()
        self.providers = DataProviderRegistry()
        self.retriever = DocumentRetriever()
        self.hht = HHTGate()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def analyze(
        self,
        query: str,
        ticker: Optional[str] = None,
        stream: bool = True,
    ) -> AsyncIterator[str]:
        """
        Main entry point. Yields response chunks (for Chainlit streaming).
        """
        today = date.today().isoformat()

        # 1. Retrieve relevant documents
        doc_context = ""
        if ticker:
            docs = self.retriever.search(query, ticker=ticker, top_k=6)
            if docs:
                doc_context = self._format_doc_context(docs)

        # 2. Assess HHT gate
        evidence = [doc["text"][:100] for doc in (docs if ticker else [])]
        gate = self.hht.assess(query, evidence_items=evidence)
        gate_header = self.hht.format_gate_header(gate)

        # 3. Build tool list
        tools = self._build_tools()

        # 4. Build initial messages
        system_prompt = self._build_system_prompt(today, doc_context)
        messages = [{"role": "user", "content": f"{gate_header}\n\n{query}"}]

        # 5. Agentic tool loop — uses AsyncAnthropic so we can await directly.
        accumulated = ""
        loop = asyncio.get_event_loop()

        for _round in range(self.MAX_TOOL_ROUNDS):
            # --- Model tiering (Change 2): pick model by HHT gate level ---
            # `gate` is already computed near the top of analyze(); reuse it.
            agent_cfg = self.settings["agent"]
            tiers = agent_cfg.get("model_tiers") or {}
            chosen_model = tiers.get(gate.level.value, agent_cfg.get("model"))

            create_kwargs: dict = dict(
                model=chosen_model,
                # --- Prompt caching (Change 1 + 3) ---
                # system is already a list of blocks from _build_system_prompt:
                #   block 0: static skill (cache_control=ephemeral) — cached across queries
                #   block 1: dynamic header + doc_context — re-processed each query
                system=system_prompt,
                messages=messages,
                tools=tools,
                max_tokens=agent_cfg["max_tokens"],
            )
            if agent_cfg.get("extended_thinking"):
                create_kwargs["thinking"] = {"type": "adaptive"}

            # Await the async client — proper async, no thread executor needed
            response = await self.client.messages.create(**create_kwargs)

            # Stream text blocks as they arrive
            for block in response.content:
                if hasattr(block, "text") and block.text:
                    accumulated += block.text
                    yield block.text

            # Done if no tool calls requested
            if response.stop_reason != "tool_use":
                break

            # Yield a brief status so the UI shows progress between rounds
            tool_names = [b.name for b in response.content if b.type == "tool_use"]
            if tool_names:
                yield f"\n\n*⏳ Fetching: {', '.join(tool_names)}…*\n\n"

            # Execute tool calls — network I/O runs in thread pool so event loop stays free
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = await loop.run_in_executor(
                        None, self._execute_tool, block.name, block.input
                    )
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result),
                    })

            # Append to conversation
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": tool_results})

    def analyze_sync(self, query: str, ticker: Optional[str] = None) -> str:
        """Synchronous wrapper for non-streaming contexts (MCP server)."""
        import asyncio

        async def _collect():
            chunks = []
            async for chunk in self.analyze(query, ticker=ticker, stream=False):
                chunks.append(chunk)
            return "".join(chunks)

        return asyncio.run(_collect())

    # ------------------------------------------------------------------
    # System prompt
    # ------------------------------------------------------------------

    def _build_system_prompt(self, today: str, doc_context: str) -> list[dict]:
        # Block 0: static skill — identical across ALL queries, so cache_control
        # keeps it in the prompt cache between queries (not just within a query loop).
        static_block: dict = {
            "type": "text",
            "text": f"You are Marc, a buy-side multi-asset fund manager.\n\n{self.skill}",
            "cache_control": {"type": "ephemeral"},
        }

        # Block 1: dynamic header (date changes daily) + optional retrieved docs.
        dynamic_text = f"Today's date: {today}"
        if doc_context:
            dynamic_text += f"""

---
## DOCUMENT LIBRARY — RETRIEVED CONTEXT

{doc_context}
---
Use the above documents as primary sources. Cite them explicitly."""
        dynamic_block: dict = {"type": "text", "text": dynamic_text}

        return [static_block, dynamic_block]

    # ------------------------------------------------------------------
    # Tool definitions
    # ------------------------------------------------------------------

    def _build_tools(self) -> list[dict]:
        return [
            {
                "name": "get_price_data",
                "description": "Get current price, 52w range, volume, and recent returns for a ticker.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string", "description": "Stock ticker, e.g. RIVN"},
                        "period": {"type": "string", "description": "1d, 5d, 1mo, 3mo, 1y, 2y", "default": "1y"},
                    },
                    "required": ["ticker"],
                },
            },
            {
                "name": "get_fundamentals",
                "description": "Get income statement, balance sheet, cash flow — revenue, margins, FCF, debt.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                        "period": {"type": "string", "description": "annual or quarterly", "default": "annual"},
                        "years": {"type": "integer", "description": "Number of periods", "default": 4},
                    },
                    "required": ["ticker"],
                },
            },
            {
                "name": "get_estimates",
                "description": "Get Wall Street consensus estimates — revenue, EPS, price targets, ratings.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                    },
                    "required": ["ticker"],
                },
            },
            {
                "name": "get_news",
                "description": "Get recent news headlines and sentiment for a ticker.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                        "limit": {"type": "integer", "default": 10},
                    },
                    "required": ["ticker"],
                },
            },
            {
                "name": "search_sec_filings",
                "description": "Search SEC EDGAR for filings (10-K, 10-Q, 8-K) for a ticker.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                        "form_type": {"type": "string", "description": "10-K, 10-Q, 8-K, etc.", "default": "10-K"},
                        "limit": {"type": "integer", "default": 5},
                    },
                    "required": ["ticker"],
                },
            },
            {
                "name": "run_reverse_dcf",
                "description": "Calculate the revenue CAGR implied by the current stock price.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                        "current_price": {"type": "number"},
                        "shares_outstanding_m": {"type": "number", "description": "Shares in millions"},
                        "net_debt_m": {"type": "number", "description": "Net debt in $M (neg = net cash)"},
                        "base_revenue_m": {"type": "number", "description": "TTM revenue in $M"},
                        "base_ebitda_margin": {"type": "number", "description": "EBITDA margin 0-1"},
                        "wacc": {"type": "number", "default": 0.10},
                    },
                    "required": ["ticker", "current_price", "shares_outstanding_m",
                                 "net_debt_m", "base_revenue_m", "base_ebitda_margin"],
                },
            },
            {
                "name": "search_document_library",
                "description": "Search uploaded 10-Ks, 8-Ks, and other documents for specific information.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "ticker": {"type": "string", "description": "Optional: filter to specific company"},
                        "top_k": {"type": "integer", "default": 5},
                    },
                    "required": ["query"],
                },
            },
        ]

    # ------------------------------------------------------------------
    # Tool execution dispatch
    # ------------------------------------------------------------------

    def _execute_tool(self, name: str, inputs: dict) -> dict:
        try:
            if name == "get_price_data":
                return self.providers.get_price_data(
                    inputs["ticker"], inputs.get("period", "1y")
                )
            elif name == "get_fundamentals":
                return self.providers.get_fundamentals(
                    inputs["ticker"],
                    period=inputs.get("period", "annual"),
                    years=inputs.get("years", 4),
                )
            elif name == "get_estimates":
                return self.providers.get_estimates(inputs["ticker"])
            elif name == "get_news":
                return self.providers.get_news(
                    inputs["ticker"], limit=inputs.get("limit", 10)
                )
            elif name == "search_sec_filings":
                return self.providers.search_filings(
                    inputs["ticker"],
                    form_type=inputs.get("form_type", "10-K"),
                    limit=inputs.get("limit", 5),
                )
            elif name == "run_reverse_dcf":
                from core.fev_engine import ReverseDCF
                rdcf = ReverseDCF(
                    current_price=inputs["current_price"],
                    shares_outstanding=inputs["shares_outstanding_m"],
                    net_debt=inputs["net_debt_m"],
                    base_revenue=inputs["base_revenue_m"],
                    base_margin=inputs["base_ebitda_margin"],
                    wacc=inputs.get("wacc", 0.10),
                )
                return rdcf.report()
            elif name == "search_document_library":
                docs = self.retriever.search(
                    inputs["query"],
                    ticker=inputs.get("ticker"),
                    top_k=inputs.get("top_k", 5),
                )
                return {"results": docs}
            else:
                return {"error": f"Unknown tool: {name}"}
        except Exception as e:
            return {"error": str(e), "tool": name}

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_doc_context(docs: list[dict]) -> str:
        parts = []
        for i, doc in enumerate(docs, 1):
            source = doc.get("source", "Unknown")
            text = doc.get("text", "")
            parts.append(f"[{i}] **{source}**\n{text}")
        return "\n\n".join(parts)
