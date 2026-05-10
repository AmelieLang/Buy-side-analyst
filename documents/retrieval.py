"""
DocumentRetriever — high-level interface for the agent.
Combines ingestion + embedding + search into one clean API.
"""

from pathlib import Path
from typing import Optional

from documents.ingestion import DocumentIngester
from documents.embeddings import EmbeddingStore

_BASE = Path(__file__).parent.parent


class DocumentRetriever:
    """
    The agent's interface to the document library.

    Usage:
        retriever = DocumentRetriever()

        # Add a document
        retriever.add_document("path/to/rivn-10k.pdf", ticker="RIVN")

        # Search
        results = retriever.search("regulatory credits gross profit", ticker="RIVN")
    """

    def __init__(self):
        self.ingester = DocumentIngester(
            library_path=_BASE / "documents" / "library"
        )
        self.store = EmbeddingStore()

    # ------------------------------------------------------------------
    # Document management
    # ------------------------------------------------------------------

    def add_document(
        self,
        file_path: str | Path,
        ticker: Optional[str] = None,
        form_type: Optional[str] = None,
    ) -> dict:
        """
        Ingest a PDF and add it to the vector store.
        Returns summary dict.
        """
        file_path = Path(file_path)
        chunks = self.ingester.ingest(file_path, ticker=ticker, form_type=form_type)
        added = self.store.add_chunks(chunks)

        return {
            "file": file_path.name,
            "ticker": ticker,
            "form_type": form_type,
            "chunks_created": len(chunks),
            "chunks_stored": added,
            "total_library_chunks": self.store.chunk_count,
        }

    def add_directory(self, directory: str | Path, ticker: Optional[str] = None) -> dict:
        """Ingest all PDFs in a directory."""
        directory = Path(directory)
        chunks = self.ingester.ingest_directory(directory, ticker=ticker)
        added = self.store.add_chunks(chunks)
        return {
            "directory": str(directory),
            "chunks_created": len(chunks),
            "chunks_stored": added,
            "total_library_chunks": self.store.chunk_count,
        }

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        ticker: Optional[str] = None,
        form_type: Optional[str] = None,
        top_k: int = 8,
    ) -> list[dict]:
        """
        Semantic search over the document library.
        Returns list of relevant chunks with source metadata.
        """
        if self.store.chunk_count == 0:
            return []

        return self.store.search(
            query=query,
            ticker=ticker,
            form_type=form_type,
            top_k=top_k,
        )

    # ------------------------------------------------------------------
    # Library management
    # ------------------------------------------------------------------

    def list_documents(self) -> list[dict]:
        """List all documents in the library."""
        return self.store.list_documents()

    def delete_document(self, file_name: str) -> dict:
        """Remove a document from the library."""
        removed = self.store.delete_document(file_name)
        return {"removed_chunks": removed, "file_name": file_name}

    @property
    def is_empty(self) -> bool:
        return self.store.chunk_count == 0

    @property
    def chunk_count(self) -> int:
        return self.store.chunk_count
