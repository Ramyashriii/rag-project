from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class DocumentResponse(BaseModel):
    id: int
    filename: str
    original_filename: str
    file_type: str
    file_size: int
    status: str
    chunk_count: int
    error_message: Optional[str]
    uploaded_at: datetime

    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    documents: list[DocumentResponse]
    total: int


# ── Chat ──────────────────────────────────────────────────────────────────────

class ChatSource(BaseModel):
    document_id: int
    document_name: str
    chunk_preview: str  # first ~150 chars of the chunk


class ChatRequest(BaseModel):
    document_id: int
    question: str

    model_config = {
        "json_schema_extra": {
            "example": {
                "document_id": 1,
                "question": "What is the main topic of this document?",
            }
        }
    }


class ChatResponse(BaseModel):
    question: str
    answer: str
    sources: list[ChatSource]
    document_id: int
