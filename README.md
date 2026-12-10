# RESERVED CATEGORY JANTA PARTY (EWS • OBC • SC • ST)
## UPPSC Merit Migration & Reservation Transparency Platform

A production-grade, bilingual (**English & Hindi**), mobile-first FastAPI modular monolith dedicated to UPPSC recruitment transparency, constitutional reservation education, Meritorious Reserved Category (MRC) migration analysis, candidate grievance intake, voluntary public petitions, and verifiable digital membership cards.

### Legal Distinction Notice
This platform advocates lawful application of applicable reservation and merit rules. It does not present disputed legal interpretations as final judicial decisions. Membership and public-information features do not imply that the organization is an officially registered political party unless formal registration is completed.

### Technology Stack
- **Backend:** Python 3.13 + FastAPI + Pydantic v2
- **ORM & Migrations:** SQLAlchemy 2.0 + Alembic (PostgreSQL in production; SQLite supported for local quickstart/testing)
- **Frontend:** Jinja2 Templates + HTMX-compatible progressive swaps + Custom Institutional CSS
- **Background Jobs:** Celery + Redis (with eager in-process fallback for local dev/testing)
- **PDF & QR Cards:** ReportLab + `qrcode` + HMAC-SHA256 verification
- **Security:** Argon2id password hashing, HttpOnly signed session cookies, double-submit CSRF tokens, sliding-window rate limiting, Bleach HTML sanitization, magic-byte file upload validation, CSV formula injection neutralization, strict security headers & Nginx upload isolation
- **Deployment:** Docker + Docker Compose + Nginx

### Local Quickstart
```bash
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000` in your browser.

### Docker Production Deployment
```bash
cp .env.example .env
# Edit .env with APP_ENV=production, APP_DEBUG=False, and strong random SECRET_KEY / CARD_SIGNING_KEY / POSTGRES_PASSWORD
docker compose up --build -d
```

### Running Tests
```bash
pytest
```
