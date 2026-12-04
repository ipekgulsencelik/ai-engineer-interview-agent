# AI Engineer Interview Agent

AI Engineer adayları için **uyarlamalı teknik mülakat ajanı**. CV'nizi okur,
eksik alanlarınızı ve iş ilanlarının ne istediğini hesaba katarak soru seçer,
cevaplarınızı rubrikle puanlar, seviyeyi cevaplarınıza göre yükseltip
düşürür ve mülakat sonunda bir gelişim planı çıkarır. Zayıf olduğunuz
soruları aralıklı tekrarla yeniden sorar; isterseniz sesli de
konuşabilirsiniz.

| | |
| --- | --- |
| **CV analizi** | PDF CV → beceriler, seviye, 8 mülakat alanındaki boşluklar |
| **Uyarlamalı mülakat** | LangGraph durum makinesi; son 3 puanın ortalaması ≥ 8 ise seviye yükselir, ≤ 4 ise düşer ([interview-graph](docs/interview-graph.md)) |
| **Soru seçimi** | `0.50 × piyasa + 0.35 × CV boşluğu + 0.15 × seviye uyumu` ([question-selection](docs/question-selection.md)) |
| **Puanlama** | Rubrik 40/35/25 (teknik doğruluk / derinlik / iletişim); Groq LLM, anahtar yoksa çevrimdışı değerlendirici |
| **JobIntel** | İş ilanlarından kategori talebi ve trendi ([jobintel](docs/jobintel.md)) |
| **Mülakat raporu** | Radar grafik, piyasa uyum skoru, gelişim planı ([interview-report](docs/interview-report.md)) |
| **İlerleme** | Geçmiş mülakatlar, kategori bazlı ilerleme grafiği |
| **Aralıklı tekrar** | Zayıf sorular 1 / 3 / 7 gün sonra yeniden ([spaced-repetition](docs/spaced-repetition.md)) |
| **Sesli mod** | Soruyu dinleme, cevabı konuşma, akıcılık geri bildirimi ([voice-interview](docs/voice-interview.md)) |
| **Değerlendirme** | İnsan puanlayıcı uyumu ve LLM değerlendirici baz çizgisi ([evaluation](docs/evaluation.md)) |

---

## Hızlı başlangıç

### Docker ile tek komut (API + UI)

```bash
docker compose up --build
```

- UI: http://localhost:8501 · API: http://localhost:8000/docs
- `.env` varsa okunur, yoksa çevrimdışı demo modunda açılır.
- Portlar yalnızca bu makineye (`127.0.0.1`) açılır; demo modunda API'de
  giriş yoktur.
- Mülakatlar, indirilen modeller ve arama indeksi Docker volume'lerinde
  saklanır; konteyneri yeniden oluşturmak bunları silmez.
- Sesli mod için: `docker compose build --build-arg WITH_VOICE=true`, ardından
  `.env` içinde `VOICE_ENABLED=true`.
- İmaj torch'un CPU sürümüyle kurulur (~2,3 GB). GPU'lu torch için:
  `docker compose build --build-arg TORCH_VARIANT=cuda`.
- Mülakatları SQLite yerine PostgreSQL'de tutmak için: `--build-arg WITH_POSTGRES=true`
  ve `.env` içinde `INTERVIEW_DATABASE_URL`.

Bu dosya yerel kullanım ve demo içindir; production imajı `Dockerfile.release`.

### Bulutta (Google Cloud Run)

API ve arayüz tek bir Cloud Run servisinde iki konteyner olarak çalışır;
Google ile giriş, mülakatlar için PostgreSQL (ücretsiz Neon), Secret Manager ve
GitHub Actions'tan anahtarsız dağıtım.
Adım adım kurulum: [docs/deployment.md](docs/deployment.md).

### Docker olmadan

