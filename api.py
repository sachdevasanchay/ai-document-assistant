import os
import re
from datetime import datetime, timezone
from io import BytesIO
from typing import Optional

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from pdf_extractor import extract_pdf_text
from text_chunker import split_text_into_chunks
from embedding_service import create_embeddings, search_similar_chunks
from ai_service import generate_answer
from auth_service import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user
)
from db_service import (
    test_connection,
    create_user,
    get_user_by_email,
    public_user,
    save_document,
    list_documents,
    get_document,
    delete_document,
    create_conversation,
    get_conversation,
    list_conversations,
    add_messages,
    rename_conversation,
    delete_conversation
)


app = FastAPI(
    title="DocuMind API",
    description="AI-powered Document Assistant",
    version="2.0.0"
)

# In-memory cache: document_id -> embeddings
document_embeddings = {}

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------- request models ----------

class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    document_id: str
    question: str
    conversation_id: Optional[str] = None


class RenameRequest(BaseModel):
    title: str


# ---------- CORS ----------

frontend_url = os.getenv("FRONTEND_URL", "")

allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://ai-documents-assistant.netlify.app"
]

if frontend_url:
    allowed_origins.append(frontend_url)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ---------- public routes ----------

@app.get("/")
def home():
    return {"message": "DocuMind API is running"}


@app.get("/api/health")
def health_check():
    database_connected = test_connection()

    return {
        "status": "success",
        "api": "running",
        "database": "connected" if database_connected else "disconnected"
    }


# ---------- auth ----------

@app.post("/api/auth/register")
def register(request: RegisterRequest):
    name = request.name.strip()
    email = request.email.strip().lower()
    password = request.password

    if not name:
        raise HTTPException(status_code=400, detail="Name is required")

    if not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address")

    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    if len(password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="Password is too long (max 72 characters)")

    if get_user_by_email(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    try:
        user = create_user(name, email, hash_password(password))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    return {
        "token": create_access_token(user["_id"]),
        "user": public_user(user)
    }


@app.post("/api/auth/login")
def login(request: LoginRequest):
    email = request.email.strip().lower()

    user = get_user_by_email(email)

    if not user or not verify_password(request.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    return {
        "token": create_access_token(user["_id"]),
        "user": public_user(user)
    }


@app.get("/api/auth/me")
def me(user=Depends(get_current_user)):
    return public_user(user)


# ---------- documents (private to each user) ----------

@app.get("/api/documents")
def documents_list(user=Depends(get_current_user)):
    return list_documents(str(user["_id"]))


# Plain "def": FastAPI runs it in a thread, so OCR/embeddings
# do not block other users.
@app.post("/api/documents/upload")
def upload_document(file: UploadFile = File(...), user=Depends(get_current_user)):
    user_id = str(user["_id"])

    file_name = os.path.basename(file.filename or "")

    if not file_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    file_content = file.file.read()

    if not file_content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    if len(file_content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"File is too large (max {MAX_UPLOAD_MB} MB)"
        )

    try:
        pages = extract_pdf_text(BytesIO(file_content))

        if not pages:
            raise HTTPException(
                status_code=400,
                detail="Could not extract text from PDF (if it is scanned, OCR must be installed)"
            )

        chunks = split_text_into_chunks(pages)

        if not chunks:
            raise HTTPException(status_code=400, detail="Could not create document chunks")

        print(f"Upload by {user['email']}: {len(pages)} pages, {len(chunks)} chunks")

        embeddings = create_embeddings(chunks)

        document_id = save_document(user_id, file_name, chunks, len(pages))

        document_embeddings[document_id] = embeddings

        return {
            "status": "success",
            "message": "Document uploaded successfully",
            "document": {
                "id": document_id,
                "file_name": file_name,
                "total_pages": len(pages),
                "total_chunks": len(chunks)
            }
        }

    except HTTPException:
        raise

    except Exception as error:
        print("Upload error:", error)
        raise HTTPException(status_code=500, detail="Failed to process the document")


@app.delete("/api/documents/{document_id}")
def remove_document(document_id: str, user=Depends(get_current_user)):
    if not delete_document(str(user["_id"]), document_id):
        raise HTTPException(status_code=404, detail="Document not found")

    document_embeddings.pop(document_id, None)

    return {"status": "success"}


# ---------- conversations (private to each user) ----------

@app.get("/api/conversations")
def conversations_list(document_id: str, user=Depends(get_current_user)):
    return list_conversations(str(user["_id"]), document_id)


@app.patch("/api/conversations/{conversation_id}")
def rename_chat(conversation_id: str, request: RenameRequest, user=Depends(get_current_user)):
    title = request.title.strip()

    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty")

    if not rename_conversation(str(user["_id"]), conversation_id, title[:80]):
        raise HTTPException(status_code=404, detail="Conversation not found")

    return {"status": "success", "title": title[:80]}


@app.delete("/api/conversations/{conversation_id}")
def remove_chat(conversation_id: str, user=Depends(get_current_user)):
    if not delete_conversation(str(user["_id"]), conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")

    return {"status": "success"}


# ---------- chat ----------

@app.post("/api/chat")
def chat_with_document(request: ChatRequest, user=Depends(get_current_user)):
    user_id = str(user["_id"])
    question = request.question.strip()

    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty")

    document = get_document(user_id, request.document_id)

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    document_id = str(document["_id"])

    chunks = document.get("chunks", [])

    if not chunks:
        raise HTTPException(status_code=404, detail="No document content found")

    # Validate the conversation before spending time on AI
    conversation = None

    if request.conversation_id:
        conversation = get_conversation(user_id, request.conversation_id)

        if not conversation or conversation["document_id"] != document_id:
            raise HTTPException(status_code=404, detail="Conversation not found")

    try:
        if document_id not in document_embeddings:
            document_embeddings[document_id] = create_embeddings(chunks)

        relevant_chunks = search_similar_chunks(
            question,
            chunks,
            document_embeddings[document_id],
            top_k=5,
            program_filter=None,
            min_similarity=0.0
        )

        answer = generate_answer(question, relevant_chunks)

    except RuntimeError as error:
        print("AI error:", error)
        raise HTTPException(status_code=502, detail="The AI service failed. Please try again.")

    except Exception as error:
        print("Chat error:", error)
        raise HTTPException(status_code=500, detail="Something went wrong while answering")

    sources = [
        {"page": chunk.get("page"), "text": chunk.get("text", "")[:500]}
        for chunk in relevant_chunks
    ]

    # Create the conversation on the first message
    if conversation is None:
        conversation = create_conversation(user_id, document_id, question[:40])

    conversation_id = str(conversation["_id"])

    timestamp = datetime.now(timezone.utc).isoformat()

    add_messages(user_id, conversation_id, [
        {"role": "user", "text": question, "created_at": timestamp},
        {"role": "assistant", "text": answer, "sources": sources, "created_at": timestamp}
    ])

    return {
        "status": "success",
        "answer": answer,
        "sources": sources,
        "conversation_id": conversation_id,
        "title": conversation.get("title")
    }