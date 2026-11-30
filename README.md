# Voice-First Urgent Blood & Platelet Donor Pre-Screening & Readiness Reporting

A demo-ready web prototype for Indian hospital blood banks, Red Cross units, and college NSS registries using **LiveKit Agents + Gemini Live + FastAPI + React (Vite + Tailwind)**.

> **Clinical Notice:** Final medical clearance is done on-site by the hospital's registered Medical Officer.

## Windows 11 PowerShell Setup (3 Terminals)

### 1. Configure `.env` & `frontend/.env`
```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```
Fill in `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, and `GOOGLE_API_KEY` in `.env`.
Optional environment variables:
- `PUBLIC_BASE_URL` (e.g. `https://your-tunnel.example.com`) and `VITE_PUBLIC_BASE_URL` so generated donor links and QR codes work on external phones.
- `GEMINI_LIVE_MODEL` (optional override; defaults to `livekit-plugins-google`'s Gemini Live model).
- `GEMINI_LIVE_VOICE` (optional voice name; defaults to `Aoede`).

### 2. Install Dependencies (One-Time)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -r agent\requirements.txt
cd frontend
npm install
cd ..
```

### 3. Run in 3 Separate PowerShell Terminals

**Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`)**
```powershell
cd C:\Users\kiran\.gemini\antigravity\scratch\blood-prescreening-desk
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000 --host 127.0.0.1
```

**Terminal 2 — LiveKit + Gemini Live Voice Agent**
```powershell
cd C:\Users\kiran\.gemini\antigravity\scratch\blood-prescreening-desk
.\.venv\Scripts\python.exe agent\agent.py dev
```

**Terminal 3 — React Frontend (`http://127.0.0.1:5173`)**
```powershell
cd C:\Users\kiran\.gemini\antigravity\scratch\blood-prescreening-desk\frontend
npm run build
npx vite preview --port 5173 --host 127.0.0.1
```

### 4. Run Acceptance Tests (`pytest`)
```powershell
cd C:\Users\kiran\.gemini\antigravity\scratch\blood-prescreening-desk
.\.venv\Scripts\python.exe -m pytest -v backend\tests\
```

## Demo Credentials
- **Hospital ID:** `APOLLO-VSKP-001`
- **Coordinator Code:** `DEMO-2026`

## Assumptions & Notes
- All donor records and phone numbers are fictional (`Prototype demo`).
- Translations in `backend/questions.json` (English, Hindi, Telugu, Tamil, Kannada, Marathi) are marked **"Translations pending native-speaker review"**.
- See `LATENCY_REPORT.md` for measured voice turn-taking and tool-call latency benchmarks.
