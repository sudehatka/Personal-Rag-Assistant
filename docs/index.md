# Personal RAG Assistant

**Personal RAG Assistant**, tüm kişisel belge, e-posta, bulut dosyası ve günlük planlarınızı **%100 yerel** çalışan LLM ve vektör veritabanı üzerinde sorgulamanızı sağlayan modern bir **Retrieval-Augmented Generation (RAG)** uygulamasıdır.

## Temel Özellikler

- **Tamamen Yerel Yapay Zeka:** Ollama üzerinde çalışan `qwen2.5:3b` (sohbet) ve `bge-m3` (çok dilli gömme) modelleriyle verileriniz dış bulut LLM servislerine gönderilmez.
- **Gerçek Zamanlı Token Akışı (SSE):** Cevaplar üretilirken kelime kelime akar; düşük TTFT (Time-to-First-Token) için başlangıçta GPU ön ısıtması (prewarm) yapılır.
- **Çoklu Veri Bağlayıcıları:** Yerel dosyalar (PDF, DOCX, PPTX, XLSX, CSV, TXT, MD), canlı Masaüstü klasör izleyici, Gmail, Google Drive, Outlook ve LinkedIn arşivi.
- **Gizlilik Katmanı:** İndeksleme öncesi T.C. Kimlik No (checksum doğrulamalı), IBAN (mod-97), kredi kartı (Luhn), API anahtarı, PEM özel anahtar ve OTP/doğrulama e-postaları otomatik maskelenir veya filtrelenir.
- **Doğal Dil Planlayıcı:** Sohbetten doğrudan görev ekleme, listeleme ve tamamlama (*"yarın saat 15:00'te doktora gitmem lazım"*).
- **Üretim Seviyesi Mühendislik:** YAML konfigürasyon yönetimi, Prometheus `/metrics`, MLflow değerlendirme hattı, Pytest + Ruff + Pre-commit + GitHub Actions CI ve Docker Compose desteği.

## Hızlı Başlangıç

### 1. Ön Gereksinimler

- Python 3.12+
- Node.js 20+
- [Ollama](https://ollama.com/) (`qwen2.5:3b` ve `bge-m3` modelleri indirilmiş)

```bash
ollama pull qwen2.5:3b
ollama pull bge-m3
```

### 2. Yerel Geliştirme

```bash
# Backend (Port 8010)
cd backend
uvicorn rag_assistant.main:app --host 127.0.0.1 --port 8010 --reload

# Frontend (Port 3010)
cd frontend
npm install
npm run dev
```

veya Invoke görev koşucusu ile:

```bash
inv backend
inv frontend
inv test
inv lint
inv eval
```

### 3. Docker Compose ile Çalıştırma

```bash
docker compose up --build
```

- **Arayüz:** `http://localhost:3010`
- **API / Swagger:** `http://localhost:8010/docs`
- **Prometheus Metrikleri:** `http://localhost:8010/metrics`
