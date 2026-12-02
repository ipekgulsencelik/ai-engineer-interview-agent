# AI Engineer Interview Agent

AI Engineer Interview Agent, adayların teknik mülakat sürecini desteklemek için tasarlanmış bir backend + UI projesidir.

## Quickstart

### 1) Gereksinimler
- Python **3.11+**
- `uv` (önerilen) veya `pip`

### 2) Kurulum
```bash
uv sync
```

Alternatif:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 3) Environment ayarları
`.env` isteğe bağlıdır: hiç yoksa uygulama çevrimdışı demo olarak çalışır
(anahtar kelime değerlendiricisi, giriş yok, ses yok). Gerekirse örnekten
kopyalayın ve doldurun:

```bash
cp .env.example .env
```

Her ayar `.env.example` içinde açıklamasıyla listelidir. Bilinmeyen bir anahtar
API'nin açılmasını engeller, bu yüzden adları oradan kopyalayın. En sık
kullanılan: `GROQ_API_KEY` (https://console.groq.com/keys) ile LLM puanlaması.

> Not: Gerçek production ortamında secret'ları `.env` yerine secret manager ile yönetin.

---

## Uygulamayı Çalıştırma

### Docker ile tek komut (API + UI)
```bash
docker compose up --build
```

- UI: http://localhost:8501 · API: http://localhost:8000/docs
- Her iki port yalnızca bilgisayarınızın `127.0.0.1` adresinde yayımlanır;
  ağınızdaki diğer cihazlara açılmaz. Girişsiz demo modunu internete açmayın.
- `.env` varsa okunur, yoksa demo modunda açılır.
- Mülakatlar, indirilen modeller ve arama indeksi Docker volume'lerinde
  saklanır; konteyneri yeniden oluşturmak bunları silmez.
- Sesli mod için: `docker compose build --build-arg WITH_VOICE=true`, ardından
  `.env` içinde `VOICE_ENABLED=true`.
- JobIntel çıktısı (`data/market_data/question_weights.json`) host'tan salt
  okunur bağlanır.

Bu dosya yerel kullanım ve demo içindir; production imajı `Dockerfile.release`.

### Docker olmadan
#### API (FastAPI)
```bash
uv run uvicorn src.api.app:app --reload --host 127.0.0.1 --port 8000
```

Swagger:
- http://localhost:8000/docs
- http://localhost:8000/redoc

#### UI (Streamlit)
```bash
uv run streamlit run src/ui/app.py
```

---

## Temel API Endpointleri

Base prefix: `/api/v1`

### 1) Health
`GET /api/v1/health`

Örnek:
```bash
curl -X GET http://localhost:8000/api/v1/health
```

### 2) Evaluation
`POST /api/v1/evaluations`

Örnek:
```bash
curl -X POST http://localhost:8000/api/v1/evaluations \
  -H "Content-Type: application/json" \
  -d '{
    "question": {
      "id": "q-1",
      "text": "Explain CAP theorem.",
      "category": "system_design",
      "level": "mid",
      "question_type": "technical",
      "difficulty": "medium",
      "skills": ["distributed_systems"],
      "source": "manual"
    },
    "answer": "CAP theorem says consistency, availability, partition tolerance..."
  }'
```

### 3) Retrieval (Next Question)
`POST /api/v1/retrieval/next-question`

Örnek:
```bash
curl -X POST http://localhost:8000/api/v1/retrieval/next-question \
  -H "Content-Type: application/json" \
  -d '{
    "query": "python backend concurrency",
    "current_level": "junior",
    "top_k": 10
  }'
```

### 4) Interview Step
`POST /api/v1/interview/step`

Örnek:
```bash
curl -X POST http://localhost:8000/api/v1/interview/step \
  -H "Content-Type: application/json" \
  -d '{
    "query": "data modeling",
    "current_level": "mid",
    "answer": "I would design ..."
  }'
```

### 5) CV Analysis
`POST /api/v1/cv/analyze` (multipart form-data)

Örnek:
```bash
curl -X POST http://localhost:8000/api/v1/cv/analyze \
  -F "file=@/absolute/path/to/cv.pdf"
```

---

## Test ve Kalite Komutları

### Tüm testler
```bash
PYTHONPATH=. pytest -q
```

### Belirli bir test dosyası
```bash
PYTHONPATH=. pytest -q tests/domain/normalizers/test_question_category_normalizer.py
```

### Lint (ruff)
```bash
uv run ruff check .
```

### Format kontrolü (ruff)
```bash
uv run ruff format --check .
```

### Type check (pyright)
```bash
uv run pyright
```

---

## Proje Yapısı (Özet)

- `src/api`: FastAPI route, schema, mapper, dependency
- `src/application`: use-case/service orchestration
- `src/domain`: core domain model, policy, validator
- `src/infrastructure`: provider/adapter/container/repository
- `src/ui`: Streamlit UI
- `tests`: test suite

---

## Faydalı Geliştirme Notları

- Projede `pytest` için `pythonpath = ["."]` ayarı bulunuyor.
- API için önerilen giriş noktası `src.api.app:app`.
- Ortam değişkenlerini düzenlerken `src/config/settings.py` ile uyumlu değerler verin.

---

## Deneysel PDF Worker (Faz 4)

CV analizi varsayılan olarak `CV_PARSER_BACKEND=local` kullanır.
Yalnızca **Linux development/test** ortamında, sentetik belgelerle
`CV_PARSER_BACKEND=isolated_experimental` seçilebilir. Bu seçenek PDF
metin çıkarımını ayrı bir subprocess'te çalıştırır; süre, kaynak ve IPC
çıktı sınırları uygulanır. Windows, staging ve production ortamlarında
bu deneysel seçenek kapalıdır.

**Güvenlik:** Ayrı süreç tam bir sandbox değildir. Production CV rotaları
yetkisiz erişime karşı kapalıdır. Gerçek aday verilerini işlemeye geçmeden
konteyner/OS izolasyonu, veri sahipliği, yetkilendirme, silme ve saklama
politikaları, kimlik doğrulama kabul testleri ve sürüm güvenliği (Issue #47)
gereklidir.

Ayrıntılar: [İzole CV Parser](docs/isolated-cv-parser.md).
