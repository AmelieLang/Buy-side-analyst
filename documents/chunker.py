"""
Smart Financial Document Chunker
Section-aware splitting that preserves financial table integrity.
Understands SEC filing structure (10-K sections, financial statements).
"""

import re
from dataclasses import dataclass, field
from typing import Optional


# 10-K section headers to treat as natural break points
SECTION_HEADERS = [
    r"ITEM\s+1[A-Z]?\b",         # Item 1, 1A, 1B
    r"ITEM\s+2\b",
    r"ITEM\s+3\b",
    r"ITEM\s+4\b",
    r"ITEM\s+[5-9]\b",
    r"ITEM\s+1[0-5]\b",
    r"PART\s+[I-IV]+\b",
    r"CONSOLIDATED\s+BALANCE\s+SHEET",
    r"CONSOLIDATED\s+STATEMENTS?\s+OF",
    r"NOTES\s+TO\s+(?:CONSOLIDATED\s+)?FINANCIAL\s+STATEMENTS",
    r"MANAGEMENT['S]*\s+DISCUSSION",
    r"RISK\s+FACTORS",
    r"FORWARD.LOOKING\s+STATEMENTS?",
    r"RESULTS\s+OF\s+OPERATIONS",
    r"LIQUIDITY\s+AND\s+CAPITAL\s+RESOURCES",
]

_SECTION_RE = re.compile(
    r"(?m)^(?:" + "|".join(SECTION_HEADERS) + r")",
    re.IGNORECASE,
)


@dataclass
class Chunk:
    text: str
    source: str                     # filename
    ticker: Optional[str]
    section: Optional[str]          # detected section label
    page_start: Optional[int]
    page_end: Optional[int]
    chunk_index: int
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "source": self.source,
            "ticker": self.ticker,
            "section": self.section,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "chunk_index": self.chunk_index,
            **self.metadata,
        }


class FinancialDocumentChunker:
    """
    Splits financial documents into semantically coherent chunks.

    Strategy:
    1. Split at major section headers first (preserves context)
    2. Within each section, split at paragraph boundaries
    3. Never split in the middle of a financial table
    4. Overlap between chunks to avoid cutting off context
    """

    def __init__(
        self,
        chunk_size: int = 1500,     # target chars per chunk
        chunk_overlap: int = 200,
        min_chunk_size: int = 100,
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.min_chunk_size = min_chunk_size

    def chunk(
        self,
        text: str,
        source: str = "",
        ticker: Optional[str] = None,
        page_map: Optional[list[tuple[int, int]]] = None,  # (char_offset, page_num)
    ) -> list[Chunk]:
        """
        Main entry point. Returns list of Chunk objects.
        page_map: list of (char_offset, page_number) to track page numbers.
        """
        # 1. Split into sections
        sections = self._split_into_sections(text)

        chunks = []
        chunk_index = 0

        for section_label, section_text in sections:
            # 2. Within each section, split into paragraph-aware chunks
            sub_chunks = self._split_section(section_text)

            for sub_text in sub_chunks:
                if len(sub_text.strip()) < self.min_chunk_size:
                    continue

                page_start, page_end = self._get_page_range(
                    text, sub_text, page_map
                )

                chunks.append(
                    Chunk(
                        text=sub_text.strip(),
                        source=source,
                        ticker=ticker,
                        section=section_label,
                        page_start=page_start,
                        page_end=page_end,
                        chunk_index=chunk_index,
                    )
                )
                chunk_index += 1

        return chunks

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _split_into_sections(self, text: str) -> list[tuple[str, str]]:
        """Split text at major SEC section headers."""
        matches = list(_SECTION_RE.finditer(text))

        if not matches:
            return [("Full Document", text)]

        sections = []
        for i, match in enumerate(matches):
            label = match.group().strip()
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            sections.append((label, text[start:end]))

        # Preamble before first section
        if matches[0].start() > 0:
            sections.insert(0, ("Preamble", text[: matches[0].start()]))

        return sections

    def _split_section(self, text: str) -> list[str]:
        """
        Split a section into chunks. Respects:
        - Financial tables (lines with lots of numbers and whitespace)
        - Paragraph boundaries (double newlines)
        """
        # Detect table blocks and keep them together
        paragraphs = self._split_preserving_tables(text)

        chunks = []
        current = ""

        for para in paragraphs:
            # If adding this paragraph would exceed chunk_size, flush first
            if len(current) + len(para) > self.chunk_size and current:
                chunks.append(current)
                # Overlap: keep tail of previous chunk
                current = current[-self.chunk_overlap:] if len(current) > self.chunk_overlap else ""

            current += "\n\n" + para if current else para

        if current.strip():
            chunks.append(current)

        return chunks

    def _split_preserving_tables(self, text: str) -> list[str]:
        """
        Split on paragraph boundaries but keep financial table blocks together.
        A "table" is detected as 3+ consecutive lines with dollar signs or
        aligned whitespace patterns.
        """
        lines = text.split("\n")
        paragraphs = []
        current_para = []
        in_table = False
        table_line_count = 0

        for line in lines:
            is_table_line = self._looks_like_table_line(line)

            if is_table_line:
                table_line_count += 1
                if table_line_count >= 3:
                    in_table = True
                current_para.append(line)
            else:
                if in_table and not line.strip():
                    # End of table — flush as one unit
                    if current_para:
                        paragraphs.append("\n".join(current_para))
                        current_para = []
                    in_table = False
                    table_line_count = 0
                elif not line.strip() and current_para:
                    # Regular paragraph break
                    if not in_table:
                        paragraphs.append("\n".join(current_para))
                        current_para = []
                        table_line_count = 0
                    else:
                        current_para.append(line)
                else:
                    if not is_table_line:
                        table_line_count = 0
                    current_para.append(line)

        if current_para:
            paragraphs.append("\n".join(current_para))

        return [p for p in paragraphs if p.strip()]

    @staticmethod
    def _looks_like_table_line(line: str) -> bool:
        """Heuristic: financial table lines have numbers, $, (, ) patterns."""
        if not line.strip():
            return False
        # Contains dollar amounts or parenthetical negatives
        has_numbers = bool(re.search(r"\$?\(?\d[\d,]+\.?\d*\)?", line))
        # Multiple whitespace-separated columns
        has_columns = len(re.split(r"\s{3,}", line.strip())) >= 2
        return has_numbers and has_columns

    @staticmethod
    def _get_page_range(
        full_text: str,
        chunk_text: str,
        page_map: Optional[list[tuple[int, int]]],
    ) -> tuple[Optional[int], Optional[int]]:
        """Find which pages a chunk spans."""
        if not page_map:
            return None, None
        try:
            start_idx = full_text.index(chunk_text[:50])
            end_idx = start_idx + len(chunk_text)

            pages = []
            for offset, page_num in page_map:
                if start_idx <= offset <= end_idx:
                    pages.append(page_num)

            if pages:
                return min(pages), max(pages)
        except (ValueError, IndexError):
            pass
        return None, None
