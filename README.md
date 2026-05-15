# ReNote RAG API

A production-ready backend service that lets authenticated users upload documents (PDF/TXT) and chat with them using a Retrieval-Augmented Generation (RAG) pipeline.

\---

### quick setup — Local (virtualenv)

```bash
python3 -m venv venv
venv\Scripts\activate  # Windows: venv\\\\Scripts\\\\activate

pip install -r requirements.txt


Edit .env and set your openai_API_KEY

uvicorn main:app --reload
```

The API will be available at **http://localhost:8000**  
Interactive docs: **http://localhost:8000/docs**


## Environment Variables


`Openai_key`— openai API key
`SECRET_KEY`— JWT signing secret (use a long random string)



## API Reference

### Authentication

|POST|`/api/auth/register`|Register a new user|
|POST|`/api/auth/login`|Login and get JWT token|
|GET|`/api/auth/me`|Get current user profile|

All endpoints except register and login require `Authorization: Bearer <token>` header.

### Documents

|POST|`/api/documents/upload`|Upload a PDF or TXT file|
|GET|`/api/documents`|List all your documents|
|GET|`/api/documents/{id}`|Get document details / poll status|
|DELETE|`/api/documents/{id}`|Delete document + embeddings|

Document processing is **asynchronous** — upload returns immediately with `status: "processing"`.  
Poll `GET /api/documents/{id}` until `status` becomes `"ready"`.

### Chat

|POST|`/api/chat/`|Ask a question about a document|

**Request body:**

```json
{
  "document_id": 1,
  "question": "What are the main conclusions?"
}
```

**Response:**

```json
{
  "question": "What are the main conclusions?",
  "answer": "According to the document, the main conclusions are...",
  "sources": [
    {
      "document_id": 1,
      "document_name": "report.pdf",
      "chunk_preview": "The study found that..."
    }
  ],
  "document_id": 1
}
```


## Architecture \& Design Decisions

### Overall Flow

```
User → Upload PDF/TXT
           ↓
     Save to disk
           ↓
  Background Task:
    Extract text (PyMuPDF / plain read)
           ↓
    Chunk text (800 chars, 100 overlap)
           ↓
    Embed + store in ChromaDB
           ↓
    Mark document as "ready"

User → Ask question
           ↓
  Semantic search in ChromaDB
  (top-5 most relevant chunks)
           ↓
  Build prompt with context
           ↓
  Call OpenAI GPT-3.5-turbo
           ↓
  Return grounded answer + sources
```

### Technology Choices

**FastAPI**  
Chosen for its async-first design, automatic OpenAPI docs, Pydantic integration, and performance. Ideal for I/O-bound workloads like RAG where most time is spent waiting on DB or LLM calls.

**SQLite + SQLAlchemy (async)**  
Simple, zero-infrastructure database that covers the use case perfectly. The async driver (`aiosqlite`) ensures it doesn't block the event loop. Easy to swap to PostgreSQL in production by changing `DATABASE\\\_URL`.

**ChromaDB (local, persistent)**  
Embedded vector database — no separate server to run. Uses `sentence-transformers/all-MiniLM-L6-v2` locally for embeddings (free, \~80MB model, fast). Cosine similarity for semantic search. Persists to disk between restarts.

**Why local embeddings instead of an API?**  
Cost and latency. Sending every chunk to an embedding API on every upload adds latency and cost. The local model runs in milliseconds and is free. For production at scale, a dedicated embedding service would make sense.

**PyMuPDF (fitz)**  
Best-in-class PDF text extraction — handles complex layouts, multi-column text, and tables better than pdfplumber or pypdf. Fast and reliable.

**OpenAI GPT-3.5-turbo (`gpt-3.5-turbo`)**  
Used for the final answer generation. GPT-3.5-turbo is fast and cost-effective, making it ideal for RAG where most of the "intelligence" comes from retrieval, not the LLM itself. The grounding system prompt prevents hallucination.

**JWT Authentication**  
Stateless Bearer token auth — no server-side session storage needed. Tokens expire in 24 hours. Passwords hashed with bcrypt (cost factor 12 by default).

**Background Tasks (FastAPI)**  
Document processing (extraction + embedding) happens asynchronously after the upload response is sent. This keeps upload latency low (< 1s) regardless of document size.

### Security Practices

* Passwords hashed with bcrypt (not stored in plaintext)
* JWT signed with HS256 and configurable secret key
* All document endpoints validate user ownership (no IDOR)
* File type validation (whitelist: pdf, txt only)
* File size limit (default 10 MB)
* Unique filenames on disk (UUID-based, prevents path traversal)

### Project Structure

