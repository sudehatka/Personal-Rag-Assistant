# Kişisel Asistan (Personal RAG Assistant)

Tamamen yerel bilgisayarınızda çalışan, gizlilik odaklı kişisel **RAG (Retrieval-Augmented Generation)** asistanı, belge/e-posta arama motoru ve doğal dil destekli günlük planlayıcı.

## Özellikler

- **Yerel çalışan modeller:** [Ollama](https://ollama.com/) (`qwen2.5:7b` + `bge-m3`) ve yerel `ChromaDB` vektör veritabanı kullanılır; belgeler ve sorular bulut LLM servislerine gönderilmez.
- **Doğal Sohbet + Akışlı Yanıt:** Günlük sohbetlerde vektör aramasını atlayarak anlık, belge sorularında kaynakçalı yanıtı kelime kelime (NDJSON akışı) gönderir.
- **Veri bağlayıcıları ve gizlilik:**
  - **Masaüstü Canlı İzleyici:** Masaüstüne eklenen `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md` belgelerini otomatik algılar ve kopya oluşturmadan indeksler.
  - **Gmail & Google Drive:** Salt-okunur OAuth 2.0 + PKCE (`gmail.readonly`, `drive.readonly`), RAM içi ayrıştırma, OTP/2FA dışlama ve hassas veri maskeleme (TCKN, IBAN, kart, API anahtarı, şifre).
  - **Outlook (Microsoft Graph):** Yerel MSAL Device Code akışı, salt-okunur e-posta senkronizasyonu ve PII maskeleme.
  - **LinkedIn:** Dışa aktarılan `.zip` / `.csv` arşivlerini yerel olarak indeksler.
- **Kaynakça denetimi:** Cevabın altındaki her kaynak, dayandığı metin parçası ve bağlantısıyla gösterilir.
- **Kişisel Planlayıcı & Hava Durumu:** Günlük/haftalık/aylık yapılacaklar listesi, sohbetten doğal dil ile görev ekleme/sorgulama ve Open-Meteo hava durumu kartı.
- **Geliştirme altyapısı:** YAML tabanlı konfigürasyon (`backend/configs/`), recall / MRR / mAP ölçen değerlendirme betiği, Pytest + Ruff + Pre-commit + GitHub Actions CI, Docker Compose ve MkDocs dokümantasyonu.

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

## Mimari

```mermaid
flowchart LR
    UI["Next.js arayüzü"] -->|"REST + NDJSON akışı"| API["FastAPI"]
    API --> PLAN["Planlayıcı"]
    API --> RAG["RAG hattı"]
    SRC["Gmail · Drive · Outlook<br/>LinkedIn · masaüstü"] --> MASK["Maskeleme<br/>parçalama"] --> DB[("ChromaDB")]
    RAG --> DB
    RAG --> LLM["Ollama<br/>qwen2.5:7b · bge-m3"]
```

### Soru cevaplama hattı

```text
soru → routing → rewrite → retrieve (vektör + BM25 + dosya adı) → fusion (RRF)
     → rerank (cross-encoder) → read (LLM) → kaynakça denetimi → cevap
```

| Adım | Gerçekleştirim |
| --- | --- |
| Parçalama | 800 karakterlik, 150 karakter örtüşen parçalar; kaynak türü, dosya yolu, gönderen, tarih ve sayfa bilgisi eklenir |
| Embedding ve indeks | Ollama üzerinde `bge-m3`, ChromaDB |
| Routing | Soru takvime mi, klasör listesine mi, hangi kaynağa mı ait? |
| Rewrite | Takip soruları önceki turla tamamlanır, konu taşımayan kalıplar çıkarılır |
| Retrieve | Vektör araması, BM25 anahtar kelime araması ve dosya adı eşleştirme birlikte çalışır |
| Fusion | Sıralamalar ağırlıklı Reciprocal Rank Fusion ile birleştirilir |
| Rerank | `BAAI/bge-reranker-v2-m3` soru ile parçayı birlikte okuyup puanlar |
| Read | `qwen2.5:7b` yalnızca seçilen parçalara dayanarak cevaplar |
| Kaynakça denetimi | Cevap cümleleri kaynak metinle karşılaştırılır, cevabı desteklemeyen kaynak listeden çıkarılır |

Çalışan adımlar backend günlüğünde `Arama adımları: ...` satırında görülür. `backend/configs/rag.yaml` içinde
`rag_mode: naive` seçilirse yalnızca vektör araması çalışır; iki düzen aynı sorularla karşılaştırılabilir.

### Ölçüm

`evaluation/rag_eval.py`, kurgusal 21 belge ve elle etiketlenmiş 21 soru üzerinde (k=3):

| Ölçüm | Naive RAG | Advanced RAG |
| --- | --- | --- |
| recall@3 | 0,905 | 1,000 |
| MRR | 0,905 | 1,000 |
| mAP | 0,905 | 1,000 |

Veri seti küçüktür; sayılar kesin başarı oranını değil, iki düzen arasındaki farkı gösterir.
`--answers` seçeneği cevap doğruluğunu ve kaynakça isabetini de ölçer.

## Proje Yapısı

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

`backend/src/rag_assistant/rag/` içindeki modüller:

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

Ayrıntılar: [mimari](docs/architecture.md) · [bağlayıcılar](docs/connectors.md) ·
[gizlilik](docs/privacy-and-security.md) · [değerlendirme](docs/evaluation-and-observability.md)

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
  > Yeniden sıralama modeli (`BAAI/bge-reranker-v2-m3`) ilk çalıştırmada Hugging Face'ten indirilir.
  > Ekran kartın zayıfsa veya hız önemliyse `backend/configs/llm.yaml` içinde `llm_model: qwen2.5:3b` yapabilirsin.

Projeyi indir:

```bash
git clone https://github.com/sudehatka/Personal-Rag-Assistant.git
cd Personal-Rag-Assistant
```

Komutlar Windows içindir. macOS ve Linux'ta `copy` yerine `cp`, `.venv\Scripts\activate` yerine
`source .venv/bin/activate` kullan.

### 2. Backend (FastAPI · Port `8010`)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
uvicorn rag_assistant.main:app --host 127.0.0.1 --port 8010 --reload
```

Sunucu açık kalsın, sonraki adım için proje klasöründe yeni bir terminal aç.

### 3. Frontend (Next.js · Port `3010`)

```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Tarayıcıda `http://localhost:3010` adresini aç. Asistan boş başlar: masaüstündeki belgeleri kendisi okur,
e-posta ve Drive için hesaplarını arayüzden bağlarsın. Veriler yalnızca kendi bilgisayarında tutulur.

#### Gmail ve Google Drive'ı bağlama (isteğe bağlı)

Her kullanıcı kendi Google izin dosyasını oluşturur:

1. [Google Cloud Console](https://console.cloud.google.com/)'da bir proje aç, **Gmail API** ve **Google Drive API**'yi etkinleştir.
2. OAuth izin ekranını **External** olarak oluştur ve kendi Gmail adresini test kullanıcısı olarak ekle.
3. **Credentials → Create credentials → OAuth client ID** adımında tür olarak **Desktop app** seç.
4. İndirdiğin JSON dosyasını `backend/credentials.json` adıyla kaydet. Bu dosya `.gitignore` ile korunur, kimseyle paylaşma.
5. Arayüzde Google bağlantısını açıp hesabına izin ver. İzinler salt okunurdur.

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

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile yayımlanır.
