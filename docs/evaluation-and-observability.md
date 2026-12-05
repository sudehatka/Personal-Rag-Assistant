# Değerlendirme ve Gözlemlenebilirlik

## Prometheus Metrikleri (`/metrics`)

Backend uygulaması, Prometheus uyumlu metrikleri `GET /metrics` adresinden sunar (`rag_assistant/core/metrics.py`):

| Metrik Adı | Tür | Açıklama |
| --- | --- | --- |
| `rag_http_requests_total` | Counter | Yöntem, yol ve durum koduna göre HTTP istek sayısı |
| `rag_http_request_duration_seconds` | Histogram | HTTP uç noktası yanıt süresi dağılımı |
| `rag_chat_requests_total` | Counter | Sohbet istekleri (`stream` / `sync`, `rag` / `general` / `planner`) |
| `rag_llm_ttft_seconds` | Histogram | İlk token üretim süresi (Time-To-First-Token) |
| `rag_documents_ingested_total` | Counter | Bağlayıcı türüne göre indekslenen belge sayısı |
| `rag_indexed_chunks_total` | Gauge | ChromaDB içindeki aktif vektör parçası sayısı |

## Otomatik Değerlendirme ve MLflow Takibi

`backend/evaluation/run_eval.py` betiği, hem deterministik çevrimdışı kontrolleri (yönlendirme, gizlilik maskeleme, planlayıcı niyet çıkarımı) hem de opsiyonel canlı RAG hattını (`--live`) ölçer ve sonuçları **MLflow** üzerine kaydeder.

### Çalıştırma

```bash
# Çevrimdışı değerlendirme + MLflow kaydı (varsayılan: backend/mlruns)
cd backend
python evaluation/run_eval.py

# Canlı Ollama + ChromaDB RAG değerlendirmesi
python evaluation/run_eval.py --live

# CI ortamında MLflow olmadan hızlı doğrulama
python evaluation/run_eval.py --no-mlflow
```

### MLflow Arayüzünü Başlatma

Docker Compose üzerinden MLflow profilini ayağa kaldırabilirsiniz:

```bash
docker compose --profile mlflow up -d
# Ardından tarayıcıda: http://localhost:5000
```

## Sürekli Entegrasyon (CI)

`.github/workflows/ci.yaml` her `push` ve `pull_request` işleminde iki paralel iş çalıştırır:

1. **Backend:** `ruff check`, `ruff format --check`, `pytest` ve `python evaluation/run_eval.py --no-mlflow`
2. **Frontend:** `npx tsc --noEmit`, `npm run lint` ve `npm run build`
