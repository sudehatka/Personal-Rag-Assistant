"""Personal RAG Assistant değerlendirme (evaluation) ve MLflow takip betiği.

Kullanım:
    python evaluation/run_eval.py
    python evaluation/run_eval.py --live
    python evaluation/run_eval.py --no-mlflow --output evaluation/last_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

# src/ paketinin doğrudan çalıştırmada da bulunabilmesi için
BACKEND_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = BACKEND_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from rag_assistant.core.privacy import redact_sensitive_text  # noqa: E402
from rag_assistant.core.settings import settings  # noqa: E402
from rag_assistant.planner.tasks import handle_planner_message, parse_add  # noqa: E402
from rag_assistant.rag.prompts import get_prompt_registry  # noqa: E402


def evaluate_routing(cases: list[dict[str, Any]]) -> dict[str, Any]:
    registry = get_prompt_registry()
    small_talk_hits = 0
    doc_hint_hits = 0
    details: list[dict[str, Any]] = []

    for case in cases:
        query = case["query"]
        pred_st = registry.is_small_talk(query)
        pred_dh = registry.has_doc_hint(query)
        st_ok = pred_st == case["expected_small_talk"]
        dh_ok = pred_dh == case["expected_doc_hint"]
        small_talk_hits += int(st_ok)
        doc_hint_hits += int(dh_ok)
        details.append(
            {
                "id": case["id"],
                "query": query,
                "small_talk_ok": st_ok,
                "doc_hint_ok": dh_ok,
            }
        )

    total = max(len(cases), 1)
    return {
        "small_talk_accuracy": round(small_talk_hits / total, 4),
        "doc_hint_accuracy": round(doc_hint_hits / total, 4),
        "total": len(cases),
        "details": details,
    }


def evaluate_privacy(cases: list[dict[str, Any]]) -> dict[str, Any]:
    passed = 0
    details: list[dict[str, Any]] = []

    for case in cases:
        res = redact_sensitive_text(case["text"])
        redacted = res.text
        counts = res.counts
        contains_ok = all(token in redacted for token in case["must_contain"])
        excludes_ok = all(token not in redacted for token in case["must_not_contain"])
        ok = contains_ok and excludes_ok
        passed += int(ok)
        details.append(
            {
                "id": case["id"],
                "passed": ok,
                "counts": counts,
            }
        )

    total = max(len(cases), 1)
    return {
        "privacy_accuracy": round(passed / total, 4),
        "total": len(cases),
        "details": details,
    }


def evaluate_planner(cases: list[dict[str, Any]]) -> dict[str, Any]:
    handled_hits = 0
    scope_hits = 0
    scope_checked = 0
    details: list[dict[str, Any]] = []

    orig_data_dir = settings.DATA_DIR
    ref_today = date(2026, 4, 15)
    with tempfile.TemporaryDirectory(prefix="rag_eval_planner_") as tmp_dir:
        settings.DATA_DIR = Path(tmp_dir)
        try:
            for case in cases:
                msg = case["message"]
                res = handle_planner_message(msg, today=ref_today)
                handled = res is not None
                updated = bool(res.updated) if res is not None else False
                handled_ok = (
                    handled == case["expected_handled"] and updated == case["expected_updated"]
                )
                handled_hits += int(handled_ok)

                expected_scope = case.get("expected_scope")
                scope_ok = True
                if expected_scope is not None:
                    scope_checked += 1
                    _, scope, _, found = parse_add(msg, ref_today)
                    scope_ok = found and scope == expected_scope
                    scope_hits += int(scope_ok)

                details.append(
                    {
                        "id": case["id"],
                        "handled_ok": handled_ok,
                        "scope_ok": scope_ok,
                    }
                )
        finally:
            settings.DATA_DIR = orig_data_dir

    total = max(len(cases), 1)
    return {
        "planner_intent_accuracy": round(handled_hits / total, 4),
        "planner_scope_accuracy": round(scope_hits / max(scope_checked, 1), 4),
        "total": len(cases),
        "details": details,
    }


def evaluate_live_rag(cases: list[dict[str, Any]]) -> dict[str, Any]:
    from rag_assistant.rag.engine import RAGEngine
    from rag_assistant.rag.vector_store import VectorStoreManager

    vs = VectorStoreManager()
    engine = RAGEngine(vector_store=vs)

    latencies: list[float] = []
    source_matches = 0
    keyword_scores: list[float] = []
    details: list[dict[str, Any]] = []

    for case in cases:
        t0 = time.perf_counter()
        result = engine.answer(case["query"])
        elapsed = time.perf_counter() - t0
        latencies.append(elapsed)

        has_sources = len(result.get("sources", [])) > 0
        source_ok = has_sources == case["expect_sources"]
        source_matches += int(source_ok)

        answer_lower = str(result.get("answer", "")).lower()
        keywords = case.get("expected_keywords", [])
        if keywords:
            kw_score = sum(1 for kw in keywords if kw.lower() in answer_lower) / len(keywords)
            keyword_scores.append(kw_score)
        else:
            kw_score = 1.0

        details.append(
            {
                "id": case["id"],
                "query": case["query"],
                "latency_seconds": round(elapsed, 3),
                "sources_count": len(result.get("sources", [])),
                "source_expectation_ok": source_ok,
                "keyword_recall": round(kw_score, 4),
            }
        )

    total = max(len(cases), 1)
    mean_latency = sum(latencies) / total if latencies else 0.0
    mean_kw = sum(keyword_scores) / len(keyword_scores) if keyword_scores else 1.0
    return {
        "live_mean_latency_seconds": round(mean_latency, 4),
        "live_source_routing_accuracy": round(source_matches / total, 4),
        "live_keyword_recall": round(mean_kw, 4),
        "total": len(cases),
        "details": details,
    }


def log_to_mlflow(
    report: dict[str, Any],
    report_path: Path,
    experiment_name: str,
    tracking_uri: str,
) -> dict[str, Any]:
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    if tracking_uri.startswith("file:"):
        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")

    try:
        import mlflow
    except ImportError:
        return {
            "logged": False,
            "reason": "mlflow paketi yüklü değil (kurmak için: uv pip install mlflow-skinny)",
        }

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment_name)

    with mlflow.start_run(run_name=f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}") as run:
        mlflow.log_params(report["config"])
        mlflow.log_metrics(report["summary_metrics"])
        if report_path.exists():
            mlflow.log_artifact(str(report_path))
        return {
            "logged": True,
            "run_id": run.info.run_id,
            "experiment": experiment_name,
            "tracking_uri": tracking_uri,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Personal RAG Assistant Değerlendirme Koşucusu")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=BACKEND_DIR / "evaluation" / "dataset.json",
        help="Değerlendirme JSON veri seti yolu",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Canlı Ollama + ChromaDB RAG hattını da değerlendir",
    )
    parser.add_argument(
        "--experiment",
        default="personal-rag-assistant-eval",
        help="MLflow deney adı",
    )
    parser.add_argument(
        "--tracking-uri",
        default=(BACKEND_DIR / "mlruns").resolve().as_uri(),
        help="MLflow tracking URI (varsayılan: backend/mlruns)",
    )
    parser.add_argument(
        "--no-mlflow",
        action="store_true",
        help="MLflow kaydını atla",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_DIR / "evaluation" / "last_report.json",
        help="Değerlendirme raporunun yazılacağı JSON dosyası",
    )
    args = parser.parse_args()

    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))

    routing_res = evaluate_routing(dataset.get("routing_cases", []))
    privacy_res = evaluate_privacy(dataset.get("privacy_cases", []))
    planner_res = evaluate_planner(dataset.get("planner_cases", []))

    summary_metrics: dict[str, float] = {
        "routing_small_talk_accuracy": routing_res["small_talk_accuracy"],
        "routing_doc_hint_accuracy": routing_res["doc_hint_accuracy"],
        "privacy_accuracy": privacy_res["privacy_accuracy"],
        "planner_intent_accuracy": planner_res["planner_intent_accuracy"],
        "planner_scope_accuracy": planner_res["planner_scope_accuracy"],
    }

    sections: dict[str, Any] = {
        "routing": routing_res,
        "privacy": privacy_res,
        "planner": planner_res,
    }

    if args.live:
        live_res = evaluate_live_rag(dataset.get("live_rag_cases", []))
        sections["live_rag"] = live_res
        summary_metrics["live_mean_latency_seconds"] = live_res["live_mean_latency_seconds"]
        summary_metrics["live_source_routing_accuracy"] = live_res["live_source_routing_accuracy"]
        summary_metrics["live_keyword_recall"] = live_res["live_keyword_recall"]

    overall_offline = round(
        (
            summary_metrics["routing_small_talk_accuracy"]
            + summary_metrics["routing_doc_hint_accuracy"]
            + summary_metrics["privacy_accuracy"]
            + summary_metrics["planner_intent_accuracy"]
            + summary_metrics["planner_scope_accuracy"]
        )
        / 5.0,
        4,
    )
    summary_metrics["overall_offline_score"] = overall_offline

    report: dict[str, Any] = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "dataset": str(args.dataset),
        "live_mode": args.live,
        "config": {
            "llm_model": settings.LLM_MODEL,
            "embedding_model": settings.EMBEDDING_MODEL,
            "llm_num_ctx": settings.LLM_NUM_CTX,
            "chunk_size": settings.CHUNK_SIZE,
            "chunk_overlap": settings.CHUNK_OVERLAP,
            "retrieval_k": settings.RETRIEVAL_K,
            "default_max_distance": settings.DEFAULT_MAX_DISTANCE,
            "broad_max_distance": settings.BROAD_MAX_DISTANCE,
        },
        "summary_metrics": summary_metrics,
        "sections": sections,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    mlflow_status: dict[str, Any] = {"logged": False, "reason": "skipped"}
    if not args.no_mlflow:
        mlflow_status = log_to_mlflow(report, args.output, args.experiment, args.tracking_uri)

    print("=== Personal RAG Assistant Evaluation Summary ===")
    for k, v in summary_metrics.items():
        print(f"  {k}: {v}")
    print(f"  report_saved: {args.output}")
    print(f"  mlflow: {mlflow_status}")

    return 0 if overall_offline >= 0.95 else 1


if __name__ == "__main__":
    raise SystemExit(main())
