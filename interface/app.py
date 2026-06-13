"""
Marc Agent — Chainlit Web Interface
Run with: uv run chainlit run interface/app.py --port 8000

Features:
- Chat with Marc using full SKILL.md as cognitive OS
- Drag & drop 10-Ks, 8-Ks, earnings releases — auto-ingested
- Live financial data via provider registry
- FEV analysis, HHT gate, reverse DCF — all accessible via chat
- Streaming responses
"""

import sys
import re
import asyncio
from datetime import datetime
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

import chainlit as cl
from chainlit.types import ThreadDict

from core.marc_agent import MarcAgent
from documents.retrieval import DocumentRetriever


# --------------------------------------------------------------------------
# App lifecycle
# --------------------------------------------------------------------------

@cl.on_chat_start
async def on_chat_start():
    """Initialize Marc agent for this session."""
    agent = MarcAgent()
    retriever = DocumentRetriever()

    cl.user_session.set("agent", agent)
    cl.user_session.set("retriever", retriever)

    # Welcome message
    doc_count = retriever.chunk_count
    doc_status = (
        f"📚 {len(retriever.list_documents())} documents in library ({doc_count} chunks)"
        if doc_count > 0
        else "📭 Document library empty — drop a 10-K to get started"
    )

    provider_status = agent.providers.list_available()
    active_providers = [k for k, v in provider_status.items() if v]

    await cl.Message(
        content=f"""## Marc — Multi-Asset Analyst Agent

I'm Marc, a buy-side multi-asset fund manager running on Claude Opus.

**Framework**: FEV (Fundamentals / Expectations / Valuation)
**Gate system**: Hunch → Hypothesis → Thesis
**Data providers**: {", ".join(active_providers) if active_providers else "Yahoo Finance (free)"}
{doc_status}

---

**What you can do:**
- Drop a **10-K, 8-K, or earnings release** (PDF) — I'll ingest it and use it in analysis
- Ask me to **analyze a stock**: *"Analyze RIVN — full FEV pitch"*
- Run a **reverse DCF**: *"What growth is RIVN pricing in at $15?"*
- **Compare expectations**: *"What does the Street miss on RIVN margins?"*
- Ask about **uploaded documents**: *"What did Rivian say about R2 gross margin?"*

---
*Type your question or drop a file to begin.*
""",
    ).send()


@cl.on_message
async def on_message(message: cl.Message):
    """Handle incoming messages — with or without file attachments."""
    agent: MarcAgent = cl.user_session.get("agent")
    retriever: DocumentRetriever = cl.user_session.get("retriever")

    # --- Handle file uploads ---
    if message.elements:
        await _handle_uploads(message.elements, retriever)

    # --- Skip if message is just a file drop with no text ---
    if not message.content.strip() and message.elements:
        return

    # --- Extract ticker from message if present ---
    ticker = _extract_ticker(message.content)

    # --- Stream Marc's response ---
    response_msg = cl.Message(content="")
    await response_msg.send()

    full_response = ""
    try:
        async for chunk in agent.analyze(
            query=message.content,
            ticker=ticker,
            stream=True,
        ):
            full_response += chunk
            await response_msg.stream_token(chunk)

        await response_msg.update()

        # --- Auto-save the analysis to disk ---
        saved_path = _save_analysis(
            question=message.content,
            answer=full_response,
            ticker=ticker,
        )
        await cl.Message(
            content=f"💾 *Saved to `{saved_path.relative_to(Path(__file__).parent.parent)}`*",
        ).send()

    except Exception as e:
        await response_msg.update()
        await cl.Message(
            content=f"⚠️ Error: {e}\n\nPlease check your `ANTHROPIC_API_KEY` in `configs/api_keys.env`.",
        ).send()


# --------------------------------------------------------------------------
# File upload handler
# --------------------------------------------------------------------------

async def _handle_uploads(elements: list, retriever: DocumentRetriever):
    """Process uploaded files — ingest PDFs into document library."""
    for element in elements:
        if not hasattr(element, "path") or not element.path:
            continue

        file_path = Path(element.path)
        if file_path.suffix.lower() != ".pdf":
            await cl.Message(
                content=f"⚠️ `{element.name}` — only PDF files are supported for ingestion."
            ).send()
            continue

        # Show processing status
        processing_msg = cl.Message(
            content=f"⏳ Ingesting `{element.name}`..."
        )
        await processing_msg.send()

        try:
            result = retriever.add_document(file_path, ticker=None)
            await processing_msg.update()
            await cl.Message(
                content=(
                    f"✅ **`{element.name}`** ingested\n"
                    f"- Ticker detected: `{result.get('ticker') or 'auto-detect from content'}`\n"
                    f"- Chunks created: **{result['chunks_created']}**\n"
                    f"- Library total: **{result['total_library_chunks']} chunks**\n\n"
                    f"You can now ask me questions about this document."
                )
            ).send()
        except Exception as e:
            await processing_msg.update()
            await cl.Message(content=f"❌ Failed to ingest `{element.name}`: {e}").send()


# --------------------------------------------------------------------------
# Utilities
# --------------------------------------------------------------------------

def _save_analysis(question: str, answer: str, ticker: str | None) -> Path:
    """Persist each Marc analysis to a timestamped markdown file under output/sessions/."""
    sessions_dir = Path(__file__).parent.parent / "output" / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    ticker_tag = f"_{ticker}" if ticker else ""
    # Sanitize question for filename (first 40 chars, alphanumeric only)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", question[:40]).strip("-").lower() or "query"
    filename = f"{timestamp}{ticker_tag}_{slug}.md"
    path = sessions_dir / filename

    content = (
        f"# Marc Analysis — {timestamp}\n\n"
        f"**Ticker**: {ticker or '—'}\n\n"
        f"---\n\n"
        f"## Question\n\n{question}\n\n"
        f"---\n\n"
        f"## Marc's Answer\n\n{answer}\n"
    )
    path.write_text(content, encoding="utf-8")
    return path


def _extract_ticker(text: str) -> str | None:
    """Best-effort ticker extraction from user message."""
    import re
    # Look for $TICKER or explicit mentions
    match = re.search(r"\$([A-Z]{1,5})\b", text)
    if match:
        return match.group(1)
    # Common explicit patterns: "analyze RIVN", "RIVN stock", "RIVN at $15"
    match = re.search(r"\b([A-Z]{2,5})\b(?:\s+(?:stock|shares|at|analysis|pitch|FEV))?", text)
    if match:
        candidate = match.group(1)
        # Filter out common non-ticker words
        non_tickers = {"THE", "AND", "FOR", "NOT", "BUT", "FCF", "DCF", "FEV", "IRR", "ROE",
                       "VIX", "YOY", "QOQ", "LTM", "NTM", "TTM", "EPS", "PE", "EV", "EBITDA",
                       "CAGR", "WACC", "IPO", "SEC", "FMP", "API", "CEO", "CFO", "COO"}
        if candidate not in non_tickers and len(candidate) >= 2:
            return candidate
    return None


# --------------------------------------------------------------------------
# Chainlit config (also see .chainlit/config.toml)
# --------------------------------------------------------------------------

# This runs when imported by chainlit
if __name__ == "__main__":
    print("Run with: uv run chainlit run interface/app.py --port 8000")
