# Examples

Runnable demonstrations of SkyGuard, smallest first. The first two need no
server and no database — just the trained artifacts in `backend/ml_artifacts/`.

| Script | Needs | Shows |
|---|---|---|
| `01_score_a_reading.py` | artifacts + replay CSV | The core discrimination: a sensor fault and a genuine regional event, side by side |
| `02_detect_from_csv.py` | artifacts | Offline detection over any CSV of AWS observations, with optional fault injection and a corrected-data export |
| `03_live_api.py` | a running backend | The full operator loop: inject, watch the live WebSocket, acknowledge, override |

```bash
python examples/01_score_a_reading.py

python examples/02_detect_from_csv.py
python examples/02_detect_from_csv.py --csv my_station.csv --out corrected.csv
python examples/02_detect_from_csv.py --inject stuck --station CCU

# start the backend first:  cd backend && uvicorn app.main:app --reload
python examples/03_live_api.py --station BHO --kind drift
```

## Using your own data

`02_detect_from_csv.py` accepts:

```
station_id,timestamp,temp,humidity,pressure[,wind_speed,wind_dir,rainfall]
```

`station_id` must be one of the eight SkyGuard stations (`DEL`, `JAI`, `CHD`,
`BOM`, `PNQ`, `BHO`, `CCU`, `MAA`). The models are fitted **per station** —
each has its own climatology and its own measured residual spread — so readings
from an unlisted site cannot be scored against them. Wind and rainfall are
optional; supply them if you have them, since they sharpen the cross-sensor
consistency check.

## Why the examples replay real data

The cross-sensor channel learned the actual physical relationships between
temperature, humidity and pressure. A hand-written "plausible" reading — humidity
pinned at 55%, pressure at 1013 — is *jointly* impossible even though each value
looks reasonable on its own, and the detector correctly reports every station as
internally inconsistent. Demonstrating a temperature fault on data like that
demonstrates nothing, which is the same reason the fallback simulator derives
every parameter from temperature instead of drawing them independently.
