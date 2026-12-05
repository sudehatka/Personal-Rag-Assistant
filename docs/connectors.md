# Veri Bağlayıcıları (Connectors)

Tüm veri kaynakları `rag_assistant.connectors.base.BaseConnector` soyut arayüzünü uygular ve `SyncService` üzerinden tek tip `IngestionService` hattına akar.

## Desteklenen Kaynaklar

| Bağlayıcı | Kaynak Türü | Desteklenen Formatlar | Gizlilik / Güvenlik |
| --- | --- | --- | --- |
| **LocalConnector** | Manuel yükleme | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md` | Boyut ve uzantı doğrulaması |
| **DesktopWatcher** | Canlı klasör izleme | Tüm yerel belge formatları | `seen_files.json` önbellek, SSE canlı bildirim |
| **GmailConnector** | Google Gmail API | E-posta konu, gönderen, gövde | Salt-okunur (`gmail.readonly`), OTP atlama, PII maskeleme, hız sınırlama retry |
| **GoogleDriveConnector** | Google Drive API | Docs, Sheets, Slides, PDF, DOCX, PPTX, XLSX | Salt-okunur (`drive.readonly`), diske yazmadan **RAM'de** ayrıştırma, PII maskeleme |
| **OutlookConnector** | Microsoft Graph | Outlook e-postaları (`Mail.Read`) | MSAL Device Code Flow, PII maskeleme, `$search` filtreleme |
| **LinkedInConnector** | Veri dışa aktarımı | `.zip` arşivi veya `.csv` dosyaları | Tamamen çevrimdışı ayrıştırma |

## Masaüstü Otomatik İzleme

Windows ortamında gerçek Masaüstü dizini (`OneDrive\Masaüstü` dahil) `SHGetFolderPathW(0x0010)` API'si ile otomatik tespit edilir. Dosyalar yalnızca değiştiğinde (`mtime_ns` + `size` karşılaştırması) yeniden indekslenir.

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
