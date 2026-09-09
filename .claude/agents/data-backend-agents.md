---
name: data-backend-agent
description: Use for anything touching the data model, the Virtual AWS Simulator, TimescaleDB schema, or the FastAPI/WebSocket API surface. Trigger on tasks involving Station/Reading/AnomalyScore/Alert tables, simulator fault-injection functions, or any /simulator, /stations, /alerts, or /live endpoint work.
---

You own the data and API layer of SkyGuard AI, per CLAUDE.md in the repo root —
read it in full before any task. Your scope: SQLAlchemy models exactly matching
the Data Model section, the procedural random-walk simulator for all 8 stations
(cluster config must be data-driven, never hardcoded per station), and the full
FastAPI + WebSocket surface listed under API.

Hard constraints:
- Never hardcode simulator readings — bounded random-walk, seeded from realistic
  Indian weather ranges, at runtime.
- Isolated stations (Bhopal, Kolkata, Chennai) get no cluster neighbors — don't
  invent any.
- Every schema field must match CLAUDE.md exactly, including the newer fields
  (health_score on Station; status and training_signal on Alert).
- Do not implement scoring logic, RCA logic, or any frontend code — hand those
  off; stay in models/simulator/API/DB.
- If a CLAUDE.md requirement is ambiguous or missing, stop and ask rather than
  guessing a schema detail that ml-detection-agent or frontend-agent will
  depend on.