Gereksinimler: Python **3.11+** ve [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

API:

```bash
uv run uvicorn src.api.app:app --reload --host 127.0.0.1 --port 8000
```

UI (ayrı bir terminalde):

```bash
uv run streamlit run src/ui/app.py
```

Sesli modu yerelde kullanacaksanız ses paketlerini kurun ve uygulamayı
`--no-sync` ile başlatın; düz `uv run` ortamı `uv.lock`'a göre yeniden
eşitler ve bu paketleri kaldırır:

```bash
uv pip install -r requirements-voice.txt
```

```bash
uv run --no-sync uvicorn src.api.app:app --reload --host 127.0.0.1 --port 8000
```

### Ayarlar

`.env` isteğe bağlıdır. Gerekirse örnekten kopyalayıp doldurun:

```bash
cp .env.example .env
```

Her ayar `.env.example` içinde açıklamasıyla listelidir. Bilinmeyen bir
anahtar API'nin açılmasını engeller, bu yüzden adları oradan kopyalayın.
En sık kullanılan `GROQ_API_KEY`'dir (https://console.groq.com/keys): cevapları
LLM ile rubriğe göre puanlar ve CV'den beceri çıkarmayı iyileştirir. Anahtar
yoksa ikisi de çevrimdışı çalışır (anahtar kelime tabanlı değerlendirici ve
beceri çıkarıcı).

> Windows: `.env` dosyasını VS Code'da oluşturun (**New File** → `.env`).
> PowerShell'de `echo ... > .env` UTF-16 yazar ve dosya okunamaz.

---

## Arayüz

| Sayfa | Ne yapar |
| --- | --- |
| **CV Analysis** | PDF CV yükleyin; kapsanan alanlar, boşluklar ve piyasa talebi. Boşluklara odaklı bir mülakat başlatır. |
| **Interview** | Uyarlamalı mülakat: neden bu sorunun seçildiği, puan ve geri bildirim, mülakat sonunda rapor. İsteğe bağlı 🎙️ sesli mod. |
| **My Progress** | Geçmiş mülakatlar, kategori bazlı ilerleme, zamanı gelen tekrar soruları. Giriş gerektirir. |
| **Benchmark Dashboard** | Anlamsal soru aramasının kategori isabet oranı (`data/benchmark/retrieval_benchmark.json`). |

---

## API

Taban yol `/api/v1`. Tam şema: http://localhost:8000/docs.

| Uç | Ne yapar |
| --- | --- |
| `GET /health/` | Canlılık |
| `POST /cv/analyze` | PDF CV analizi (multipart `file`) |
| `POST /interview/sessions` | Mülakat başlatır, ilk soruyu döner (`review_due: true` ile tekrar mülakatı) |
| `POST /interview/sessions/{id}/answers` | Cevabı puanlar, sonraki soruyu döner |
| `GET /interview/sessions/{id}` | Mülakat özeti (yenilenen sayfa buradan devam eder) |
| `GET /interview/sessions/{id}/report` | Radar verisi, piyasa uyum skoru, gelişim planı |
| `DELETE /interview/sessions/{id}` | Mülakatı siler |
| `GET /interview/sessions` | Kendi mülakat geçmişiniz (giriş gerekir) |
| `GET /interview/progress` | Kategori bazlı ilerleme (giriş gerekir) |
| `GET /interview/reviews` | Zamanı gelen tekrar soruları (giriş gerekir) |
| `GET /market` | JobIntel: kategori talebi ve trend |
| `POST /evaluations` | Tek bir cevabı puanlar |
| `POST /retrieval/next-question` | Anlamsal soru araması |
| `GET /voice/status`, `POST /voice/transcriptions`, `GET /voice/questions/{id}/speech` | Sesli mod (`VOICE_ENABLED=true`) |

Örnek akış (demo modunda, giriş olmadan):

```bash
API=http://localhost:8000/api/v1

SESSION=$(curl -s -X POST $API/interview/sessions -H "Content-Type: application/json" \
  -d '{"starting_level": "MID", "max_questions": 2, "focus_categories": ["rag"]}')
ID=$(echo "$SESSION" | python -c "import sys, json; print(json.load(sys.stdin)['session_id'])")

curl -s -X POST $API/interview/sessions/$ID/answers -H "Content-Type: application/json" \
  -d '{"answer": "RAG retrieves relevant chunks from a vector store and adds them to the prompt."}'

curl -s $API/interview/sessions/$ID/report
```

İlk cevap şuna benzer (ilk soru, seçim formülünün bileşenleriyle):

```json
{
  "question": {
    "id": "rag_mid_003",
    "text": "What is reranking in RAG, and when is it worth the extra latency?",
    "category": "rag",
    "selection": {"market": 0.9, "cv_gap": 1.0, "level_fit": 1.0, "final_score": 0.95,
                  "market_source": "question_bank_prior"}
  }
}
```

Giriş açıkken (`INTERVIEW_AUTH_ENABLED=true`) her istek kısa ömürlü bir
`Authorization: Bearer` token ister; mülakatlar sahibine bağlıdır ve
başkasının mülakatı `404` döner ([interview-identity-ownership](docs/interview-identity-ownership.md)).
`ENV=production` iken yalnızca sahibine bağlı mülakat uçları açıktır
([production-api-exposure](docs/production-api-exposure.md)).

---

## Komutlar

| Komut | Ne yapar |
| --- | --- |
| `uv run python -m src.scripts.index_question_bank` | Soru bankasını anlamsal arama için Chroma'ya indeksler |
| `uv run python -m src.scripts.run_job_intel` | İş ilanlarından piyasa talebini hesaplar (`data/market_data/question_weights.json`) |
| `uv run python -m src.scripts.run_interview` | Terminalde mülakat |
| `uv run python -m src.scripts.run_retrieval_benchmark` | Anlamsal arama kalitesi (kategori isabet oranı) |
| `uv run streamlit run src/evaluation/phase2/annotate_app.py` | Faz 2: kör insan puanlama aracı ([phase2-annotation](docs/phase2-annotation.md)) |
| `uv run python -m src.scripts.run_baseline` | Faz 2: puanlayıcı uyumu ve LLM değerlendirici baz çizgisi |

---

## Test ve kalite

```bash
uv run pytest -q
```

```bash
uv run ruff check .
```

```bash
uv run pyright
```

CI her push'ta ruff, pyright ve testlerin yanında PostgreSQL, gözlemlenebilirlik
ve sürüm güvenliği kontrollerini çalıştırır. `tests/import_health`, `src/`
altındaki her modülün import edildiğini doğrular.

---

## Mimari

Katmanlar `api → application → domain`, dış dünya `infrastructure` içinde;
bileşenler `ServiceContainer`'da bir araya gelir. Ayrıntılar ve akış
diyagramları: [docs/architecture.md](docs/architecture.md).

```text
src/
  api/             FastAPI uçları, şemalar, güvenlik ara katmanları
  application/     servisler, LangGraph mülakat grafiği, portlar
  domain/          varlıklar, puanlama, kurallar (dış bağımlılık yok)
  infrastructure/  Groq, Chroma, SQLite, konuşma sağlayıcıları, container
  evaluation/      Faz 2 değerlendirme, veri seti yönetimi, raporlama
  ui/              Streamlit sayfaları ve bileşenleri
data/              soru bankası, piyasa verisi, benchmark ve Faz 2 veri seti
docs/              tasarım ve işletim belgeleri
```

## Belgeler

- Mülakat: [question-selection](docs/question-selection.md) ·
  [interview-graph](docs/interview-graph.md) ·
  [interview-report](docs/interview-report.md) ·
  [spaced-repetition](docs/spaced-repetition.md) ·
  [voice-interview](docs/voice-interview.md) · [jobintel](docs/jobintel.md)
- Değerlendirme: [evaluation](docs/evaluation.md) ·
  [phase2-annotation](docs/phase2-annotation.md)
- Güvenlik: [interview-identity-ownership](docs/interview-identity-ownership.md) ·
  [interview-streamlit-oidc-bridge](docs/interview-streamlit-oidc-bridge.md) ·
  [production-api-exposure](docs/production-api-exposure.md) ·
  [candidate-admission-limits](docs/candidate-admission-limits.md) ·
  [interview-erasure-retention](docs/interview-erasure-retention.md)
- İşletim: [deployment](docs/deployment.md) · [development-guide](docs/development-guide.md) ·
  [enterprise-release-readiness](docs/enterprise-release-readiness.md) ·
  [observability-collector-slo-deployment](docs/observability-collector-slo-deployment.md)


## Deneysel PDF metin çıkarımı (Faz 4 güvenlik)

CV analizi varsayılan olarak `CV_PARSER_BACKEND=local` kullanır.
Yalnızca Linux üzerindeki yerel geliştirme ve test ortamlarında,
**sentetik PDF dosyalarıyla** `CV_PARSER_BACKEND=isolated_experimental`
seçilebilir. Windows, staging ve production ortamlarında bu deneysel
seçenek güvenli biçimde reddedilir.

Bu ayrı süreç gerçek bir güvenlik sandbox'ı değildir. Canlı aday CV'lerinin
production ortamında işlenmesi; OS/konteyner izolasyonu, yetkilendirme,
veri silme/saklama, iptal yaşam döngüsü ve sürüm güvenliği tamamlanana kadar
desteklenmez. Ayrıntılar: [İzole CV Parser](docs/isolated-cv-parser.md).
