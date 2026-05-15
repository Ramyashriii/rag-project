import logging
from openai import AsyncOpenAI

from app.core.config import settings
from app.services.vector_store import query_chunks

logger = logging.getLogger(__name__)

# System prompt that instructs the model to stay grounded in retrieved context
SYSTEM_PROMPT = """You are a helpful document assistant. Your job is to answer user questions 
based ONLY on the provided document excerpts (context).

Rules:
1. Answer only from the given context. Do not use outside knowledge.
2. If the answer is not found in the context, say clearly: 
   "I couldn't find an answer to that in the provided document."
3. Be concise and accurate.
4. When relevant, mention which part of the document supports your answer.
"""


def _build_context_block(chunks: list[dict]) -> str:
    """Format retrieved chunks into a readable context string."""
    if not chunks:
        return "(No relevant content found in the document.)"
    parts = []
    for i, chunk in enumerate(chunks, 1):
        parts.append(f"[Excerpt {i}]\n{chunk['text']}")
    return "\n\n".join(parts)


async def answer_question(
    user_id: int,
    document_id: int,
    document_name: str,
    question: str,
) -> dict:
    """
    RAG pipeline:
    1. Retrieve top-k chunks from vector store
    2. Build prompt with context
    3. Call GPT-3.5-turbo (fast + cost-effective)
    4. Return structured response
    """
    # Step 1: Retrieve relevant chunks
    chunks = await query_chunks(user_id, document_id, question)

    # Step 2: Build context
    context = _build_context_block(chunks)

    # Step 3: Call OpenAI
    client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

    user_message = f"""Document: {document_name}

Context from the document:
{context}

Question: {question}"""

    response = await client.chat.completions.create(
        model="gpt-3.5-turbo",
        max_tokens=1024,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    )

    answer = response.choices[0].message.content

    # Step 4: Build source references
    sources = []
    for chunk in chunks:
        sources.append(
            {
                "document_id": document_id,
                "document_name": document_name,
                "chunk_preview": chunk["text"][:150] + ("..." if len(chunk["text"]) > 150 else ""),
            }
        )

    logger.info(
        "Answered question for user %d, doc %d, used %d chunks", user_id, document_id, len(chunks)
    )

    return {
        "question": question,
        "answer": answer,
        "sources": sources,
        "document_id": document_id,
    }
