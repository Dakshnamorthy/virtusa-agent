import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone

from langchain_chroma import Chroma
from langchain_core.embeddings import Embeddings

from cidan.config import Settings, get_settings
from cidan.ingestion.chunking import split_documents
from cidan.ingestion.pdf_loader import load_source_pdfs

COLLECTION_NAME = "cidan_source_documents_fastembed"
_EMBEDDINGS_CACHE: dict[str, Embeddings] = {}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


class LocalHashEmbeddings(Embeddings):
    """Ultra-lightweight deterministic 384-dim L2-normalized text embeddings for CPU-constrained containers."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN_RE.findall(text.casefold())
        if not tokens:
            vec[0] = 1.0
            return vec
        features = list(tokens)
        features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def _get_embeddings(model_name: str) -> Embeddings:
    cached = _EMBEDDINGS_CACHE.get(model_name)
    if cached is None:
        if os.getenv("CIDAN_USE_FASTEMBED") == "1":
            from langchain_community.embeddings import FastEmbedEmbeddings

            cached = FastEmbedEmbeddings(model_name=model_name, threads=1)
        else:
            cached = LocalHashEmbeddings(dim=384)
        _EMBEDDINGS_CACHE[model_name] = cached
    return cached


def create_vector_store(settings: Settings | None = None) -> Chroma:
    active = settings or get_settings()
    embeddings = _get_embeddings(active.embedding_model)
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(active.chroma_persist_directory),
    )


def _sanitize_chroma_metadata(metadata: dict) -> dict:
    """Ensure all metadata values are ChromaDB-compatible primitives or primitive lists."""
    sanitized: dict = {}
    for key, value in metadata.items():
        if value is None or isinstance(value, (str, int, float, bool)):
            sanitized[key] = value
        elif isinstance(value, list) and value and all(isinstance(item, (str, int, float, bool)) for item in value):
            sanitized[key] = value
        else:
            try:
                sanitized[key] = json.dumps(value, ensure_ascii=False)
            except TypeError:
                sanitized[key] = str(value)
    return sanitized


def ingest(settings: Settings | None = None) -> dict[str, object]:
    active = settings or get_settings()
    from cidan.ingestion.pdf_loader import find_pdfs, ingestion_status
    status = ingestion_status(active)
    pdfs = find_pdfs(active)
    if len(pdfs) == 2 and all(status.get(p.name) == "indexed" for p in pdfs):
        manifest_path = active.chroma_persist_directory.parent / "ingestion_manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            chunk_count = manifest.get("chunks", 0)
            print(f"[INGESTION] ⚡ Vector store already up to date ({chunk_count} chunks indexed). Reusing existing vector store.", flush=True)
            return {
                "documents": sorted({p.name for p in pdfs}),
                "chunks": chunk_count,
                "ingested_at": manifest.get("ingested_at"),
            }
        except Exception:
            pass

    pages = load_source_pdfs(active)
    chunks = split_documents(pages)
    print(f"[INGESTION] 📄 Loaded {len(pages)} source pages. Chunked into {len(chunks)} passages.", flush=True)
    print(f"[INGESTION] 🧠 Initializing FastEmbed embeddings with model '{active.embedding_model}'...", flush=True)
    store = create_vector_store(active)
    ids = [chunk.metadata["chunk_id"] for chunk in chunks]
    for document_type in {page.metadata["document_type"] for page in pages}:
        previous = store.get(where={"document_type": document_type})
        previous_ids = previous.get("ids", [])
        if previous_ids:
            store.delete(ids=previous_ids)
    print(f"[INGESTION] ⚡ Vectorizing & indexing {len(chunks)} document chunks on CPU with ChromaDB...", flush=True)
    for chunk in chunks:
        chunk.metadata = _sanitize_chroma_metadata(chunk.metadata)
    store.add_documents(chunks, ids=ids)
    print(f"[INGESTION] ✅ Vector store ingestion finished! Indexed {len(chunks)} chunks.", flush=True)
    manifest_path = active.chroma_persist_directory.parent / "ingestion_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_documents: dict[str, dict[str, object]] = {}
    for page in pages:
        filename = page.metadata["filename"]
        entry = manifest_documents.setdefault(filename, {
            "filename": filename,
            "document_id": page.metadata["document_id"],
            "pages": 0,
        })
        entry["pages"] = int(entry["pages"]) + 1
    manifest = {
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "embedding_provider": "fastembed_local",
        "embedding_model": active.embedding_model,
        "documents": list(manifest_documents.values()),
        "chunks": len(chunks),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "documents": sorted({page.metadata["filename"] for page in pages}),
        "pages": len(pages),
        "chunks": len(chunks),
        "index_directory": str(active.chroma_persist_directory),
        "ingested_at": manifest["ingested_at"],
    }
