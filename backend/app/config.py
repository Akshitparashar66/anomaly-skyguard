"""Runtime configuration. Everything demo-tunable lives here or in .env."""
from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _path(env: str, default: Path) -> Path:
    """Resolve a configured path against the backend directory, not the cwd.

    .env files carry relative paths -- `REPLAY_CSV=app/data/skyguard_raw.csv` is
    the natural thing to write -- and a bare Path() of that means "relative to
    wherever the process happened to start". Launch the app from the repository
    root instead of backend/ and the replay CSV is simply not found.

    That failed quietly in the worst possible way. A missing CSV makes
    station-level calibration unavailable, and an uncalibrated engine compares a
    worst-of-four statistic against cutoffs measured for a single channel: the
    severity bands then over-report by roughly fivefold, and every published
    score is an unbounded raw statistic rather than a 0-1 probability. The app
    starts, the dashboard fills, and the numbers are wrong -- which is much worse
    than refusing to boot. Anchoring to BASE_DIR makes the configuration mean the
    same thing from every working directory.
    """
    v = os.getenv(env)
    q = Path(v) if v else Path(default)
    return q if q.is_absolute() else (BASE_DIR / q).resolve()


ARTIFACTS = _path("ARTIFACTS_DIR", BASE_DIR / "ml_artifacts")
DATA_DIR = _path("DATA_DIR", BASE_DIR / "app" / "data")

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
REPLAY_CSV = _path("REPLAY_CSV", DATA_DIR / "skyguard_raw.csv")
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
# How far apart consecutive readings from one station are expected to be, and how
# much slack before a reading counts as late. data_quality is defined as valid
# readings over EXPECTED readings, so a station that reports half as often as it
# should must score 50% even when every value it does send is in range.
EXPECTED_INTERVAL_MINUTES = float(os.getenv("EXPECTED_INTERVAL_MINUTES", "60"))
LATE_TOLERANCE = float(os.getenv("LATE_TOLERANCE", "1.5"))
# Readings inspected by the flatline check. Short on purpose: long enough
# that natural noise always moves, short enough to spot a fresh freeze.
FLATLINE_WINDOW = int(os.getenv("FLATLINE_WINDOW", "8"))
# How long a parameter must sit at EXACTLY one value before it counts as frozen.
# Per-parameter because sensor resolution differs: archived humidity is quantised
# to whole percent and genuinely holds one value for five hours in 0.27% of real
# windows, which produced false STUCK verdicts on untouched data. At the
# resolutions below the natural rate is <= 0.006%. Longer runs cost detection
# latency, which is the honest trade -- a whole-percent sensor simply is not
# distinguishable from calm air any sooner.
FLATLINE_MIN_RUN = {"temp": 6, "humidity": 8, "pressure": 5, "wind_speed": 5}
# Readings used to tell a building drift from a one-off spike.
SHAPE_WINDOW = int(os.getenv("SHAPE_WINDOW", "6"))
# A neighbour is only usable as a spatial reference while its own sensors agree
# with each other. Above this cross-sensor score it is dropped from the
# neighbour mean. Set at the High band (1% of clean readings) so ordinary noise
# never removes a neighbour -- see engine.score_tick for why this is needed.
NEIGHBOUR_TRUST_MAX = float(os.getenv("NEIGHBOUR_TRUST_MAX", "0.70"))

# --- adaptive recalibration -------------------------------------------------
# The bootstrap calibration is measured on a trailing window of clean held-out
# data, which is what a deployment has on day one. It then goes stale: measured
# here, thresholds calibrated on Jul-Nov and deployed into December flagged
# ~11% of clean readings against a 5% contract, and shortening the calibration
# window did not help (10.8% at 45 days vs 11.3% at 150) -- the gap is seasonal
# drift, not a stale window. So the bands are re-derived from what the network
# is actually producing.
#
# ADAPT_WINDOW is deliberately long. Calibrating on observed traffic means
# genuine anomalies are in the sample, and a threshold that chases them would
# mask the very events it exists to report. At ~30 days pooled across 8
# stations, a 12-hour regional event is ~0.2% of the sample and cannot move a
# 95th percentile; a single permanently-faulty station is capped at 1/8 of it.
ADAPT_ENABLED = os.getenv("ADAPT_ENABLED", "1") not in ("0", "false", "False")
ADAPT_WINDOW = int(os.getenv("ADAPT_WINDOW", str(24 * 30 * 8)))
ADAPT_MIN_SAMPLES = int(os.getenv("ADAPT_MIN_SAMPLES", "2000"))
ADAPT_EVERY_TICKS = int(os.getenv("ADAPT_EVERY_TICKS", "200"))

# --- predictive maintenance (spec objective 6) ------------------------------
# health_score answers "how is this station RIGHT NOW". The spec also asks the
# system to PREDICT degradation, which is a different question and needs the
# trajectory, not the level. A least-squares slope is fitted to the trailing
# health history and projected forward to the service threshold.
#
# This is condition-based maintenance -- extrapolating a monitored condition
# indicator -- not a learned time-to-failure model. It is honest about that: a
# projection is published only when the decline is steady enough to mean
# something (HEALTH_MIN_FIT samples and a coefficient of determination above
# HEALTH_MIN_R2), and never further ahead than HEALTH_MAX_HORIZON_DAYS, because
# a slope measured over hours cannot support a forecast measured in months.
HEALTH_HISTORY = int(os.getenv("HEALTH_HISTORY", "240"))     # samples kept per station
HEALTH_MIN_FIT = int(os.getenv("HEALTH_MIN_FIT", "24"))      # before any projection
MAINT_THRESHOLD = float(os.getenv("MAINT_THRESHOLD", "60"))  # health at which service is due
HEALTH_MIN_R2 = float(os.getenv("HEALTH_MIN_R2", "0.50"))
HEALTH_MAX_HORIZON_DAYS = float(os.getenv("HEALTH_MAX_HORIZON_DAYS", "30"))
# Points/day of decline below which a station counts as stable rather than
# degrading. Health drifts a little on ordinary noise and a bare "slope < 0"
# test would label half the network as failing.
HEALTH_DEGRADE_SLOPE = float(os.getenv("HEALTH_DEGRADE_SLOPE", "1.0"))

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
# The three parameters SIH26073 names. The problem statement says the system must
# work "using only" these, so that configuration has to be a switch that can be
# flipped and measured -- not a claim in a README.
CORE_PARAMS = ["temp", "humidity", "pressure"]
# CORE_ONLY=1 scores temperature, humidity and pressure ONLY, and swaps in
# cross-sensor models whose predictors are also restricted to those three
# (ml/train_core3.py -> models_core3.joblib). Measured cost of the restriction:
# the clean cross-sensor residual band widens by a median 1.06x, because wind and
# rainfall add little that time-of-year and the other two parameters do not
# already carry. Default is off: a real AWS reports wind anyway, and the extra
# predictors make a marginally sharper consistency check.
CORE_ONLY = os.getenv("CORE_ONLY", "0") not in ("0", "false", "False", "")
_ALL_MODELED = ["temp", "humidity", "pressure", "wind_speed"]
MODELED = list(CORE_PARAMS) if CORE_ONLY else _ALL_MODELED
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
