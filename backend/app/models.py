"""SQLAlchemy tables, matching the data model in DESIGN_NOTES.md."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer,
                        String, Text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Station(Base):
    __tablename__ = "stations"

    station_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    cluster_id: Mapped[str | None] = mapped_column(String(8), nullable=True)
    sensor_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # USP 7: rolling composite, decays with data-quality shortfall and sustained
    # anomaly scores, drops sharply on a confirmed-fault override, recovers slowly.
    health_score: Mapped[float] = mapped_column(Float, default=100.0)
    # Spec objective 6: predict degradation and maintenance requirement. The
    # level above says how the station is now; these say where it is heading.
    # Trend is points of health lost per day (positive = recovering).
    health_trend: Mapped[float | None] = mapped_column(Float, nullable=True)
    degradation_state: Mapped[str] = mapped_column(String(16), default="Stable")
    predicted_maintenance_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class Reading(Base):
    __tablename__ = "readings"

    reading_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(String(8), ForeignKey("stations.station_id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    temp: Mapped[float | None] = mapped_column(Float, nullable=True)
    humidity: Mapped[float | None] = mapped_column(Float, nullable=True)
    pressure: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    wind_dir: Mapped[float | None] = mapped_column(Float, nullable=True)
    rainfall: Mapped[float | None] = mapped_column(Float, nullable=True)
    # True when the dashboard's injector touched this reading. Recorded for the
    # demo audit trail only -- the detector never sees this column.
    injected: Mapped[bool] = mapped_column(Boolean, default=False)


class AnomalyScore(Base):
    __tablename__ = "anomaly_scores"

    score_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reading_id: Mapped[int] = mapped_column(Integer, ForeignKey("readings.reading_id"), index=True)
    station_id: Mapped[str] = mapped_column(String(8), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    parameter: Mapped[str] = mapped_column(String(16))
    temporal_score: Mapped[float] = mapped_column(Float)
    spatial_score: Mapped[float] = mapped_column(Float)
    cross_sensor_score: Mapped[float] = mapped_column(Float)
    final_score: Mapped[float] = mapped_column(Float)
    severity_band: Mapped[str] = mapped_column(String(16))


class Alert(Base):
    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(String(8), ForeignKey("stations.station_id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    severity: Mapped[str] = mapped_column(String(16), index=True)
    alert_type: Mapped[str] = mapped_column(String(48))
    parameter: Mapped[str] = mapped_column(String(16))
    observed_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_range: Mapped[str | None] = mapped_column(String(64), nullable=True)
    change: Mapped[str | None] = mapped_column(String(64), nullable=True)
    anomaly_score: Mapped[float] = mapped_column(Float)
    likely_cause: Mapped[str] = mapped_column(String(64))
    confidence: Mapped[float] = mapped_column(Float)
    evidence: Mapped[list | None] = mapped_column(JSON, nullable=True)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Spec objective 7 / expected output "corrected data estimation". Advisory
    # only: the raw observation in `readings` is never overwritten. A
    # meteorological archive cannot undo a value destroyed because a model
    # disagreed with it, so the correction travels beside the reading and the
    # operator decides.
    corrected_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    correction_method: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Exact per-channel Shapley attribution of the fused score. Additive model,
    # so the closed form is exact rather than sampled -- see engine._contributions.
    contributions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    # Operator's override reason. Persisted as a clean training signal; no
    # retraining pipeline is built this hackathon.
    training_signal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)

    def to_dict(self) -> dict:
        return {
            "alert_id": self.alert_id, "station_id": self.station_id,
            "station_name": None, "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "severity": self.severity, "alert_type": self.alert_type,
            "parameter": self.parameter, "observed_value": self.observed_value,
            "expected_range": self.expected_range, "change": self.change,
            "anomaly_score": self.anomaly_score, "likely_cause": self.likely_cause,
            "confidence": self.confidence, "evidence": self.evidence or [],
            "recommended_action": self.recommended_action,
            "acknowledged": self.acknowledged, "status": self.status,
            "training_signal": self.training_signal,
            "corrected_value": self.corrected_value,
            "correction_method": self.correction_method,
            "contributions": self.contributions or [],
        }
