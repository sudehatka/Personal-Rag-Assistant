"""RAG değerlendirmesi: elle etiketli küçük bir veri setinde arama ve cevap kalitesini ölçer.

Aynı sorular iki düzende çalıştırılır:
- naive:    retrieve -> read (yalnızca vektör araması)
- advanced: rewrite -> retrieve (vektör + anahtar kelime) -> fusion -> rerank -> read

Arama ölçümleri: recall@k, MRR, mAP. Cevap ölçümleri (--answers): beklenen bilgiyi içerme
(accuracy), kaynakça doğruluğu ve yerel modelin hakemliği (LLM judge).

Kullanım:
    python evaluation/rag_eval.py            # yalnızca arama
    python evaluation/rag_eval.py --answers  # cevap ve kaynakça da ölçülür
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR / "src"))

from langchain_core.documents import Document  # noqa: E402

from rag_assistant.core.settings import Settings  # noqa: E402
from rag_assistant.rag.engine import RAGEngine  # noqa: E402
from rag_assistant.rag.reranker import get_reranker  # noqa: E402
from rag_assistant.rag.retriever import SmartRetriever  # noqa: E402
from rag_assistant.rag.vector_store import VectorStoreManager  # noqa: E402
from rag_assistant.schemas import ChatRequest  # noqa: E402

JUDGE_PROMPT = (
    "Soru: {question}\nDoğru bilgi: {expected}\nVerilen cevap: {answer}\n\n"
    "Verilen cevap doğru bilgiyi içeriyor mu? Yalnızca EVET veya HAYIR yaz."
)


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    return next((1 / rank for rank, doc in enumerate(ranked, 1) if doc in relevant), 0.0)


def average_precision(ranked: list[str], relevant: set[str]) -> float:
    hits, total = 0, 0.0
    for rank, doc in enumerate(ranked, 1):
        if doc in relevant:
            hits += 1
            total += hits / rank
    return total / len(relevant)


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def build_index(cases: dict[str, Any], folder: Path) -> tuple[Settings, VectorStoreManager]:
    app_settings = Settings(DATA_DIR=folder / "data", CHROMA_DB_DIR=folder / "chroma")
    store = VectorStoreManager(app_settings)
    groups = [
        [
            Document(
                page_content=doc["text"],
                metadata={
                    "source_type": doc["source_type"],
                    "category": "genel",
                    "filename": doc["title"],
                    "upload_date": f"{doc['date']}T09:00:00+00:00",
                    "content_hash": hashlib.sha256(doc["id"].encode()).hexdigest(),
                    "sender": doc["sender"] or "",
                },
            )
        ]
        for doc in cases["documents"]
    ]
    store.add_document_groups(groups)
    return app_settings, store


def evaluate(
    cases: dict[str, Any],
    mode: str,
    store: VectorStoreManager,
    app_settings: Settings,
    with_answers: bool,
    k: int,
) -> dict[str, Any]:
    mode_settings = app_settings.model_copy(update={"RAG_MODE": mode})
    retriever = SmartRetriever(
        vector_store=store, app_settings=mode_settings, reranker=get_reranker()
    )
    engine = RAGEngine(vector_store_manager=store, retriever=retriever, app_settings=mode_settings)
    engine.warm_up()
    ids = {hashlib.sha256(d["id"].encode()).hexdigest(): d["id"] for d in cases["documents"]}
    rows: list[dict[str, Any]] = []
    for case in cases["questions"]:
        relevant = set(case["relevant"])
        started = time.perf_counter()
        found = retriever.retrieve(case["query"])
        ranked = _unique([ids[d.metadata["content_hash"]] for d in found.documents])
        row = {
            "id": case["id"],
            "ranked": ranked,
            "recall": recall_at_k(ranked, relevant, k),
            "mrr": reciprocal_rank(ranked, relevant),
            "map": average_precision(ranked, relevant),
            "search_seconds": time.perf_counter() - started,
        }
        if with_answers:
            reply = engine.answer(ChatRequest(query=case["query"]))
            cited = {ids[s.content_hash] for s in reply.sources}
            text = reply.answer.casefold()
            row["answer"] = reply.answer
            row["accuracy"] = float(all(e.casefold() in text for e in case["expected"]))
            row["citation_precision"] = len(cited & relevant) / len(cited) if cited else 0.0
            row["citation_recall"] = len(cited & relevant) / len(relevant)
            verdict = engine._get_or_create_llm(None).invoke(
                JUDGE_PROMPT.format(
                    question=case["query"],
                    expected=", ".join(case["expected"]),
                    answer=reply.answer,
                )
            )
            row["llm_judge"] = float("evet" in str(verdict.content).casefold())
        rows.append(row)
    metrics = [key for key, value in rows[0].items() if isinstance(value, float)]
    return {
        "mode": mode,
        "summary": {m: round(sum(r[m] for r in rows) / len(rows), 3) for m in metrics},
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="RAG arama ve cevap değerlendirmesi")
    parser.add_argument("--cases", type=Path, default=BACKEND_DIR / "evaluation/rag_cases.json")
    parser.add_argument("--mode", choices=["naive", "advanced", "both"], default="both")
    parser.add_argument("--answers", action="store_true", help="Cevapları ve kaynakçayı da ölç")
    parser.add_argument("-k", type=int, default=3, help="recall@k için k")
    parser.add_argument(
        "--output", type=Path, default=BACKEND_DIR / "evaluation/last_rag_report.json"
    )
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    modes = ["naive", "advanced"] if args.mode == "both" else [args.mode]
    with tempfile.TemporaryDirectory(prefix="rag_eval_", ignore_cleanup_errors=True) as folder:
        app_settings, store = build_index(cases, Path(folder))
        results = [
            evaluate(cases, mode, store, app_settings, args.answers, args.k) for mode in modes
        ]

    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    names = list(results[0]["summary"])
    print(f"{len(cases['questions'])} soru, {len(cases['documents'])} belge, k={args.k}")
    print("ölçüm".ljust(20) + "".join(r["mode"].rjust(12) for r in results))
    for name in names:
        print(name.ljust(20) + "".join(f"{r['summary'][name]:12.3f}" for r in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
