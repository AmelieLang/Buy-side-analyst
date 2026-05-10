"""
Embeddings — Voyage AI finance-2 model + ChromaDB vector store.
Voyage finance-2 is tuned for financial text (10-Ks, earnings calls).
Falls back to a free sentence-transformer if Voyage key not set.
"""

import os
from pathlib import Path
from typing import Optional

import chromadb
from chromadb.config import Settings

from documents.chunker import Chunk

_BASE = Path(__file__).parent.parent
_CHROMA_PATH = str(_BASE / "documents" / ".chromadb")
_COLLECTION_NAME = "marc_documents"


class EmbeddingStore:
    """
    Manages document embeddings and vector search via ChromaDB.

    On first use:
    - With VOYAGE_API_KEY set: uses voyage-finance-2 (recommended)
    - Without: falls back to chromadb's default all-MiniLM embeddings (free)
    """

    def __init__(self, persist_path: Optional[str] = None):
        self.persist_path = persist_path or _CHROMA_PATH
        self.client = chromadb.PersistentClient(
            path=self.persist_path,
            settings=Settings(anonymized_telemetry=False),
        )
        self._embedding_fn = self._build_embedding_fn()
        self.collection = self.client.get_or_create_collection(
            name=_COLLECTION_NAME,
            embedding_function=self._embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )

    def _build_embedding_fn(self):
        """Use Voyage AI if key present, else fall back to default."""
        voyage_key = os.environ.get("VOYAGE_API_KEY", "")
        if voyage_key:
            try:
                import voyageai
                from chromadb import EmbeddingFunction

                class VoyageEmbeddingFn(EmbeddingFunction):
                    def __init__(self, key: str):
                        self.client = voyageai.Client(api_key=key)

                    def __call__(self, input: list[str]) -> list[list[float]]:
                        result = self.client.embed(
                            input,
                            model="voyage-finance-2",
                            input_type="document",
                        )
                        return result.embeddings

                print("[Embeddings] Using Voyage AI finance-2 model")
                return VoyageEmbeddingFn(voyage_key)
            except Exception as e:
                print(f"[Embeddings] Voyage AI unavailable ({e}), falling back to default")

        print("[Embeddings] Using ChromaDB default embeddings (install voyageai for better results)")
        return None  # ChromaDB uses its built-in model

    def add_chunks(self, chunks: list[Chunk], batch_size: int = 50) -> int:
        """
        Embed and store chunks. Skips duplicates by chunk hash.
        Returns count of chunks added.
        """
        if not chunks:
            return 0

        # Prepare batches
        added = 0
        for i in range(0, len(chunks), batch_size):
            batch = chunks[i: i + batch_size]
            ids, texts, metadatas = [], [], []

            for chunk in batch:
                # ID: source + index for dedup
                chunk_id = f"{chunk.metadata.get('doc_hash', 'x')}_{chunk.chunk_index}"
                ids.append(chunk_id)
                texts.append(chunk.text)
                metadatas.append({
                    "source": chunk.source,
                    "ticker": chunk.ticker or "",
                    "section": chunk.section or "",
                    "form_type": chunk.metadata.get("form_type", ""),
                    "file_name": chunk.metadata.get("file_name", ""),
                    "page_start": chunk.page_start or 0,
                    "page_end": chunk.page_end or 0,
                    "chunk_index": chunk.chunk_index,
                })

            try:
                self.collection.upsert(
                    ids=ids,
                    documents=texts,
                    metadatas=metadatas,
                )
                added += len(batch)
            except Exception as e:
                print(f"[Embeddings] Error upserting batch {i}: {e}")

        return added

    def search(
        self,
        query: str,
        ticker: Optional[str] = None,
        form_type: Optional[str] = None,
        top_k: int = 8,
    ) -> list[dict]:
        """
        Semantic search. Returns list of result dicts with text + metadata.
        Optionally filter by ticker or form_type.
        """
        where = {}
        if ticker:
            where["ticker"] = ticker.upper()
        if form_type:
            where["form_type"] = form_type

        kwargs = {
            "query_texts": [query],
            "n_results": min(top_k, self.collection.count() or 1),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where

        try:
            results = self.collection.query(**kwargs)
        except Exception as e:
            print(f"[Embeddings] Search error: {e}")
            return []

        hits = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        for doc, meta, dist in zip(docs, metas, distances):
            hits.append({
                "text": doc,
                "source": meta.get("source", ""),
                "ticker": meta.get("ticker", ""),
                "section": meta.get("section", ""),
                "form_type": meta.get("form_type", ""),
                "file_name": meta.get("file_name", ""),
                "page_start": meta.get("page_start"),
                "page_end": meta.get("page_end"),
                "similarity": round(1 - dist, 4),  # cosine distance → similarity
            })

        return hits

    def list_documents(self) -> list[dict]:
        """List all distinct documents in the library."""
        try:
            all_meta = self.collection.get(include=["metadatas"])["metadatas"]
            seen = {}
            for m in all_meta:
                key = m.get("file_name", "")
                if key and key not in seen:
                    seen[key] = {
                        "file_name": key,
                        "ticker": m.get("ticker"),
                        "form_type": m.get("form_type"),
                        "source": m.get("source"),
                    }
            return list(seen.values())
        except Exception:
            return []

    def delete_document(self, file_name: str) -> int:
        """Remove all chunks for a given document."""
        try:
            result = self.collection.get(
                where={"file_name": file_name},
                include=["metadatas"],
            )
            ids = result.get("ids", [])
            if ids:
                self.collection.delete(ids=ids)
            return len(ids)
        except Exception:
            return 0

    @property
    def chunk_count(self) -> int:
        return self.collection.count()
