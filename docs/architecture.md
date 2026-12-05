# Sistem Mimarisi

Personal RAG Assistant, sorumlulukların net biçimde ayrıldığı (Layered / Clean Architecture) bir backend ve özellik tabanlı (Feature-based) bir Next.js frontend yapısına sahiptir.

## Yüksek Seviye Mimari Diyagramı

```mermaid
flowchart TD
    User["Kullanıcı (Tarayıcı :3010)"] --> FE["Next.js 15 Frontend<br/>features/{assistant,chat,connectors,documents,planner}"]

    FE -->|REST + SSE Stream| API["FastAPI API Katmanı (:8010)<br/>api/routers/{chat,chats,documents,connectors,planner,health}"]

    API --> SVC["Servis Katmanı<br/>services/{chat,ingestion,sync}"]
    API --> PLAN["Planlayıcı Modülü<br/>planner/{tasks,weather}"]
    API --> METRICS["Prometheus /metrics<br/>core/metrics.py"]

    SVC --> PRIV["Gizlilik & Maskeleme<br/>core/privacy.py"]
    SVC --> CONN["Bağlayıcılar (Connectors)<br/>local, desktop, gmail, drive, outlook, linkedin"]
    SVC --> RAG["RAG Motoru<br/>rag/{engine,retriever,vector_store,prompts}"]

    CFG["YAML Konfigürasyonlar<br/>configs/{rag,llm,prompts}.yaml"] -.-> RAG
    CFG -.-> API

    RAG --> CHROMA[("ChromaDB Vektör Deposu<br/>backend/chroma_db")]
    RAG --> OLLAMA["Yerel Ollama Sunucusu (:11434)<br/>qwen2.5:3b + bge-m3"]

    EVAL["Değerlendirme & MLflow<br/>evaluation/run_eval.py"] -.-> RAG
    EVAL -.-> PRIV
    EVAL -.-> PLAN
```

## Proje Dizin Yapısı

```text
personal-rag-assistant/
├── backend/
│   ├── src/rag_assistant/
│   │   ├── api/routers/      # HTTP uç noktaları (chat, chats, documents, connectors, planner, health)
│   │   ├── services/         # İş mantığı (chat, ingestion, sync)
│   │   ├── rag/              # RAG çekirdeği (engine, retriever, vector_store, prompts)
│   │   ├── connectors/       # Veri kaynakları (base, local, desktop, gmail, drive, outlook, linkedin)
│   │   ├── planner/          # Doğal dil görev yöneticisi ve hava durumu
│   │   ├── core/             # settings, logging, privacy, metrics, chat_store
│   │   ├── schemas/          # Pydantic istek/yanıt şemaları
│   │   └── main.py           # FastAPI uygulama fabrikası (create_app)
│   ├── configs/              # rag.yaml, llm.yaml, prompts.yaml
│   ├── tests/                # unit/, api/, integration/
│   ├── evaluation/           # dataset.json + run_eval.py (MLflow)
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/src/
│   ├── app/                  # Next.js App Router (layout, page, globals.css)
│   ├── features/             # assistant, chat, connectors, documents, planner
│   ├── components/ui/        # Paylaşılan UI bileşenleri
│   └── lib/                  # API istemcisi, tipler, sohbet geçmişi
├── docs/                     # MkDocs dokümantasyonu
├── .github/workflows/ci.yaml # GitHub Actions CI
├── docker-compose.yaml
├── tasks.py                  # Invoke otomasyon görevleri
└── .pre-commit-config.yaml
```

## Akışlı Sohbet (SSE Streaming) Sekansı

```mermaid
sequenceDiagram
    participant U as Kullanıcı
    participant FE as Frontend (ChatWorkspace)
    participant API as FastAPI (/api/chat/stream)
    participant P as Planner
    participant R as SmartRetriever + ChromaDB
    participant O as Ollama (qwen2.5:3b)

    U->>FE: Mesaj gönderir
    FE->>API: POST /api/chat/stream
    API->>P: Görev niyeti var mı?
    alt Görev komutu (ekle/listele/tamamla)
        P-->>API: Planlayıcı yanıtı
        API-->>FE: SSE meta + token + done
    else Bilgi / sohbet sorgusu
        API->>R: Small-talk değilse vektör araması
        R-->>API: Mesafe eşiğinden geçen parçalar (chunks)
        API-->>FE: SSE event: meta (sources)
        API->>O: Async token akışı (num_ctx=2048)
        loop Her token üretildiğinde
            O-->>API: token parçası
            API-->>FE: SSE event: token
            FE->>U: Hafif akış balonu anlık güncellenir
        end
        API-->>FE: SSE event: done (total_seconds, ttft)
    end
```

## Konfigürasyon Öncelik Sırası

`core/settings.py` aşağıdaki katmanlı öncelik sırasını izler:

1. **YAML varsayılanları:** `backend/configs/{rag,llm,prompts}.yaml`
2. **Yerel `.env` dosyası:** `backend/.env`
3. **İşletim sistemi ortam değişkenleri:** Docker / CI / Shell env (en yüksek öncelik)
