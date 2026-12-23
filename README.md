# Kişisel Asistan (Personal RAG Assistant)

Tamamen yerel bilgisayarınızda çalışan, gizlilik odaklı kişisel **RAG (Retrieval-Augmented Generation)** asistanı, belge/e-posta arama motoru ve doğal dil destekli günlük planlayıcı.

## Özellikler

- **%100 Yerel Yapay Zeka:** [Ollama](https://ollama.com/) (`qwen2.5:7b` + `bge-m3`) ve yerel `ChromaDB` vektör veritabanı ile dış bulut LLM servislerine veri göndermeden çalışır.
- **Doğal Sohbet + Akışlı Yanıt (SSE Streaming):** Günlük sohbetlerde vektör aramasını atlayarak anlık, belge sorularında kaynakçalı ve kelime kelime akan yanıt üretir.
- **Çoklu Veri Bağlayıcıları & Gizlilik Kalkanı:**
  - **Masaüstü Canlı İzleyici:** Masaüstüne eklenen `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md` belgelerini otomatik algılar ve kopya oluşturmadan indeksler.
  - **Gmail & Google Drive:** Salt-okunur OAuth 2.0 + PKCE (`gmail.readonly`, `drive.readonly`), RAM içi ayrıştırma, OTP/2FA dışlama ve hassas veri maskeleme (TCKN, IBAN, kart, API anahtarı, şifre).
  - **Outlook (Microsoft Graph):** Yerel MSAL Device Code akışı, salt-okunur e-posta senkronizasyonu ve PII maskeleme.
  - **LinkedIn:** Dışa aktarılan `.zip` / `.csv` arşivlerini yerel olarak indeksler.
- **Kişisel Planlayıcı & Hava Durumu:** Günlük/haftalık/aylık yapılacaklar listesi, sohbetten doğal dil ile görev ekleme/sorgulama ve Open-Meteo hava durumu kartı.
- **Mühendislik Altyapısı:** YAML tabanlı konfigürasyon (`backend/configs/`), recall / MRR / mAP ölçen değerlendirme betiği, Pytest + Ruff + Pre-commit + GitHub Actions CI, Docker Compose ve MkDocs dokümantasyonu.

## Kişisel Asistan Olarak Nasıl Çalışır?

Gmail, Google Drive ve Outlook hesaplarını bağladıktan sonra asistan verilerini kendisi güncel tutar ve
sorularını onlara dayanarak yanıtlar. Yanıtlarda kaynak (e-posta konusu, dosya adı, tarih) gösterilir; kaynakta
bulamadığı konuda tahmin yürütmez.

- **Otomatik senkron:** Bağlı hesaplar varsayılan olarak her 30 dakikada bir arka planda taranır, yalnızca yeni
  e-posta ve belgeler indekslenir. Elle senkron düğmesi de çalışmaya devam eder.
  `AUTO_SYNC_ENABLED` ve `AUTO_SYNC_INTERVAL_MINUTES` ile `.env` üzerinden değiştirilebilir.
- **Gmail ve Outlook ekleri:** E-postalara eklenen PDF, DOCX, PPTX, XLSX, TXT, MD ve CSV dosyaları bellekte okunup
  e-postayla birlikte indekslenir (maskeleme ekler için de geçerlidir). Mesaj başına en fazla 5 ek ve dosya başına
  10 MB okunur (`GMAIL_ATTACHMENT_MAX_MB`, `OUTLOOK_ATTACHMENT_MAX_MB`); `GMAIL_INDEX_ATTACHMENTS=false` /
  `OUTLOOK_INDEX_ATTACHMENTS=false` ile kapatılabilir. Eklerin okunması yalnızca **bundan sonra indekslenen**
  e-postalar için geçerlidir.
- **Outlook'ta gereksiz posta dışlanır:** Gereksiz (Junk) ve Silinmiş Öğeler klasörleri indekslenmez (Gmail'de spam ve
  çöpün dışlanması gibi). `OUTLOOK_EXCLUDE_JUNK_AND_DELETED=false` ile kapatılabilir.
- **Tarih anlayışı:** "geçen hafta gelen mailler", "mart ayındaki faturalar", "son 7 gün", "bugün", "2025 yılında"
  gibi ifadeler belgelerin tarihine göre filtrelenir.
- **Kaynak anlayışı:** "Gmail'deki", "Outlook'taki", "Drive'daki" gibi ifadeler aramayı ilgili kaynağa daraltır;
  "son 12 mail" gibi sorular doğrudan en yeni e-postaları listeler.

Örnek sorular:

```text
Geçen hafta gelen faturalar neler?
Mart ayındaki kira sözleşmesinin ekinde bedel kaç yazıyor?
Drive'daki sunumda yatırım bütçesi nedir?
Son 5 mailimi özetle.
```

## RAG Hattı ve Derste Anlatılan Kavramlar

Her soru aşağıdaki adımlardan geçer; hangi adımların çalıştığı backend günlüğünde `Arama adimlari: ...` satırında
görülür.

