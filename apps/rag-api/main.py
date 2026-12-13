import io
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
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


@app.get("/", response_class=HTMLResponse)
def ui():
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>EKS vLLM + Qdrant RAG</title>
  <style>
    :root { --bg: #0f172a; --card: #1e293b; --border: #334155; --text: #f8fafc; --muted: #94a3b8; --accent: #38bdf8; --ok: #22c55e; }
    * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); padding: 2rem 1rem; }
    .container { max-width: 820px; margin: 0 auto; display: grid; gap: 1.5rem; }
    h1 { margin: 0; font-size: 1.6rem; }
    .subtitle { color: var(--muted); margin-top: 0.25rem; font-size: 0.95rem; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 1.25rem; }
    .card h2 { margin: 0 0 1rem; font-size: 1.1rem; color: var(--accent); }
    .row { display: flex; gap: 0.75rem; flex-wrap: wrap; align-items: center; }
    input[type="file"], input[type="text"], textarea {
      background: var(--bg); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 0.65rem 0.85rem; font-size: 0.95rem; width: 100%;
    }
    button {
      background: var(--accent); color: #0f172a; border: none; border-radius: 8px;
      padding: 0.65rem 1.2rem; font-weight: 600; cursor: pointer; font-size: 0.95rem;
    }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .status { margin-top: 0.75rem; font-size: 0.9rem; color: var(--muted); }
    .status.ok { color: var(--ok); }
    .answer-box { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-top: 1rem; white-space: pre-wrap; line-height: 1.5; }
    .metrics { display: flex; gap: 1rem; flex-wrap: wrap; margin-top: 0.75rem; font-size: 0.85rem; color: var(--muted); }
    .pill { background: var(--bg); border: 1px solid var(--border); padding: 0.25rem 0.6rem; border-radius: 999px; }
    .sources { margin-top: 0.75rem; font-size: 0.85rem; color: var(--muted); }
    .source-item { background: var(--bg); border-left: 3px solid var(--accent); padding: 0.5rem 0.75rem; margin-top: 0.4rem; border-radius: 4px; }
  </style>
</head>
<body>
  <div class="container">
    <div>
      <h1>EKS RAG Assistant</h1>
      <div class="subtitle">Qwen2.5-1.5B-AWQ (vLLM CPU) + Qdrant + FastAPI on AWS EKS</div>
    </div>

    <div class="card">
      <h2>1. Upload Document (.txt, .md, .pdf)</h2>
      <div class="row">
        <input type="file" id="fileInput" accept=".txt,.md,.pdf" style="flex:1" />
        <button id="uploadBtn" onclick="uploadFile()">Upload & Index</button>
      </div>
      <div id="uploadStatus" class="status"></div>
    </div>

    <div class="card">
      <h2>2. Ask a Question</h2>
      <textarea id="questionInput" rows="3" placeholder="Ask something about your uploaded documents..."></textarea>
      <div class="row" style="margin-top:0.75rem; justify-content: space-between;">
        <span class="subtitle">Note: CPU inference may take ~30-90s per answer.</span>
        <button id="askBtn" onclick="askQuestion()">Ask LLM</button>
      </div>
      <div id="askStatus" class="status"></div>
      <div id="resultArea" style="display:none;">
        <div id="answerBox" class="answer-box"></div>
        <div id="metricsBox" class="metrics"></div>
        <div id="sourcesBox" class="sources"></div>
      </div>
    </div>
  </div>

  <script>
    async function uploadFile() {
      const fileInput = document.getElementById("fileInput");
      const status = document.getElementById("uploadStatus");
      const btn = document.getElementById("uploadBtn");
      if (!fileInput.files.length) { status.textContent = "Please choose a file first."; return; }
      const formData = new FormData();
      formData.append("file", fileInput.files[0]);
      btn.disabled = true;
      status.className = "status";
      status.textContent = "Uploading and indexing...";
      try {
        const res = await fetch("/ingest-file", { method: "POST", body: formData });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Upload failed");
        status.className = "status ok";
        status.textContent = `Indexed "${data.filename}" (${data.chunks_ingested} chunks) into Qdrant.`;
      } catch (err) {
        status.textContent = "Error: " + err.message;
      } finally {
        btn.disabled = false;
      }
    }

    async function askQuestion() {
      const q = document.getElementById("questionInput").value.trim();
      const status = document.getElementById("askStatus");
      const btn = document.getElementById("askBtn");
      const resultArea = document.getElementById("resultArea");
      if (!q) return;
      btn.disabled = true;
      resultArea.style.display = "none";
      status.textContent = "Searching Qdrant and generating answer with vLLM...";
      try {
        const res = await fetch("/query", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: q, top_k: 3, max_tokens: 128 })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Query failed");
        status.textContent = "";
        document.getElementById("answerBox").textContent = data.answer;
        const t = data.timings_ms || {};
        document.getElementById("metricsBox").innerHTML =
          `<span class="pill">Embed: ${t.embed} ms</span>` +
          `<span class="pill">Qdrant: ${t.qdrant} ms</span>` +
          `<span class="pill">LLM: ${(t.llm/1000).toFixed(2)} s</span>` +
          `<span class="pill">Total: ${(t.total/1000).toFixed(2)} s</span>`;
        const srcHtml = (data.sources || []).map(s => `<div class="source-item">${s}</div>`).join("");
        document.getElementById("sourcesBox").innerHTML = srcHtml ? "<strong>Retrieved Sources:</strong>" + srcHtml : "";
        resultArea.style.display = "block";
      } catch (err) {
        status.textContent = "Error: " + err.message;
      } finally {
        btn.disabled = false;
      }
    }
  </script>
</body>
</html>"""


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
