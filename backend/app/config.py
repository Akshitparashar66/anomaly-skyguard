"""Runtime configuration. Everything demo-tunable lives here or in .env."""
from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
ARTIFACTS = Path(os.getenv("ARTIFACTS_DIR", BASE_DIR / "ml_artifacts"))
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "app" / "data"))

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./skyguard.db")
# Demo-day insurance. A hosted database is the single largest live failure point
# left in the stack -- the same reasoning that capped the station count at 8 and
# wrapped the email send so it can never block the pipeline. If the primary URL
# is unreachable at startup, fall back rather than refusing to boot.
DATABASE_URL_FALLBACK = os.getenv("DATABASE_URL_FALLBACK", "sqlite:///./skyguard-local.db")
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "15"))

# --- data source ------------------------------------------------------------
# "replay"    : accelerated playback of real ERA5 history (recommended for demo)
# "simulator" : procedural random walk seeded from baselines.json (fallback)
SOURCE = os.getenv("SOURCE", "replay")
REPLAY_CSV = Path(os.getenv("REPLAY_CSV", DATA_DIR / "skyguard_raw.csv"))
TICK_SECONDS = float(os.getenv("TICK_SECONDS", "2.0"))   # wall-clock gap between ticks
REPLAY_START = os.getenv("REPLAY_START", "")             # ISO date, blank = last 30 days

# --- detection --------------------------------------------------------------
ROLLING_WINDOW = int(os.getenv("ROLLING_WINDOW", "24"))  # readings kept per station
# A partial rolling window is worse than no window. Six readings span a quarter
# of a day, so the window misses the diurnal cycle entirely and its standard
# deviation collapses -- every reading then scores as a huge z and the whole map
# goes red for the first minute after any restart. Eighteen covers enough of the
# daily swing for the spread to be meaningful. (On the climatology-adjusted
# basis the diurnal cycle is already removed and this matters much less, but the
# floor is cheap and protects the legacy basis too.)
MIN_HISTORY = int(os.getenv("MIN_HISTORY", "18"))
ALERT_THRESHOLD = float(os.getenv("ALERT_THRESHOLD", "0.40"))
# Readings inspected by the flatline check. Short on purpose: long enough
# that natural noise always moves, short enough to spot a fresh freeze.
FLATLINE_WINDOW = int(os.getenv("FLATLINE_WINDOW", "5"))
# Readings used to tell a building drift from a one-off spike.
SHAPE_WINDOW = int(os.getenv("SHAPE_WINDOW", "6"))

STATIONS = {
    "DEL": ("Delhi",      28.6139, 77.2090, "NW"),
    "JAI": ("Jaipur",     26.9124, 75.7873, "NW"),
    "CHD": ("Chandigarh", 30.7333, 76.7794, "NW"),
    "BOM": ("Mumbai",     19.0760, 72.8777, "WC"),
    "PNQ": ("Pune",       18.5204, 73.8567, "WC"),
    "BHO": ("Bhopal",     23.2599, 77.4126, None),
    "CCU": ("Kolkata",    22.5726, 88.3639, None),
    "MAA": ("Chennai",    13.0827, 80.2707, None),
}
NEIGHBORS = {s: [o for o in STATIONS
                 if o != s and STATIONS[s][3] and STATIONS[o][3] == STATIONS[s][3]]
             for s in STATIONS}
CLUSTERS = {c: [s for s in STATIONS if STATIONS[s][3] == c] for c in ("NW", "WC")}

PARAMS = ["temp", "humidity", "pressure", "wind_speed", "wind_dir", "rainfall"]
MODELED = ["temp", "humidity", "pressure", "wind_speed"]
PHYS = {"temp": (-10, 55), "humidity": (0, 100), "pressure": (870, 1085),
        "wind_speed": (0, 120), "wind_dir": (0, 360), "rainfall": (0, 200)}
UNITS = {"temp": "C", "humidity": "%", "pressure": "hPa", "wind_speed": "km/h",
         "wind_dir": "deg", "rainfall": "mm"}

# --- notifications ----------------------------------------------------------
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "")
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "http://localhost:5173")
