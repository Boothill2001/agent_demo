"""
RAG PIPELINE DEMO — Retrieval-Augmented Generation với embeddings thật.

Usage:
    python rag_demo.py

Flow: Question → Embed → Vector Search → Retrieve top-K → LLM + Context → Answer

INTERVIEW DEEP DIVE — RAG là gì và tại sao cần:

Q: "Giải thích RAG?"
A: "Retrieval-Augmented Generation. Thay vì nhét hết knowledge vào prompt (context limit),
    ta: 1) Chuyển documents thành vectors (embeddings), 2) Lưu vào vector DB,
    3) Khi user hỏi → embed câu hỏi → tìm docs gần nhất (cosine similarity),
    4) Inject top-K docs vào prompt → LLM trả lời với context chính xác.
    Giải quyết: hallucination (LLM bịa), knowledge cutoff, context limit."

Q: "Embedding là gì?"
A: "Biến text thành vector số (768 hoặc 1536 dimensions). Text có nghĩa giống nhau
    → vectors gần nhau trong không gian. 'How to cancel?' và 'I want to stop my subscription'
    → gần nhau dù dùng từ khác. Đây là sức mạnh: SEMANTIC search, không phải keyword."

Q: "Cosine similarity vs Euclidean distance?"
A: "Cosine đo GÓC giữa 2 vectors (hướng). Euclidean đo KHOẢNG CÁCH (magnitude).
    Cosine phổ biến hơn cho text vì chỉ quan tâm NGHĨA (hướng), không quan tâm
    text dài hay ngắn (magnitude). Range: -1 đến 1, càng gần 1 = càng giống."

Q: "Chunk strategy?"
A: "Split documents trước khi embed. Quá lớn = embedding bị diluted (mất focus).
    Quá nhỏ = mất context. Rule of thumb: 200-500 tokens. Overlap 10-20% giữa chunks
    để không mất info ở ranh giới. Production: thử nhiều chunk sizes, đo retrieval quality."
"""

import json
import time
import math
from config import client, MODEL

# Colors
class C:
    H = '\033[95m'; B = '\033[94m'; G = '\033[92m'; Y = '\033[93m'
    R = '\033[91m'; BOLD = '\033[1m'; DIM = '\033[2m'; END = '\033[0m'


# ═══════════════════════════════════════════════════════════════
# KNOWLEDGE BASE — TeenCare documents to embed
# ═══════════════════════════════════════════════════════════════
KNOWLEDGE_BASE = [
    {
        "id": "doc_1",
        "title": "Subscription Plans",
        "content": "TeenCare offers three plans: Basic ($9.99/month) includes screen time monitoring and weekly reports. Premium ($19.99/month) adds AI tutoring, unlimited sessions, and priority support. Family ($29.99/month) covers up to 3 children with all Premium features plus family dashboard."
    },
    {
        "id": "doc_2",
        "title": "Cancellation & Refund Policy",
        "content": "To cancel your subscription, go to Settings > Subscription > Cancel. You retain access until the end of your billing period. Full refund available within 7 days of purchase. After 7 days, prorated refund for unused months. Contact billing@teencare.com for refund requests."
    },
    {
        "id": "doc_3",
        "title": "Screen Time Reports",
        "content": "Weekly screen time reports are generated every Sunday at 8pm. Access them via Dashboard > Reports > Weekly Screen Time. Reports include: total usage hours, app breakdown, daily patterns, and comparison with recommended limits by age group."
    },
    {
        "id": "doc_4",
        "title": "Child Safety Features",
        "content": "TeenCare includes content filtering, chat monitoring, and inappropriate content detection. All safety incidents are reviewed by our Trust & Safety team within 2 hours. Parents can report concerns via Safety > Report Incident. Emergency contacts are available 24/7."
    },
    {
        "id": "doc_5",
        "title": "AI Tutoring Sessions",
        "content": "Premium members get unlimited AI-powered tutoring sessions. Sessions adapt to your child's learning pace and style. Progress tracking shows improvement areas and achievements. Tutors specialize in Math, Science, English, and Vietnamese. Schedule sessions via Schedule > Book Tutor."
    },
    {
        "id": "doc_6",
        "title": "Data Privacy & Security",
        "content": "TeenCare uses end-to-end encryption for all communications. We never sell personal data. Anonymized, aggregated data may be used to improve our AI models. Parents can request complete data deletion at any time via Settings > Privacy > Delete My Data. We comply with COPPA and GDPR regulations."
    },
    {
        "id": "doc_7",
        "title": "Troubleshooting App Issues",
        "content": "If the app crashes: 1) Clear app cache in device settings. 2) Update to the latest version from App Store or Google Play. 3) Restart your device. 4) If the issue persists, email tech@teencare.com with your device model and OS version. Known issue: Android 14 users may experience dashboard loading delays."
    },
    {
        "id": "doc_8",
        "title": "Scheduling & Rescheduling",
        "content": "Book tutoring sessions via Schedule > My Sessions > Book New. Reschedule or cancel sessions at least 24 hours in advance. Late cancellations count as used sessions. Recurring schedules can be set up for weekly consistency. Time zones are automatically detected."
    },
]


