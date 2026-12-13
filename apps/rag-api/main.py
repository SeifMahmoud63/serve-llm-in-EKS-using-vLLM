import io
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastembed import TextEmbedding
from pydantic import BaseModel
from pypdf import PdfReader
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, PointStruct, VectorParams

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant.rag.svc.cluster.local:6333")
VLLM_URL = os.getenv("VLLM_URL", "http://vllm.llm.svc.cluster.local:8000/v1/chat/completions")
VLLM_MODEL = os.getenv("VLLM_MODEL", "qwen2.5-1.5b-awq")
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "docs")
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

embedder: Optional[TextEmbedding] = None
qdrant: Optional[QdrantClient] = None
http_client: Optional[httpx.AsyncClient] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global embedder, qdrant, http_client
    embedder = TextEmbedding(model_name=EMBED_MODEL)
    qdrant = QdrantClient(url=QDRANT_URL)
    http_client = httpx.AsyncClient(timeout=120.0)

    collections = [c.name for c in qdrant.get_collections().collections]
    if COLLECTION_NAME not in collections:
        # BAAI/bge-small-en-v1.5 outputs 384-dim embeddings
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=384, distance=Distance.COSINE),
        )
    yield
    await http_client.aclose()


app = FastAPI(title="EKS RAG API", lifespan=lifespan)


class DocumentInput(BaseModel):
    id: Optional[str] = None
    text: str


class IngestRequest(BaseModel):
    documents: List[DocumentInput]


class QueryRequest(BaseModel):
    question: str
    top_k: int = 3
    max_tokens: int = 128


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ingest")
def ingest(req: IngestRequest):
    if not req.documents:
        raise HTTPException(status_code=400, detail="documents cannot be empty")

    texts = [doc.text for doc in req.documents]
    vectors = list(embedder.embed(texts))

    points = []
    for doc, vec in zip(req.documents, vectors):
        point_id = doc.id or str(uuid.uuid4())
        points.append(
            PointStruct(id=point_id, vector=vec.tolist(), payload={"text": doc.text})
        )

    qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
    return {"ingested": len(points), "collection": COLLECTION_NAME}


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start += chunk_size - overlap
    return chunks


@app.post("/ingest-file")
async def ingest_file(file: UploadFile = File(...), chunk_size: int = 500):
    filename = (file.filename or "").lower()
    raw = await file.read()

    if filename.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif filename.endswith((".txt", ".md")):
        text = raw.decode("utf-8", errors="ignore")
    else:
        raise HTTPException(status_code=400, detail="Only .txt, .md, and .pdf files are supported")

    chunks = chunk_text(text, chunk_size=chunk_size)
    if not chunks:
        raise HTTPException(status_code=400, detail="No text extracted from file")

    vectors = list(embedder.embed(chunks))
    points = [
        PointStruct(
            id=str(uuid.uuid4()),
            vector=vec.tolist(),
            payload={"text": chunk, "source": file.filename},
        )
        for chunk, vec in zip(chunks, vectors)
    ]

    qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
    return {"filename": file.filename, "chunks_ingested": len(points), "collection": COLLECTION_NAME}


@app.post("/query")
async def query(req: QueryRequest):
    t_start = time.perf_counter()

    t0 = time.perf_counter()
    query_vec = next(embedder.embed([req.question])).tolist()
    embed_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    hits = qdrant.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vec,
        limit=req.top_k,
    ).points
    qdrant_ms = (time.perf_counter() - t1) * 1000

    contexts = [h.payload.get("text", "") for h in hits if h.payload]
    context_block = "\n\n".join(contexts) if contexts else "No relevant context found."

    messages = [
        {
            "role": "system",
            "content": "Answer the user question concisely using only the provided context.",
        },
        {
            "role": "user",
            "content": f"Context:\n{context_block}\n\nQuestion: {req.question}",
        },
    ]

    t2 = time.perf_counter()
    resp = await http_client.post(
        VLLM_URL,
        json={
            "model": VLLM_MODEL,
            "messages": messages,
            "max_tokens": req.max_tokens,
            "temperature": 0.2,
        },
    )
    llm_ms = (time.perf_counter() - t2) * 1000

    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"vLLM error: {resp.text}")

    data = resp.json()
    answer = data["choices"][0]["message"]["content"]
    total_ms = (time.perf_counter() - t_start) * 1000

    return {
        "answer": answer,
        "sources": contexts,
        "usage": data.get("usage", {}),
        "timings_ms": {
            "embed": round(embed_ms, 2),
            "qdrant": round(qdrant_ms, 2),
            "llm": round(llm_ms, 2),
            "total": round(total_ms, 2),
        },
    }
