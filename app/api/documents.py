import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, BackgroundTasks, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.models.document import Document
from app.schemas.document import DocumentResponse, DocumentListResponse
from app.services.document_processor import save_upload_file, extract_text, chunk_text, delete_upload_file
from app.services.vector_store import add_chunks, delete_document_chunks

router = APIRouter()
logger = logging.getLogger(__name__)


async def _process_document(document_id: int, filename: str, file_type: str, user_id: int):
    """
    Background task: extract text → chunk → embed → update status.
    Runs after the upload response is already sent to the client.
    """
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        try:
            result = await db.execute(select(Document).where(Document.id == document_id))
            doc = result.scalar_one_or_none()
            if not doc:
                return

            # Extract text
            text = await extract_text(filename, file_type)
            if not text.strip():
                doc.status = "failed"
                doc.error_message = "Could not extract any text from the document"
                await db.commit()
                return

            # Chunk
            chunks = chunk_text(text)

            # Embed + store in vector DB
            count = await add_chunks(user_id, document_id, chunks)

            # Mark ready
            doc.status = "ready"
            doc.chunk_count = count
            await db.commit()

            logger.info("Document %d processed: %d chunks", document_id, count)

        except Exception as exc:
            logger.exception("Failed to process document %d: %s", document_id, exc)
            try:
                result = await db.execute(select(Document).where(Document.id == document_id))
                doc = result.scalar_one_or_none()
                if doc:
                    doc.status = "failed"
                    doc.error_message = str(exc)
                    await db.commit()
            except Exception:
                pass


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a PDF or TXT document.
    The document is saved immediately; processing happens in the background.
    Poll GET /documents/{id} to check when status = 'ready'.
    """
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    filename, file_size = await save_upload_file(file, current_user.id)

    doc = Document(
        user_id=current_user.id,
        filename=filename,
        original_filename=file.filename or filename,
        file_type=ext,
        file_size=file_size,
        status="processing",
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)

    # Schedule background processing
    background_tasks.add_task(
        _process_document, doc.id, filename, ext, current_user.id
    )

    return doc


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all documents belonging to the current user."""
    result = await db.execute(
        select(Document)
        .where(Document.user_id == current_user.id)
        .order_by(Document.uploaded_at.desc())
    )
    docs = result.scalars().all()
    return DocumentListResponse(documents=list(docs), total=len(docs))


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get details of a single document (use to poll processing status)."""
    result = await db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.user_id == current_user.id,
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a document and all its vector embeddings."""
    result = await db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.user_id == current_user.id,
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    # Remove from vector store
    await delete_document_chunks(current_user.id, document_id)

    # Remove file from disk
    await delete_upload_file(doc.filename)

    # Remove DB record
    await db.delete(doc)