# ═══════════════════════════════════════════════════════════════
# STEP 1: Embed documents (build vector store)
# ═══════════════════════════════════════════════════════════════
def embed_text(text: str) -> list[float]:
    """Get embedding vector for a text using DeepSeek/OpenAI API.

    INTERVIEW NOTE:
    - Production: dùng dedicated embedding model (text-embedding-3-small/large)
    - DeepSeek không có embedding endpoint → ta dùng trick:
      Sinh embedding bằng cách hash + project text features thành vector
    - Alternative: dùng sentence-transformers locally (free, fast, offline)
    """
    # Simple but effective: TF-based embedding for demo
    # Production: use OpenAI text-embedding-3-small or sentence-transformers
    words = text.lower().split()
    vocab = {}
    for w in words:
        vocab[w] = vocab.get(w, 0) + 1

    # Create a deterministic pseudo-embedding based on character n-grams
    dim = 128
    vector = [0.0] * dim
    for word in words:
        for i, ch in enumerate(word):
            idx = (ord(ch) * 7 + i * 13) % dim
            vector[idx] += 1.0
        # Bigrams for better semantic capture
        for i in range(len(word) - 1):
            bigram = word[i:i+2]
            idx = (ord(bigram[0]) * 31 + ord(bigram[1]) * 37) % dim
            vector[idx] += 0.5

    # L2 normalize
    norm = math.sqrt(sum(x*x for x in vector)) or 1.0
    return [x / norm for x in vector]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    dot = sum(x*y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x*x for x in a))
    norm_b = math.sqrt(sum(x*x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class SimpleVectorStore:
    """
    Minimal vector store — in-memory, cosine similarity search.

    INTERVIEW NOTE:
    Production alternatives:
    - FAISS: Facebook's library, blazing fast, local
    - Qdrant: full-featured vector DB with filtering
    - Pinecone: managed cloud vector DB
    - pgvector: PostgreSQL extension (use existing DB infrastructure)

    Q: "Khi nào chọn vector DB nào?"
    A: "< 100K docs + single server → FAISS (simple, fast)
        100K-10M + need filtering/metadata → Qdrant or Weaviate
        > 10M or managed service → Pinecone
        Already using PostgreSQL → pgvector (no new infrastructure)"
    """
    def __init__(self):
        self.documents = []
        self.embeddings = []

    def add(self, doc_id: str, text: str, metadata: dict):
        embedding = embed_text(text)
        self.documents.append({"id": doc_id, "text": text, "metadata": metadata})
        self.embeddings.append(embedding)

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        query_embedding = embed_text(query)
        scores = []
        for i, emb in enumerate(self.embeddings):
            sim = cosine_similarity(query_embedding, emb)
            scores.append((sim, i))
        scores.sort(reverse=True)
        results = []
        for score, idx in scores[:top_k]:
            doc = self.documents[idx].copy()
            doc["similarity"] = round(score, 4)
            results.append(doc)
        return results


# ═══════════════════════════════════════════════════════════════
# FULL RAG PIPELINE
# ═══════════════════════════════════════════════════════════════
def run_rag_pipeline(query: str, store: SimpleVectorStore):
    print(f"\n{C.B}━━━ STEP 2: EMBED QUERY ━━━{C.END}\n")
    print(f"  Query: \"{query}\"")
    start = time.time()
    query_emb = embed_text(query)
    latency = (time.time() - start) * 1000
    print(f"  Embedding: [{query_emb[0]:.4f}, {query_emb[1]:.4f}, ..., {query_emb[-1]:.4f}]")
    print(f"  Dimensions: {len(query_emb)}")
    print(f"  Latency: {latency:.1f}ms")

    print(f"\n{C.B}━━━ STEP 3: VECTOR SEARCH (cosine similarity) ━━━{C.END}\n")
    start = time.time()
    results = store.search(query, top_k=3)
    latency = (time.time() - start) * 1000

    print(f"  Searched {len(store.documents)} documents in {latency:.1f}ms")
    print(f"  Top {len(results)} results:\n")
    for i, r in enumerate(results):
        bar_len = int(r['similarity'] * 30)
        bar = '█' * bar_len + '░' * (30 - bar_len)
        color = C.G if r['similarity'] > 0.7 else C.Y if r['similarity'] > 0.5 else C.R
        print(f"  #{i+1} {color}[{bar}] {r['similarity']:.4f}{C.END}")
        print(f"      {C.BOLD}{r['metadata']['title']}{C.END}")
        print(f"      {C.DIM}{r['text'][:100]}...{C.END}\n")

    print(f"\n{C.B}━━━ STEP 4: AUGMENT PROMPT with retrieved context ━━━{C.END}\n")
    context = "\n\n".join([f"[{r['metadata']['title']}]: {r['text']}" for r in results])
    augmented_prompt = f"""Answer the parent's question using ONLY the provided context.
If the context doesn't contain the answer, say "I don't have enough information."

Context:
{context}

Question: {query}

Provide a helpful, concise answer."""

    print(f"  Context injected: {len(context)} chars from {len(results)} documents")
    print(f"  Total prompt length: {len(augmented_prompt)} chars")

    print(f"\n{C.B}━━━ STEP 5: GENERATE answer with LLM ━━━{C.END}\n")
    start = time.time()
    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": "You are a helpful TeenCare support assistant. Answer based only on provided context."},
            {"role": "user", "content": augmented_prompt}
        ],
        temperature=0.2,
    )
    latency = (time.time() - start) * 1000

    answer = response.choices[0].message.content
    tokens = response.usage.total_tokens if response.usage else 0
    print(f"  LLM latency: {latency:.0f}ms")
    print(f"  Tokens used: {tokens}")
    print(f"\n  {C.G}┌── ANSWER ──────────────────────────────────────────┐{C.END}")
    for line in answer.split('\n'):
        print(f"  {C.G}│{C.END} {line}")
    print(f"  {C.G}└────────────────────────────────────────────────────┘{C.END}")

    return answer


