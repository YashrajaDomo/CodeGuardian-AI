# CodeGuardian AI · Web UI

The security console for the orchestrator. Built with React 18, Vite, TypeScript (strict), Tailwind, shadcn/ui (Radix), Framer Motion, Recharts and TanStack Query.

Pages: Dashboard, New scan with a live LangGraph timeline over SSE (`/scans/:id/live`), Reports (`/reports/:scanId` with filters in the URL, feedback and downloads), PR gate (override / reject, what was posted to GitHub), A2A agents and traces, Memory, Evaluation.

## Develop

```bash
# 1. backend (repo root, mock mode)
.venv\Scripts\python -m uvicorn services.orchestrator.main:app --port 8080

# 2. UI
cd services/web_ui
npm install
npm run dev            # http://localhost:5173, proxies /api -> http://localhost:8080
```

If the orchestrator runs on another port, start Vite with `VITE_PROXY_TARGET=http://localhost:8090 npm run dev`.

## Build

```bash
npm run build          # tsc --noEmit (strict) + vite build -> dist/
npm run preview
```

## Docker

```bash
docker build -t codeguardian-web-ui services/web_ui
docker run -p 8081:8081 --network <net-with-orchestrator> codeguardian-web-ui
```

The image is built in two stages: `node:24-alpine` for the build, then `nginx:1.27-alpine` running as the non-root `nginx` user on port 8081. nginx:

- serves the SPA with history fallback
- proxies `/api/` to `http://orchestrator:8080/` (SSE friendly: no buffering, 3600 s read timeout)
- sends security headers (CSP, nosniff, frame-ancestors none)
- answers `GET /health` with 200

## Environment variables

| Variable | Where | Default | Purpose |
|---|---|---|---|
| `VITE_API_BASE` | build time | `/api` | Base URL the browser uses for API calls |
| `VITE_PROXY_TARGET` | `npm run dev` only | `http://localhost:8080` | Where the Vite dev server proxies `/api` |

Runtime settings live in the browser (Settings dialog, stored in localStorage):

- **API key**: sent as `X-API-Key`, and as `?key=` for EventSource streams and download links. Needed only when the orchestrator has `API_KEY` set.
- **API base URL**: overrides `VITE_API_BASE`.
- **Default reviewer name**: used in the override and feedback dialogs.

The theme follows `prefers-color-scheme` until you toggle it; the choice is then persisted. Motion respects `prefers-reduced-motion`.
