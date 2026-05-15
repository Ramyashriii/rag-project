import os
import uuid
import logging
from pathlib import Path

import aiofiles
from fastapi import UploadFile, HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)


def _ensure_upload_dir():
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)


async def save_upload_file(file: UploadFile, user_id: int) -> tuple[str, int]:
    """
    Save an uploaded file to disk.
    Returns (saved_filename, file_size_bytes).
    Raises HTTPException for invalid files.
    """
    _ensure_upload_dir()

    # Validate extension
    original_name = file.filename or "upload"
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if ext not in settings.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{ext}' not allowed. Allowed: {settings.ALLOWED_EXTENSIONS}",
        )

    # Read content (enforce size limit)
    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    content = await file.read()
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.MAX_FILE_SIZE_MB} MB",
        )

    # Store with a unique name to avoid collisions
    unique_name = f"{user_id}_{uuid.uuid4().hex}.{ext}"
    file_path = os.path.join(settings.UPLOAD_DIR, unique_name)

    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    return unique_name, len(content)


async def extract_text(filename: str, file_type: str) -> str:
    """Extract plain text from a saved file."""
    file_path = os.path.join(settings.UPLOAD_DIR, filename)

    if file_type == "txt":
        async with aiofiles.open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return await f.read()

    elif file_type == "pdf":
        # Run sync PyMuPDF in a thread so we don't block the event loop
        import asyncio
        return await asyncio.to_thread(_extract_pdf_text, file_path)

    raise ValueError(f"Unsupported file type: {file_type}")


def _extract_pdf_text(file_path: str) -> str:
    """Synchronous PDF text extraction using PyMuPDF (fitz)."""
    import fitz  # PyMuPDF

    doc = fitz.open(file_path)
    pages = []
    for page in doc:
        pages.append(page.get_text())
    doc.close()
    return "\n".join(pages)


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks.
    Simple character-based chunking — good balance of speed and quality
    for a take-home project (no heavy NLP dependencies needed).
    """
    size = settings.CHUNK_SIZE
    overlap = settings.CHUNK_OVERLAP
    chunks: list[str] = []

    # Clean up excessive whitespace
    text = " ".join(text.split())

    start = 0
    while start < len(text):
        end = start + size
        chunk = text[start:end]

        # Try to break at a sentence boundary (. ? !) within the last 200 chars
        if end < len(text):
            for sep in (". ", "? ", "! ", "\n"):
                last_sep = chunk.rfind(sep, size - 200)
                if last_sep != -1:
                    end = start + last_sep + len(sep)
                    chunk = text[start:end]
                    break

        chunks.append(chunk.strip())
        start = end - overlap  # slide back by overlap

    return [c for c in chunks if c]  # drop empty strings


async def delete_upload_file(filename: str):
    """Remove a file from disk (best-effort)."""
    try:
        file_path = os.path.join(settings.UPLOAD_DIR, filename)
        if os.path.exists(file_path):
            os.remove(file_path)
    except Exception as exc:
        logger.warning("Could not delete file %s: %s", filename, exc)