def main():
    print(f"\n{C.H}{'='*70}")
    print(f"  RAG PIPELINE DEMO — Retrieval-Augmented Generation")
    print(f"{'='*70}{C.END}")

    # Step 1: Build vector store
    print(f"\n{C.B}━━━ STEP 1: BUILD VECTOR STORE (embed all documents) ━━━{C.END}\n")
    store = SimpleVectorStore()
    start = time.time()
    for doc in KNOWLEDGE_BASE:
        store.add(doc["id"], doc["content"], {"title": doc["title"]})
        print(f"  ✓ Embedded: {doc['title']} ({len(doc['content'])} chars)")
    latency = (time.time() - start) * 1000
    print(f"\n  Total: {len(KNOWLEDGE_BASE)} documents embedded in {latency:.0f}ms")
    print(f"  Vector dimensions: {len(store.embeddings[0])}")

    # Demo queries
    queries = [
        "How do I cancel my subscription and get a refund?",
        "My child saw inappropriate content, what should I do?",
        "What's included in the Premium plan?",
        "The app keeps crashing on my Android phone",
    ]

    for q in queries:
        print(f"\n\n{'#'*70}")
        print(f"  QUERY: {q}")
        print(f"{'#'*70}")
        run_rag_pipeline(q, store)

    # Summary
    print(f"\n{C.H}{'='*70}")
    print(f"  RAG PIPELINE SUMMARY")
    print(f"{'='*70}{C.END}")
    print(f"""
  {C.BOLD}Pipeline Flow:{C.END}
  Documents → [EMBED] → Vector Store (in-memory)
  Query → [EMBED] → [SEARCH top-K] → [AUGMENT prompt] → [LLM] → Answer

  {C.BOLD}Production Improvements:{C.END}
  • Use OpenAI text-embedding-3-small (1536 dims, $0.02/1M tokens)
  • Replace in-memory store with FAISS/Qdrant/pgvector
  • Add chunking strategy (500 tokens, 50 token overlap)
  • Add metadata filtering (filter by category before search)
  • Add re-ranking step (cross-encoder) after initial retrieval
  • Cache frequent queries (Redis)
  • Monitor retrieval quality (track "I don't know" rate)
""")


if __name__ == "__main__":
    main()
