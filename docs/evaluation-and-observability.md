# Değerlendirme

## Arama ve cevap kalitesi (`evaluation/rag_eval.py`)

`evaluation/rag_cases.json` kurgusal belgelerden ve elle etiketlenmiş sorulardan oluşur; kişisel veri içermez. Betik bu
belgeleri geçici bir indekse yükler ve aynı soruları iki düzende çalıştırır.

| Ölçüm | Anlamı |
| --- | --- |
| recall@k | Doğru belgelerin ne kadarı ilk k sonuçta? |
| MRR | İlk doğru belge kaçıncı sırada? |
| mAP | Birden fazla doğru belge varsa hepsi üst sıralarda mı? |
| accuracy | Cevap beklenen bilgiyi içeriyor mu? (`--answers`) |
| citation_precision / recall | Kaynakça doğru belgeleri mi gösteriyor? (`--answers`) |
| llm_judge | Yerel model cevabı doğru buluyor mu? (`--answers`) |

```bash
cd backend
python evaluation/rag_eval.py            # yalnızca arama
python evaluation/rag_eval.py --answers  # cevap ve kaynakça ile birlikte
```

Son ölçüm (21 soru, 21 belge, k=3):

| Ölçüm | Naive RAG | Advanced RAG |
| --- | --- | --- |
| recall@3 | 0,905 | 1,000 |
| MRR | 0,905 | 1,000 |
| mAP | 0,905 | 1,000 |

Veri seti küçük olduğu için bu sayılar kesin başarı oranı değil, iki düzen arasındaki farkı gösteren bir karşılaştırmadır.

## Kural tabanlı parçalar (`evaluation/run_eval.py`)

Selamlaşma / belge sorusu ayrımı, gizlilik maskeleme ve planlayıcı komutlarının doğruluğunu ölçer.

## İnsan geri bildirimi

Her cevabın altındaki beğen / beğenme düğmeleri `backend/data/feedback.jsonl` dosyasına yazılır; `GET /api/feedback`
toplamları döner. Dosya yalnızca bu bilgisayarda kalır.

## Sürekli Entegrasyon (CI)

`.github/workflows/ci.yaml` her `push` ve `pull_request` işleminde iki paralel iş çalıştırır:

1. **Backend:** `ruff check`, `ruff format --check`, `pytest` ve `python evaluation/run_eval.py`
2. **Frontend:** `npx tsc --noEmit`, `npm run lint` ve `npm run build`
