# Veri Bağlayıcıları (Connectors)

Tüm veri kaynakları `rag_assistant.connectors.base.BaseConnector` soyut arayüzünü uygular ve `SyncService` üzerinden tek tip `IngestionService` hattına akar.

## Desteklenen Kaynaklar

| Bağlayıcı | Kaynak Türü | Desteklenen Formatlar | Gizlilik / Güvenlik |
| --- | --- | --- | --- |
| **LocalConnector** | Manuel yükleme | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md` | Boyut ve uzantı doğrulaması |
| **DesktopWatcher** | Canlı klasör izleme | Tüm yerel belge formatları | `seen_files.json` önbellek, SSE canlı bildirim |
| **GmailConnector** | Google Gmail API | E-posta konu, gönderen, gövde | Salt-okunur (`gmail.readonly`), OTP atlama, PII maskeleme, hız sınırlama retry |
| **GoogleDriveConnector** | Google Drive API | Docs, Sheets, Slides, PDF, DOCX, PPTX, XLSX | Salt-okunur (`drive.readonly`), diske yazmadan **RAM'de** ayrıştırma, PII maskeleme |
| **OutlookConnector** | Microsoft Graph | Outlook e-postaları (`Mail.Read`) | MSAL Device Code Flow (`outlook_auth.py`), PII maskeleme, `$search` filtreleme |
| **LinkedInConnector** | Veri dışa aktarımı | `.zip` arşivi veya `.csv` dosyaları | Tamamen çevrimdışı ayrıştırma |

## Masaüstü Otomatik İzleme

Windows ortamında gerçek Masaüstü dizini (`OneDrive\Masaüstü` dahil) `SHGetFolderPathW(0x0010)` API'si ile otomatik tespit edilir. Dosyalar yalnızca değiştiğinde (`mtime_ns` + `size` karşılaştırması) yeniden indekslenir. Masaüstü OneDrive'dan çıkarılır veya OneDrive'a taşınırsa izlenen klasör açılışta kendiliğinden yeni yere geçer; yeni gelen, taşınan ve silinen dosyalar tek tek işlenir, tam tarama yalnızca açılışta yapılır.

## Google OAuth 2.0 + PKCE Akışı

```mermaid
sequenceDiagram
    participant B as Tarayıcı
    participant API as FastAPI (/api/connectors/google)
    participant G as Google OAuth

    B->>API: POST /auth/start
    API->>API: CSRF state + PKCE code_verifier üret
    API-->>B: auth_url
    B->>G: Kullanıcı salt-okunur izinleri onaylar
    G-->>B: Redirect /auth/callback?code=...&state=...
    B->>API: GET /auth/callback
    API->>API: CSRF state doğrula (uyumsuzsa 400 + HTML escape)
    API->>G: code + code_verifier -> token değişimi
    API->>API: token.json yerel olarak saklanır
    API-->>B: Başarı penceresi (postMessage)
```

## Senkron, Ekler ve Tarih Anlayışı

- **Otomatik senkron** (`services/auto_sync.py`): `AutoSyncScheduler` uygulama yaşam döngüsüyle başlar ve her
  `AUTO_SYNC_INTERVAL_MINUTES` (varsayılan 30) dakikada `SyncJobManager.start_job(source="all")` çağırır. Bağlı hesap
  yoksa bir şey yapmaz; çalışan bir iş varsa yenisini başlatmaz. Tekrar önleme Gmail/Outlook/Drive kimlikleriyle
  yapıldığı için yalnızca yeni öğeler indekslenir.
- **Gmail ve Outlook ekleri** (`connectors/attachments.py`): Desteklenen ekler (PDF, DOCX, PPTX, XLSX, TXT, MD, CSV) RAM'de
  ayrıştırılıp e-posta belgesine eklenir. Sınırlar: mesaj başına 5 ek, dosya başına `GMAIL_ATTACHMENT_MAX_MB`,
  ek başına 20.000 karakter. Tüm ek adları e-postada listelenir; PII maskeleme ek metnine de uygulanır.
  Önceden indekslenmiş e-postalar Gmail kimliğiyle tekilleştirildiği için yeniden okunmaz.
- **Tarih anlayışı** (`rag/temporal.py`): "geçen hafta", "bu ay", "mart ayında", "son 7 gün", "bugün", "dün",
  "2025 yılında" gibi ifadeler tarih aralığına çevrilir. `SmartRetriever` sonuçları `upload_date` alanına göre süzer ve
  tarih ifadesini arama metninden çıkarır.
- **Outlook klasör dışlama:** `/me/messages` tüm klasörleri döndürdüğü için Gereksiz (`junkemail`) ve Silinmiş
  Öğeler (`deleteditems`) klasör kimlikleri bulunur ve bu klasörlerdeki iletiler `parentFolderId` ile istemci
  tarafında elenir (Graph'ta `$orderby` ile `$filter` birleşimi sık hata verdiği için). Kimlikler alınamazsa uyarı
  loglanır ve senkron durmaz. Outlook ekleri için `GET /me/messages/{id}/attachments` kullanılır; satır içi
  görseller (imza logoları) ve iç içe iletiler atlanır.