renote-rag/
├── main.py                    # App entrypoint, CORS, router registration
├── app/
│   ├── api/
│   │   ├── auth.py            # /api/auth routes
│   │   ├── documents.py       # /api/documents routes
│   │   └── chat.py            # /api/chat routes
│   ├── core/
│   │   ├── config.py          # Pydantic settings (reads .env)
│   │   ├── database.py        # SQLAlchemy engine + session + init
│   │   └── security.py        # JWT, bcrypt, auth dependency
│   ├── models/
│   │   ├── user.py            # User ORM model
│   │   └── document.py        # Document ORM model
│   ├── schemas/
│   │   ├── auth.py            # Request/response Pydantic models for auth
│   │   └── document.py        # Request/response models for docs + chat
│   └── services/
│       ├── document\\\_processor.py  # File save, text extraction, chunking
│       ├── vector\\\_store.py        # ChromaDB add/query/delete
│       └── rag.py                 # Full RAG pipeline (retrieve → prompt → LLM)
├── tests/
│   └── test\\\_auth.py           # Auth endpoint tests
├── requirements.txt
├── .env
└── README.md



## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

\---

## Postman Collection

Import `ReNote\\\_RAG\\\_API.postman\\\_collection.json` (included in the repository).

**Workflow to test:**

1. `POST /api/auth/register` → copy `access\\\_token`
2. Set `Bearer <token>` as Authorization header
3. `POST /api/documents/upload` → upload a PDF or TXT, note `document\\\_id`
4. `GET /api/documents/{id}` → poll until `status == "ready"`
5. `POST /api/chat/` → ask a question with the `document\\\_id`

\---

Here's a complete step-by-step walkthrough in swagger ui:

Step 1 — Open Swagger UI
Go to http://localhost:8000/docs in your browser after starting the server.

Step 2 — Register a User

Find POST /api/auth/register → click it → click "Try it out"
In the request body, enter:

json{
  "email": "test@example.com",
  "username": "testuser",
  "password": "mypassword123"
}

Click Execute
In the response you'll see an access_token — copy that token value


Step 3 — Authorize (Unlock all protected routes)

Click the "Authorize" button at the top right of the Swagger page (🔒 lock icon)
In the popup, paste your token in the Value field like this:

Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6...

Click Authorize → click Close

All the 🔒 icons on each endpoint will now appear locked/filled — meaning you're authenticated.

Step 4 — Upload a Document

Find POST /api/documents/upload → click → "Try it out"
You'll see a "file" field with a "Choose File" button — click it and select a .pdf or .txt file from your computer
Click Execute
Response will look like:

json{
  "id": 1,
  "status": "processing",
  "original_filename": "myfile.pdf",
  ...
}

Note the id — you'll need it for the next steps


Step 5 — Poll Until Document is Ready

Find GET /api/documents/{document_id} → "Try it out"
Enter your document id (e.g. 1) in the document_id field
Click Execute and check the status field
Keep clicking Execute until you see:

json{
  "status": "ready",
  "chunk_count": 24
}

Processing usually takes 5–15 seconds depending on file size.


Step 6 — List All Your Documents

Find GET /api/documents → "Try it out" → Execute
Shows all documents you've uploaded with their status


Step 7 — Chat / Ask a Question

Find POST /api/chat/ → "Try it out"
Enter in the request body:

json{
  "document_id": 1,
  "question": "What is the main topic of this document?"
}

Click Execute
Response will look like:

json{
  "question": "What is the main topic of this document?",
  "answer": "The document discusses...",
  "sources": [
    {
      "document_id": 1,
      "document_name": "myfile.pdf",
      "chunk_preview": "The relevant excerpt that was used..."
    }
  ]
}

Step 8 — Delete a Document

Find DELETE /api/documents/{document_id} → "Try it out"
Enter the document id
Click Execute → returns 204 No Content on success
This deletes the file, DB record, and all vector embeddings


Step 9 — Check Your Profile

Find GET /api/auth/me → "Try it out" → Execute
Returns your logged-in user info:

json{
  "id": 1,
  "email": "test@example.com",
  "username": "testuser"
}

Use Login api: when You already registered before — your token expired (tokens last 24 hours) 
and you need a new one.

Next day → token expired → POST /api/auth/login → get fresh token → Authorize again



## Potential Improvements (Production Roadmap)

* **PostgreSQL** instead of SQLite for concurrent writes
* **Redis + Celery** for robust background job queue (retry on failure, progress tracking)
* **Rate limiting** (slowapi) to prevent abuse
* **S3/GCS** for file storage instead of local disk
* **Refresh tokens** for long-lived sessions
* **Multi-document chat** — query across all user documents at once
* **Streaming responses** using Server-Sent Events for real-time LLM output

