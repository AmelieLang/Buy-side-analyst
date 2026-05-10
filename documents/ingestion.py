"""
Document Ingestion Pipeline
Handles PDF extraction, metadata detection, and feeding into the chunker.
Supports: 10-K, 10-Q, 8-K, earnings releases, research notes.
"""

import re
import hashlib
from pathlib import Path
from typing import Optional

import pdfplumber

from documents.chunker import FinancialDocumentChunker, Chunk


# Common ticker patterns in filenames
_TICKER_RE = re.compile(
    r"\b([A-Z]{1,5})\b(?:[-_](?:20\d\d|\d{8}|10K|10Q|8K|annual|quarterly))?",
    re.IGNORECASE,
)

# Form type detection from content / filename
_FORM_KEYWORDS = {
    "10-K": ["annual report", "form 10-k", "10-k ", "annual report on form 10-k"],
    "10-Q": ["quarterly report", "form 10-q", "10-q "],
    "8-K": ["current report", "form 8-k", "8-k "],
    "earnings": ["earnings release", "financial results", "quarterly results"],
}


class DocumentIngester:
    """
    Extracts text from PDFs and produces chunks ready for embedding.

    Usage:
        ingester = DocumentIngester()
        chunks = ingester.ingest("path/to/rivn-10k-2025.pdf", ticker="RIVN")
    """

    def __init__(
        self,
        chunk_size: int = 1500,
        chunk_overlap: int = 200,
        library_path: Optional[Path] = None,
    ):
        self.chunker = FinancialDocumentChunker(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap
        )
        self.library_path = library_path or (
            Path(__file__).parent / "library"
        )

    def ingest(
        self,
        file_path: str | Path,
        ticker: Optional[str] = None,
        form_type: Optional[str] = None,
    ) -> list[Chunk]:
        """
        Main entry point. Returns list of Chunk objects ready for embedding.

        Args:
            file_path: Path to the PDF file.
            ticker: Stock ticker override. Auto-detected from filename if None.
            form_type: Filing type override (10-K, 10-Q, etc.). Auto-detected if None.
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Document not found: {file_path}")

        # Extract text + page map
        text, page_map = self._extract_pdf(file_path)

        # Auto-detect metadata
        detected_ticker = ticker or self._detect_ticker(file_path.name, text)
        detected_form = form_type or self._detect_form_type(file_path.name, text)

        # Build source label
        source = f"{detected_ticker or 'Unknown'} | {detected_form or 'Document'} | {file_path.name}"

        # Chunk
        chunks = self.chunker.chunk(
            text=text,
            source=source,
            ticker=detected_ticker,
            page_map=page_map,
        )

        # Enrich metadata
        doc_hash = self._file_hash(file_path)
        for chunk in chunks:
            chunk.metadata.update({
                "form_type": detected_form,
                "file_name": file_path.name,
                "doc_hash": doc_hash,
                "total_pages": len(page_map) if page_map else None,
            })

        return chunks

    def ingest_directory(
        self, directory: str | Path, ticker: Optional[str] = None
    ) -> list[Chunk]:
        """Ingest all PDFs in a directory."""
        directory = Path(directory)
        all_chunks = []
        for pdf in directory.glob("*.pdf"):
            try:
                chunks = self.ingest(pdf, ticker=ticker)
                all_chunks.extend(chunks)
                print(f"[Ingester] {pdf.name}: {len(chunks)} chunks")
            except Exception as e:
                print(f"[Ingester] Error processing {pdf.name}: {e}")
        return all_chunks

    # ------------------------------------------------------------------
    # PDF extraction
    # ------------------------------------------------------------------

    def _extract_pdf(self, file_path: Path) -> tuple[str, list[tuple[int, int]]]:
        """
        Extract text from PDF using pdfplumber.
        Returns (full_text, page_map) where page_map is list of (char_offset, page_num).
        """
        pages_text = []
        page_map = []
        char_offset = 0

        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages, start=1):
                try:
                    text = page.extract_text(x_tolerance=2, y_tolerance=2) or ""
                except Exception:
                    text = ""

                page_map.append((char_offset, page_num))
                pages_text.append(text)
                char_offset += len(text) + 1  # +1 for newline separator

        full_text = "\n".join(pages_text)
        return full_text, page_map

    # ------------------------------------------------------------------
    # Auto-detection
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_ticker(filename: str, text: str) -> Optional[str]:
        """Try to extract ticker from filename first, then document header."""
        # Common filename patterns: rivn-2025.pdf, RIVN_10K_2025.pdf
        name_upper = filename.upper()
        for known in ["RIVN", "TSLA", "F", "GM", "LCID", "NIO", "XPEV", "LI"]:
            if known in name_upper:
                return known

        # Generic: first 1-5 uppercase letters before a hyphen or underscore
        match = re.match(r"([A-Z]{1,5})[-_]", filename.upper())
        if match:
            return match.group(1)

        # Last resort: search document header (first 1000 chars)
        header = text[:1000].upper()
        match = re.search(r"NASDAQ[:\s]+([A-Z]{1,5})|NYSE[:\s]+([A-Z]{1,5})", header)
        if match:
            return match.group(1) or match.group(2)

        return None

    @staticmethod
    def _detect_form_type(filename: str, text: str) -> Optional[str]:
        """Detect filing type from filename and content."""
        text_lower = (filename + " " + text[:2000]).lower()
        for form, keywords in _FORM_KEYWORDS.items():
            if any(kw in text_lower for kw in keywords):
                return form
        return "document"

    @staticmethod
    def _file_hash(file_path: Path) -> str:
        """SHA256 hash of file for dedup."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for block in iter(lambda: f.read(65536), b""):
                h.update(block)
        return h.hexdigest()[:16]
