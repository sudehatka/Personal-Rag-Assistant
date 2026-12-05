# Kişisel Asistan (Personal RAG Assistant)

Tamamen yerel bilgisayarında çalışan, gizlilik odaklı kişisel RAG asistanı, belge/e-posta arama motoru ve günlük planlayıcı.

## Özellikler

- **%100 Yerel Yapay Zeka:** [Ollama](https://ollama.com/) (`qwen2.5:3b` + `bge-m3`) ve yerel `ChromaDB` vektör veritabanı ile bulut LLM kullanmadan çalışır.
- **Doğal Sohbet + Akışlı Yanıt (Streaming):** Günlük sohbetlerde anlık, belge sorularında kaynakçalı ve kelime kelime akışlı yanıt üretir.
- **Çoklu Veri Kaynağı & Gizlilik Kalkanı:**
  - **Masaüstü Canlı İzleyici:** Masaüstüne eklenen `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md` belgelerini otomatik algılar ve kopya oluşturmadan indeksler.
  - **Gmail & Google Drive:** Salt-okunur OAuth 2.0 + PKCE (`gmail.readonly`, `drive.readonly`), RAM içi ayrıştırma, OTP/2FA dışlama ve hassas veri maskeleme (TCKN, IBAN, kart, API anahtarı, şifre).
  - **Outlook (Microsoft Graph):** Yerel MSAL Device Code akışı ile salt-okunur e-posta senkronizasyonu.
  - **LinkedIn:** Dışa aktarılan `.zip` / `.csv` arşivlerini yerel olarak indeksler.
- **Kişisel Planlayıcı & Hava Durumu:** Günlük/haftalık/aylık yapılacaklar listesi, sohbetten doğal dil ile görev ekleme/sorgulama ve Open-Meteo tabanlı hava durumu kartı.
- **Kalıcı Yerel Sohbet Geçmişi:** Otomatik başlıklı sohbet oturumları yerel diskte saklanır.

## Kurulum

### 1. Ön Gereksinimler
- Python 3.12+
- Node.js 20+
- [Ollama](https://ollama.com/) kurulu ve şu modeller indirilmiş olmalı:
  ```bash
  ollama pull qwen2.5:3b
  ollama pull bge-m3
  ```

### 2. Backend (FastAPI · Port `8010`)
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload
```

> Google (Gmail / Drive) entegrasyonu için Google Cloud Console'dan indirdiğiniz Masaüstü Uygulaması OAuth JSON dosyasını `backend/credentials.json` olarak ekleyin (`.gitignore` tarafından korunur).

### 3. Frontend (Next.js · Port `3010`)
```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Uygulama `http://localhost:3010`, API dokümantasyonu `http://localhost:8010/docs` adresinde açılır.
