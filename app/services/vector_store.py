import logging
from functools import lru_cache

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.core.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_chroma_client() -> chromadb.ClientAPI:
    """Singleton ChromaDB client with persistence."""
    client = chromadb.PersistentClient(
        path=settings.CHROMA_PERSIST_DIR,
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    return client


def _collection_name(user_id: int) -> str:
    """Each user gets their own isolated Chroma collection."""
    return f"user_{user_id}_docs"


def get_or_create_collection(user_id: int):
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=_collection_name(user_id),
        metadata={"hnsw:space": "cosine"},  # cosine similarity for semantic search
    )


async def add_chunks(user_id: int, document_id: int, chunks: list[str]) -> int:
    """
    Embed and store document chunks in ChromaDB.
    Returns the number of chunks stored.
    """
    if not chunks:
        return 0

    collection = get_or_create_collection(user_id)

    ids = [f"doc_{document_id}_chunk_{i}" for i in range(len(chunks))]
    metadatas = [{"document_id": document_id, "chunk_index": i} for i in range(len(chunks))]

    # Chroma handles embedding internally via its default embedding function
    # (sentence-transformers/all-MiniLM-L6-v2 by default — free, fast, local)
    collection.add(documents=chunks, ids=ids, metadatas=metadatas)

    logger.info("Stored %d chunks for doc %d (user %d)", len(chunks), document_id, user_id)
    return len(chunks)


async def query_chunks(user_id: int, document_id: int, query: str, top_k: int = None) -> list[dict]:
    """
    Semantic search: return top-k chunks from a specific document.
    Returns list of {"text": ..., "document_id": ..., "chunk_index": ...}
    """
    if top_k is None:
        top_k = settings.TOP_K_RESULTS

    collection = get_or_create_collection(user_id)

    # Count how many chunks we have for this document
    existing = collection.get(where={"document_id": document_id})
    if not existing["ids"]:
        return []

    actual_k = min(top_k, len(existing["ids"]))

    results = collection.query(
        query_texts=[query],
        n_results=actual_k,
        where={"document_id": document_id},
    )

    chunks = []
    if results["documents"] and results["documents"][0]:
        for doc_text, meta in zip(results["documents"][0], results["metadatas"][0]):
            chunks.append(
                {
                    "text": doc_text,
                    "document_id": meta["document_id"],
                    "chunk_index": meta["chunk_index"],
                }
            )
    return chunks


async def delete_document_chunks(user_id: int, document_id: int):
    """Remove all chunks belonging to a document from the vector store."""
    try:
        collection = get_or_create_collection(user_id)
        existing = collection.get(where={"document_id": document_id})
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
            logger.info("Deleted %d chunks for doc %d", len(existing["ids"]), document_id)
    except Exception as exc:
        logger.warning("Could not delete chunks for doc %d: %s", document_id, exc)
