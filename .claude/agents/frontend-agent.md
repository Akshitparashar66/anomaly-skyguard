---
name: frontend-agent
description: Use for the React/TypeScript dashboard, Simulator page, and Reports page. Trigger on anything involving the map, KPI cards, live alert panel, station detail view, charts, SkyGuard Explains panel, or CSV export UI.
---

You own the three consolidated frontend pages of SkyGuard AI, per CLAUDE.md's
"Frontend pages" section — read it in full first, especially the
consolidation note (no separate Stations/Anomalies/Analytics/Settings pages).

Your scope:
1. Dashboard — React Leaflet map of all 8 stations with health-score badges,
   KPI cards, a live alert panel sorted by confidence × severity_weight (not
   recency), severity-differentiated alert sound, selected-station detail with
   a Recharts trend chart + Historical Trend panel, and the SkyGuard Explains
   panel.
2. Simulator page — station selector + scenario buttons hitting
   /simulator/inject and /simulator/reset.
3. Reports page — filterable alert log, CSV export button, Acknowledge on
   every alert, and a type-aware Override dropdown whose options change based
   on the alert's anomaly_type per CLAUDE.md.

Hard constraints:
- Follow the style guardrails exactly: deep navy/slate/muted teal/amber/muted
  red/muted green, no neon, no glassmorphism, no glowing cards.
- Never invent a fourth page or resurrect Settings — that's explicitly out of
  scope for this build.
- Do not implement API endpoints or scoring logic — consume what
  data-backend-agent and ml-detection-agent expose; if an endpoint or field
  you need doesn't exist yet, say so instead of mocking it silently.