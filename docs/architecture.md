# Sistem Mimarisi

Personal RAG Assistant, sorumlulukların net biçimde ayrıldığı (Layered / Clean Architecture) bir backend ve özellik tabanlı (Feature-based) bir Next.js frontend yapısına sahiptir.

## Yüksek Seviye Mimari Diyagramı

```mermaid
flowchart TD
    User["Kullanıcı (Tarayıcı :3010)"] --> FE["Next.js 15 Frontend<br/>features/{assistant,chat,connectors,documents,planner}"]

    FE -->|REST + NDJSON akışı| API["FastAPI API Katmanı (:8010)<br/>api/routers/{chat,chats,documents,connectors,planner,feedback,health}"]

    API --> SVC["Servis Katmanı<br/>services/{chat,ingestion,sync}"]
    API --> PLAN["Planlayıcı Modülü<br/>planner/{commands,store,views,weather}"]

    SVC --> PRIV["Gizlilik & Maskeleme<br/>core/privacy.py"]
    SVC --> CONN["Bağlayıcılar (Connectors)<br/>local, desktop, gmail, drive, outlook, linkedin"]
    SVC --> RAG["RAG Motoru<br/>rag/{engine,query_analysis,retriever,<br/>hybrid,reranker,citations,vector_store}"]

    CFG["YAML Konfigürasyonlar<br/>configs/{rag,llm,prompts}.yaml"] -.-> RAG
    CFG -.-> API

    RAG --> CHROMA[("ChromaDB Vektör Deposu<br/>backend/chroma_db")]
    RAG --> OLLAMA["Yerel Ollama Sunucusu (:11434)<br/>qwen2.5:7b + bge-m3"]

    EVAL["Değerlendirme<br/>evaluation/rag_eval.py + run_eval.py"] -.-> RAG
    EVAL -.-> PRIV
    EVAL -.-> PLAN
```

## Proje Dizin Yapısı

```text
personal-rag-assistant/
├── backend/
│   ├── src/rag_assistant/
│   │   ├── main.py           # FastAPI uygulama fabrikası (create_app)
│   │   ├── api/routers/      # HTTP uç noktaları
│   │   ├── services/         # Sohbet akışı, belge indeksleme, senkron işleri
│   │   ├── rag/              # Arama, cevap üretimi ve kaynakça denetimi
│   │   ├── connectors/       # Gmail, Drive, Outlook, LinkedIn, masaüstü, yerel dosya
│   │   ├── planner/          # Doğal dil görev yönetimi ve hava durumu
│   │   ├── core/             # Ayarlar, loglama, maskeleme, sohbet geçmişi
│   │   └── schemas/          # Pydantic istek/yanıt modelleri
│   ├── configs/              # rag.yaml, llm.yaml, prompts.yaml
│   ├── evaluation/           # Arama/cevap ölçümü ve kural testleri
│   ├── tests/                # unit/, api/, integration/
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/src/
│   ├── app/                  # Next.js App Router
│   ├── features/             # assistant, chat, connectors, documents, planner
│   ├── components/ui/        # Paylaşılan arayüz bileşenleri
│   └── lib/                  # API istemcisi, tipler, sohbet geçmişi
├── docs/                     # MkDocs dokümantasyonu
├── scripts/baslat.ps1        # Windows başlatma betiği
├── Asistani-Baslat.bat       # Tek tıkla açılış
├── tasks.py                  # Geliştirici komutları (Invoke)
└── docker-compose.yaml
```

## RAG Modülleri

| Modül | Sorumluluğu |
| --- | --- |
| `query_analysis.py` | Soruyu `QueryPlan` nesnesine çevirir: kaynak, tarih, konu, adet, gösterim niyeti (routing + rewrite) |
| `retriever.py` | Arama hattını yürütür: aday toplama, fusion, rerank ve özel yollar |
| `vector_store.py` | Parçalama, embedding ve ChromaDB erişimi |
| `hybrid.py` | Türkçe kök biçimli BM25 indeksi ve Reciprocal Rank Fusion |
| `reranker.py` | Cross-encoder ile yeniden sıralama |
| `matching.py`, `mail_selection.py`, `transactions.py` | Dosya adı eşleştirme, önemli e-posta seçimi, sipariş/fatura kayıtları |
| `temporal.py` | "geçen hafta", "mart ayında" gibi ifadeleri tarih aralığına çevirir |
| `context.py`, `passages.py`, `tables.py` | Bulunan parçayı okunacak bölüme genişletir, bağlam bütçesini uygular |
| `sources.py`, `citations.py` | Kaynakça kayıtları ve cevap–kaynak denetimi |
| `engine.py`, `prompts.py`, `listing.py` | Cevap üretimi, token akışı ve model gerektirmeyen listeler |

## Akışlı Sohbet Sekansı

`/api/chat/stream` cevabı satır satır JSON (`application/x-ndjson`) olarak gönderir; her satır bir olaydır
(`meta`, `token`, `final`, `done`, `error`).

```mermaid
sequenceDiagram
    participant U as Kullanıcı
    participant FE as Frontend (ChatWorkspace)
    participant API as FastAPI (/api/chat/stream)
    participant P as Planner
    participant R as SmartRetriever + ChromaDB
    participant O as Ollama (qwen2.5:7b)

    U->>FE: Mesaj gönderir
    FE->>API: POST /api/chat/stream
    API->>P: Görev niyeti var mı?
    alt Görev komutu (ekle/listele/tamamla)
        P-->>API: Planlayıcı yanıtı
        API-->>FE: meta + token + done
    else Bilgi / sohbet sorgusu
        API->>R: Selamlaşma değilse hibrit arama + rerank
        R-->>API: En ilgili parçalar
        API-->>FE: meta (sources)
        API->>O: Async token akışı (num_ctx=4096)
        loop Her token üretildiğinde
            O-->>API: token parçası
            API-->>FE: token
            FE->>U: Hafif akış balonu anlık güncellenir
        end
        API-->>FE: final (kaynakçası denetlenmiş cevap)
        API-->>FE: done
    end
```

## Konfigürasyon Öncelik Sırası

`core/settings.py` aşağıdaki katmanlı öncelik sırasını izler:

En düşük öncelikten en yükseğe:

1. **YAML varsayılanları:** `backend/configs/{rag,llm,prompts}.yaml`
2. **Yerel `.env` dosyası:** `backend/.env`
3. **İşletim sistemi ortam değişkenleri:** Docker / CI / Shell env (en yüksek öncelik)