| Kavram | Projedeki karşılığı |
| --- | --- |
| Chunking | `rag/vector_store.py`: 800 karakterlik, 150 karakter örtüşen parçalar |
| Embedding | Ollama üzerinde yerel `bge-m3` |
| Vektör veritabanı ve indeksleme | ChromaDB (`rag/vector_store.py`) |
| Metadata ekleme | Kaynak türü, dosya yolu, gönderen, tarih, sayfa, kategori |
| Routing | Soru takvime mi, bir klasör listesine mi, hangi kaynağa mı ait? (`services/chat.py`, `rag/retriever.py`) |
| Rewrite | Takip sorularını önceki turla tamamlama, konu taşımayan kalıpları çıkarma |
| Retrieve (mixed retrieval) | Vektör araması + BM25 anahtar kelime araması + dosya adı eşleştirme |
| Fusion | Sıralamaların Reciprocal Rank Fusion ile birleştirilmesi (`rag/hybrid.py`) |
| Rerank | `BAAI/bge-reranker-v2-m3` cross-encoder (`rag/reranker.py`) |
| Read / Predict | `qwen2.5:7b`, yalnızca bulunan parçalara dayanarak cevaplar (`rag/engine.py`) |
| Memory | Sohbet geçmişi (`core/chat_store.py`) |
| Kaynakça denetimi | Cevaptaki her `[n]` işareti kaynak metinle karşılaştırılır, desteklemeyen kaynak atılır (`rag/citations.py`) |
| İçerik filtresi | Şifre, TCKN, IBAN, kart ve anahtar maskeleme (`core/privacy.py`) |
| İnsan geri bildirimi | Cevap altındaki beğen / beğenme düğmeleri (`/api/feedback`) |
| Değerlendirme | recall@k, MRR, mAP, accuracy, LLM judge (`evaluation/rag_eval.py`) |

`backend/configs/rag.yaml` içinde `rag_mode: naive` yapılırsa yalnızca vektör araması çalışır (Naive RAG:
retrieve → read). Varsayılan `advanced` düzeni rewrite → retrieve → fusion → rerank → read sırasını izler.

## Mimari Yapı

```text
personal-rag-assistant/
├── backend/
│   ├── src/rag_assistant/
│   │   ├── api/routers/      # chat, chats, documents, connectors, planner, health
│   │   ├── services/         # chat, ingestion, sync iş mantığı
│   │   ├── rag/              # engine, retriever, hybrid, reranker, citations, vector_store
│   │   ├── connectors/       # base + gmail, drive, outlook, linkedin, desktop, local
│   │   ├── planner/          # doğal dil görev yöneticisi + hava durumu
│   │   ├── core/             # settings, logging, privacy, feedback, chat_store
│   │   ├── schemas/          # Pydantic istek/yanıt modelleri
│   │   └── main.py           # FastAPI uygulama fabrikası
│   ├── configs/              # rag.yaml, llm.yaml, prompts.yaml
│   ├── tests/                # unit/, api/, integration/
│   ├── evaluation/           # rag_eval.py (arama + cevap), run_eval.py (kurallar)
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/src/
│   ├── app/                  # Next.js App Router
│   ├── features/             # assistant, chat, connectors, documents, planner
│   ├── components/ui/        # Paylaşılan UI bileşenleri
│   └── lib/                  # API istemcisi, tipler, sohbet geçmişi
├── docs/                     # MkDocs dokümantasyonu + Mermaid diyagramları
├── .github/workflows/ci.yaml # GitHub Actions CI
├── docker-compose.yaml
├── mkdocs.yml
├── tasks.py                  # Invoke otomasyon görevleri
└── .pre-commit-config.yaml
```

## Kurulum ve Çalıştırma

> **Windows'ta tek tıkla:** Kurulum bir kez yapıldıktan sonra `Asistani-Baslat.bat` dosyasına çift tıklamak yeterlidir.
> Ollama'yı, backend'i ve arayüzü açar, belgeler belleğe alınınca tarayıcıyı başlatır.

### 1. Ön Gereksinimler

- Python 3.12+
- Node.js 20+
- [Ollama](https://ollama.com/) kurulu ve şu modeller indirilmiş olmalı:
  ```bash
  ollama pull qwen2.5:7b
  ollama pull bge-m3
  ```
  > **Not:** Varsayılan sohbet modeli `qwen2.5:7b` (e-posta sorularında `qwen2.5:3b`'den belirgin daha isabetli).
  > Ekran kartın zayıfsa veya hız önemliyse `backend/configs/llm.yaml` içinde `llm_model: qwen2.5:3b` yapabilirsin.

### 2. Backend (FastAPI · Port `8010`)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
uvicorn rag_assistant.main:app --host 127.0.0.1 --port 8010 --reload
```

> Google (Gmail / Drive) entegrasyonu için Google Cloud Console'dan indirdiğiniz Masaüstü Uygulaması OAuth JSON dosyasını `backend/credentials.json` olarak ekleyin (`.gitignore` tarafından korunur).

### 3. Frontend (Next.js · Port `3010`)

```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

### 4. Docker Compose ile Çalıştırma

```bash
# Host makinedeki yerel Ollama ile
docker compose up --build

# İsteğe bağlı: Container içi Ollama ile
docker compose --profile ollama up --build
```

## Geliştirici Komutları (`tasks.py`)

```bash
inv backend    # FastAPI backend sunucusunu başlatır (:8010)
inv frontend   # Next.js frontend sunucusunu başlatır (:3010)
inv test       # Pytest birim, API ve entegrasyon testlerini çalıştırır
inv lint       # Ruff + TypeScript + ESLint kontrollerini çalıştırır
inv format     # Ruff ile otomatik biçimlendirme yapar
inv eval       # Değerlendirme betiklerini çalıştırır
inv docs       # MkDocs dokümantasyonunu yerel olarak sunar
```

## Önemli Adresler

- **Uygulama Arayüzü:** `http://localhost:3010`
- **API Dokümantasyonu (Swagger):** `http://localhost:8010/docs`
- **Sağlık Kontrolü:** `http://localhost:8010/api/health`
- **Detaylı Dokümantasyon:** `docs/` dizini (`mkdocs.yml`)
