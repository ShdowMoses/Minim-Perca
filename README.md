# Minim-Perca

Agen AI untuk menekan sisa kain di konveksi kecil.

## Demo

| Bagian | URL |
|---|---|
| Frontend (Vercel) | https://minimperca.vercel.app |
| Backend API (Railway) | https://minimperca-api-production.up.railway.app ([cek `/health`](https://minimperca-api-production.up.railway.app/health)) |

## Struktur

```
web/     Frontend Next.js
api/     Backend FastAPI
worker/  Worker nesting (Sparrow dan validator; Celery menyusul)
```

## Menjalankan lokal

**Frontend**

```bash
cd web
cp .env.example .env.local
npm install
npm run dev          # http://localhost:3000
```

**Backend**

```bash
cd api
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload    # http://localhost:8000/health
pytest
```

**Worker nesting**

```bash
docker build --target test -t minim-perca-worker-test worker
docker run --rm minim-perca-worker-test                   # pytest
docker build -t minim-perca-sparrow:0.3.0 worker
python worker/tests/sparrow_smoke.py
```
