"""
Marc MCP Server
Exposes Marc's tools to Claude Code and other MCP clients.

Run with: uv run python marc_mcp/marc_mcp_server.py

Then add to Claude Code's config (claude_desktop_config.json):
{
  "mcpServers": {
    "marc-analyst": {
      "command": "uv",
      "args": ["run", "python", "marc_mcp/marc_mcp_server.py"],
      "cwd": "C:\\Users\\Ameli\\OneDrive\\Desktop\\Marc\\marc-agent"
    }
  }
}
"""

import sys
import json
import asyncio
from pathlib import Path

# Project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp import types

from core.marc_agent import MarcAgent
from documents.retrieval import DocumentRetriever
from core.fev_engine import ReverseDCF

# --------------------------------------------------------------------------
# Server setup
# --------------------------------------------------------------------------

server = Server("marc-analyst")
_agent = None
_retriever = None


def _get_agent() -> MarcAgent:
    global _agent
    if _agent is None:
        _agent = MarcAgent()
    return _agent


def _get_retriever() -> DocumentRetriever:
    global _retriever
    if _retriever is None:
        _retriever = DocumentRetriever()
    return _retriever


# --------------------------------------------------------------------------
# Tool definitions
# --------------------------------------------------------------------------

@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="fev_analysis",
            description=(
                "Run Marc's full FEV (Fundamentals/Expectations/Valuation) analysis on a ticker. "
                "Marc will pull live data, apply his framework, and deliver a structured investment view "
                "with R/R ratio, bull/base/bear cases, variant view, and HHT gate assessment."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "Stock ticker, e.g. RIVN"},
                    "question": {
                        "type": "string",
                        "description": "Specific analytical question or leave blank for full pitch",
                        "default": "",
                    },
                    "current_price": {
                        "type": "number",
                        "description": "Override current price (optional, fetched live if omitted)",
                    },
                },
                "required": ["ticker"],
            },
        ),
        types.Tool(
            name="search_document_library",
            description=(
                "Search Marc's document library (uploaded 10-Ks, 8-Ks, earnings releases) "
                "for specific information. Returns the most relevant passages."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to search for"},
                    "ticker": {
                        "type": "string",
                        "description": "Filter to specific company (optional)",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of results to return",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
        ),
        types.Tool(
            name="get_live_data",
            description=(
                "Fetch real-time financial data for a ticker from the best available provider. "
                "Data types: price, fundamentals, estimates, news, filings."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string"},
                    "data_type": {
                        "type": "string",
                        "enum": ["price", "fundamentals", "estimates", "news", "filings"],
                        "description": "Type of data to fetch",
                    },
                },
                "required": ["ticker", "data_type"],
            },
        ),
        types.Tool(
            name="run_reverse_dcf",
            description=(
                "Calculate the revenue CAGR implied by the current stock price. "
                "Marc uses this to understand what the market is pricing in."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string"},
                    "current_price": {"type": "number"},
                    "shares_outstanding_m": {
                        "type": "number",
                        "description": "Shares outstanding in millions",
                    },
                    "net_debt_m": {
                        "type": "number",
                        "description": "Net debt in $M (negative = net cash)",
                    },
                    "base_revenue_m": {"type": "number", "description": "TTM revenue in $M"},
                    "base_ebitda_margin": {
                        "type": "number",
                        "description": "EBITDA margin as decimal (0.05 = 5%)",
                    },
                    "wacc": {"type": "number", "default": 0.10},
                },
                "required": [
                    "ticker",
                    "current_price",
                    "shares_outstanding_m",
                    "net_debt_m",
                    "base_revenue_m",
                    "base_ebitda_margin",
                ],
            },
        ),
        types.Tool(
            name="ingest_document",
            description=(
                "Ingest a PDF document (10-K, 8-K, earnings release) into Marc's document library. "
                "After ingestion, Marc can search and cite it in analysis."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Absolute path to the PDF file",
                    },
                    "ticker": {
                        "type": "string",
                        "description": "Stock ticker (auto-detected if not provided)",
                    },
                    "form_type": {
                        "type": "string",
                        "description": "Filing type: 10-K, 10-Q, 8-K, earnings (auto-detected if not provided)",
                    },
                },
                "required": ["file_path"],
            },
        ),
        types.Tool(
            name="list_library",
            description="List all documents currently in Marc's document library.",
            inputSchema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
    ]


# --------------------------------------------------------------------------
# Tool execution
# --------------------------------------------------------------------------

@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    try:
        result = await _dispatch(name, arguments)
        return [types.TextContent(type="text", text=json.dumps(result, indent=2))]
    except Exception as e:
        return [types.TextContent(type="text", text=json.dumps({"error": str(e)}))]


async def _dispatch(name: str, args: dict) -> dict:
    agent = _get_agent()
    retriever = _get_retriever()

    if name == "fev_analysis":
        ticker = args["ticker"].upper()
        question = args.get("question", "")
        price_str = f" Current price: ${args['current_price']}" if "current_price" in args else ""
        query = (
            question
            or f"Please deliver a full FEV stock pitch for {ticker}.{price_str}"
        )
        # Run sync in thread to avoid blocking
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, agent.analyze_sync, query, ticker
        )
        return {"analysis": result}

    elif name == "search_document_library":
        results = retriever.search(
            query=args["query"],
            ticker=args.get("ticker"),
            top_k=args.get("top_k", 5),
        )
        return {"results": results, "count": len(results)}

    elif name == "get_live_data":
        ticker = args["ticker"].upper()
        data_type = args["data_type"]
        if data_type == "price":
            return agent.providers.get_price_data(ticker)
        elif data_type == "fundamentals":
            return agent.providers.get_fundamentals(ticker)
        elif data_type == "estimates":
            return agent.providers.get_estimates(ticker)
        elif data_type == "news":
            return agent.providers.get_news(ticker)
        elif data_type == "filings":
            return agent.providers.search_filings(ticker)
        else:
            return {"error": f"Unknown data_type: {data_type}"}

    elif name == "run_reverse_dcf":
        rdcf = ReverseDCF(
            current_price=args["current_price"],
            shares_outstanding=args["shares_outstanding_m"],
            net_debt=args["net_debt_m"],
            base_revenue=args["base_revenue_m"],
            base_margin=args["base_ebitda_margin"],
            wacc=args.get("wacc", 0.10),
        )
        return rdcf.report()

    elif name == "ingest_document":
        result = retriever.add_document(
            file_path=args["file_path"],
            ticker=args.get("ticker"),
            form_type=args.get("form_type"),
        )
        return result

    elif name == "list_library":
        docs = retriever.list_documents()
        return {
            "documents": docs,
            "total_documents": len(docs),
            "total_chunks": retriever.chunk_count,
        }

    else:
        return {"error": f"Unknown tool: {name}"}


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
