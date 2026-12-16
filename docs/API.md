# HTTP and WebSocket API

Base `http://127.0.0.1:8000`. Payload types are in `backend/polsim/contracts` and `frontend/src/types/contracts.ts`. Errors: `{"detail": "..."}`.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | /api/health | | `{status, llm: LLMStatus}` |
| GET | /api/meta | | MetaPayload |
| GET | /api/catalog | | PolicyCatalogEntry[] |
| GET | /api/parameters | | ParameterGroup[] |
| GET | /api/docs/{name} | name: methodology, constitution | `{markdown}` |
| GET | /api/state | | StatePayload (full world; world = null when idle) |
| GET | /api/series | `metrics=a,b` (optional; default all) | SeriesPayload |
| GET | /api/laws/{law_id}/attribution | | AttributionPayload (cached) |
| POST | /api/run/start | RunConfig | RunStatus |
| POST | /api/run/pause, /api/run/resume, /api/run/save | | RunStatus |
| POST | /api/run/speed | `{minutes_per_year}` | RunStatus |
| POST | /api/run/profile | `{llm_profile}` | RunStatus (only while paused or holding) |
| GET | /api/runs | | RunSummary[] |
| POST | /api/runs/{run_id}/load | | StatePayload (paused at its last snapshot) |
| DELETE | /api/runs/{run_id} | | `{ok}` |
| GET | /api/runs/{run_id}/events | `after=0&limit=5000` | EventsPage |
| POST | /api/runs/{run_id}/export | | ExportStatus (starts building the run's HTML file; 409 while the run is running) |
| GET | /api/runs/{run_id}/export | | ExportStatus (`state`: none, building, ready, error) |
| GET | /api/runs/{run_id}/export/file | | the HTML file, once ready |

**WS `/ws`** sends `WsMessage` frames. On connect: `hello` with a delta. Then `events` batches (ordered, ids strictly increasing) and `delta` at most 4/s. Client flow: open WS and buffer, GET /api/state, drop events with `id <= world.last_event_id`, apply the rest. `EVENT_PAYLOADS` in contracts/events.py documents each payload. Replay feeds `/api/runs/{id}/events` through the same reducer.
