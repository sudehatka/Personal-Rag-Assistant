# Gizlilik ve Güvenlik

Personal RAG Assistant, **"önce gizlilik (privacy-by-design)"** ilkesiyle tasarlanmıştır.

## 1. Sıfır Bulut LLM Garantisi

- Tüm soru-cevap ve vektörleştirme işlemleri yalnızca yerel makinede çalışan **Ollama** (`http://localhost:11434`) ve yerel **ChromaDB** (`backend/chroma_db/`) üzerinde gerçekleşir.
- Hiçbir belge içeriği veya sohbet geçmişi OpenAI, Anthropic veya başka bir üçüncü parti yapay zeka servisine gönderilmez.

## 2. İndeksleme Öncesi Hassas Veri Maskeleme (PII Redaction)

`rag_assistant/core/privacy.py` modülü, belgeler ve e-postalar vektör deposuna yazılmadan önce matematiksel doğrulamalı maskeleme uygular:

- **T.C. Kimlik Numarası:** 11 haneli resmi checksum algoritması doğrulanır → `[TCKN-GİZLENDİ]` (rastgele 11 haneli sayılarda yanlış pozitif üretmez).
- **IBAN:** ISO 13616 mod-97 doğrulaması yapılır → `[IBAN-GİZLENDİ]`.
- **Kredi / Banka Kartı:** Luhn algoritması ile doğrulanır → `[KART-NO-GİZLENDİ]`.
- **API Anahtarları ve Tokenlar:** `sk-...`, `AIza...`, `ghp_...`, `AKIA...`, `Bearer ...` ve PEM özel anahtar blokları → `[API-ANAHTARI-GİZLENDİ]`, `[TOKEN-GİZLENDİ]`, `[ÖZEL-ANAHTAR-GİZLENDİ]`.
- **Satır İçi Şifreler / OTP Kodları:** `şifre:`, `password:`, `doğrulama kodu:` atamaları → `[GİZLİ-BİLGİ]`.
- **Güvenlik / OTP E-postaları:** Tek kullanımlık doğrulama kodu içeren e-postalar indekslemeye hiç alınmadan atlanır.

## 3. OAuth ve Web Güvenliği

- **Salt-Okunur Kapsamlar (Least Privilege):** Gmail (`gmail.readonly`), Google Drive (`drive.readonly`), Outlook (`Mail.Read`). Asla yazma/silme/gönderme izni istenmez.
- **PKCE + CSRF State:** Google OAuth akışında PKCE `code_verifier` ve tek kullanımlık CSRF `state` zorunludur.
- **XSS Koruması:** OAuth callback HTML yanıtlarında hata mesajları `html.escape()` ile temizlenir.
- **Sıkı CORS:** Yalnızca yerel frontend kökenlerine (`http://localhost:3010`, `http://127.0.0.1:3010`) izin verilir.
- **Log Maskeleme:** `PrivacyLogFilter`, uygulama loglarında sızabilecek Bearer token, API anahtarı ve e-posta parolalarını otomatik olarak maskeler.
- **Git Güvenliği:** `.gitignore` dosyası `credentials.json`, `token.json`, `token_cache.bin`, `.env`, `backend/data/*` ve `backend/chroma_db/*` dizinlerini versiyon kontrolü dışında tutar.
