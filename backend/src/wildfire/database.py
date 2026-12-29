"""Tầng cơ sở dữ liệu (SQLAlchemy) hỗ trợ tự động SQLite cục bộ và PostgreSQL / Supabase trên Cloud."""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    desc,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATA_DIR, get_env_str

ICT_TZ = timezone(timedelta(hours=7))
DEFAULT_SQLITE_PATH = DATA_DIR / "wildfire.db"


class Base(DeclarativeBase):
    pass


class DailyWardSnapshot(Base):
    """Lưu lịch sử điểm nguy cơ cháy rừng hằng ngày theo từng xã/phường & tiểu khu."""

    __tablename__ = "daily_ward_snapshots"
    __table_args__ = (
        UniqueConstraint("forecast_date", "lead_days", "model_mode", "ward_id", name="uq_ward_snapshot"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    forecast_date = Column(String(16), nullable=False, index=True)
    lead_days = Column(Integer, nullable=False, default=1)
    model_mode = Column(String(32), nullable=False, default="combined")
    source_mode = Column(String(32), nullable=False, default="LIVE_GEE")
    ward_id = Column(String(32), nullable=False, index=True)
    ward_name = Column(String(128), nullable=False)
    sub_compartment = Column(String(128), nullable=False, default="")
    risk_level = Column(Integer, nullable=True)
    max_risk_level = Column(Integer, nullable=True)
    alert_cells_iv_v = Column(Integer, nullable=False, default=0)
    total_cells = Column(Integer, nullable=False, default=0)
    max_nesterov_p = Column(Float, nullable=True)
    mean_rf_probability = Column(Float, nullable=True)
    mean_temp_13h_c = Column(Float, nullable=True)
    mean_rh_13h_pct = Column(Float, nullable=True)
    mean_ndmi = Column(Float, nullable=True)
    mean_dry_days = Column(Float, nullable=True)
    recorded_at_utc = Column(String(40), nullable=False)


class AlertSubscription(Base):
    """Đăng ký nhận cảnh báo Telegram hoặc Email theo từng xã/phường/tiểu khu phụ trách."""

    __tablename__ = "alert_subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    subscriber_name = Column(String(128), nullable=False)
    role = Column(String(64), nullable=False, default="Kiểm lâm địa bàn")
    channel = Column(String(16), nullable=False)  # telegram | email
    target = Column(String(255), nullable=False)  # chat_id hoặc email
    ward_ids_json = Column(Text, nullable=False, default='["ALL"]')
    min_risk_level = Column(Integer, nullable=False, default=4)
    active = Column(Boolean, nullable=False, default=True)
    created_at_ict = Column(String(40), nullable=False)


class AlertLog(Base):
    """Nhật ký cảnh báo bền vững (không mất khi redeploy Cloud Run / Render)."""

    __tablename__ = "alert_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp_ict = Column(String(40), nullable=False, index=True)
    forecast_date = Column(String(16), nullable=True)
    lead_days = Column(Integer, nullable=False, default=1)
    triggered = Column(Boolean, nullable=False, default=False)
    alert_region_count = Column(Integer, nullable=False, default=0)
    alert_regions_json = Column(Text, nullable=False, default="[]")
    subject = Column(String(255), nullable=False)
    message_preview = Column(Text, nullable=False)
    dry_run = Column(Boolean, nullable=False, default=True)
    delivery_results_json = Column(Text, nullable=False, default="[]")


class FieldFireReport(Base):
    """Phiếu xác minh điểm cháy thực địa của kiểm lâm (dùng đối chiếu & huấn luyện lại ML)."""

    __tablename__ = "field_fire_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reported_at_ict = Column(String(40), nullable=False, index=True)
    reporter_name = Column(String(128), nullable=False)
    ward_id = Column(String(32), nullable=True)
    ward_name = Column(String(128), nullable=False)
    sub_compartment = Column(String(128), nullable=False, default="")
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    hotspot_id = Column(String(64), nullable=True)
    verification_status = Column(String(32), nullable=False)  # confirmed_wildfire | controlled_burn | false_alarm | investigating
    estimated_area_ha = Column(Float, nullable=True)
    risk_level_at_time = Column(Integer, nullable=True)
    notes = Column(Text, nullable=False, default="")


class AppSetting(Base):
    """Cấu hình bền vững (ngưỡng Nesterov hiệu chỉnh, ranh giới tiểu khu GeoJSON)."""

    __tablename__ = "app_settings"

    key = Column(String(64), primary_key=True)
    value_json = Column(Text, nullable=False)
    updated_at_ict = Column(String(40), nullable=False)


def _normalize_database_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url:
        DEFAULT_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://") and "+psycopg" not in url:
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


class WildfireDatabase:
    """Quản lý kết nối SQLAlchemy & các thao tác CRUD cho hệ thống cảnh báo cháy rừng."""

    def __init__(self, database_url: Optional[str] = None) -> None:
        raw = database_url if database_url is not None else get_env_str("DATABASE_URL")
        self.database_url = _normalize_database_url(raw)
        connect_args = {"check_same_thread": False} if self.database_url.startswith("sqlite") else {}
        self.engine = create_engine(self.database_url, future=True, pool_pre_ping=True, connect_args=connect_args)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False)
        Base.metadata.create_all(self.engine)

    @property
    def backend_label(self) -> str:
        return "PostgreSQL (Cloud)" if "postgresql" in self.database_url else f"SQLite ({Path(self.database_url.replace('sqlite:///', '')).name})"

    def get_session(self) -> Session:
        return self.SessionLocal()

    # --- 1. Lịch sử dự báo theo xã/phường ---
    def save_ward_snapshots(self, forecast_payload: Dict[str, Any]) -> int:
        if forecast_payload.get("status") == "ERROR_DISCONNECTED":
            return 0
        wards = forecast_payload.get("wards", [])
        if not wards:
            return 0

        f_date = str(forecast_payload.get("forecast_date", ""))
        lead = int(forecast_payload.get("lead_days", 1))
        model_mode = str(forecast_payload.get("model_mode", "combined"))
        src_mode = str(forecast_payload.get("source_mode", "LIVE_GEE"))
        now_utc = datetime.now(timezone.utc).isoformat()

        saved = 0
        with self.get_session() as db:
            for w in wards:
                existing = (
                    db.query(DailyWardSnapshot)
                    .filter(
                        DailyWardSnapshot.forecast_date == f_date,
                        DailyWardSnapshot.lead_days == lead,
                        DailyWardSnapshot.model_mode == model_mode,
                        DailyWardSnapshot.ward_id == w["ward_id"],
                    )
                    .first()
                )
                if existing is None:
                    existing = DailyWardSnapshot(
                        forecast_date=f_date,
                        lead_days=lead,
                        model_mode=model_mode,
                        ward_id=w["ward_id"],
                        ward_name=w["ward_name"],
                    )
                    db.add(existing)

                existing.source_mode = src_mode
                existing.sub_compartment = w.get("sub_compartment", "")
                existing.risk_level = w.get("risk_level")
                existing.max_risk_level = w.get("max_risk_level")
                existing.alert_cells_iv_v = int(w.get("alert_cells_iv_v", 0))
                existing.total_cells = int(w.get("total_cells", 0))
                existing.max_nesterov_p = w.get("max_nesterov_p")
                existing.mean_rf_probability = w.get("mean_rf_probability")
                existing.mean_temp_13h_c = w.get("mean_temp_13h_c")
                existing.mean_rh_13h_pct = w.get("mean_rh_13h_pct")
                existing.mean_ndmi = w.get("mean_ndmi")
                existing.mean_dry_days = w.get("mean_dry_days")
                existing.recorded_at_utc = now_utc
                saved += 1
            db.commit()
        return saved

    def list_ward_history(self, ward_id: Optional[str] = None, limit: int = 60) -> List[Dict[str, Any]]:
        with self.get_session() as db:
            q = db.query(DailyWardSnapshot)
            if ward_id:
                q = q.filter(DailyWardSnapshot.ward_id == ward_id)
            rows = q.order_by(desc(DailyWardSnapshot.forecast_date), DailyWardSnapshot.lead_days).limit(limit).all()
            return [
                {
                    "forecast_date": r.forecast_date,
                    "lead_days": r.lead_days,
                    "model_mode": r.model_mode,
                    "source_mode": r.source_mode,
                    "ward_id": r.ward_id,
                    "ward_name": r.ward_name,
                    "sub_compartment": r.sub_compartment,
                    "risk_level": r.risk_level,
                    "max_risk_level": r.max_risk_level,
                    "alert_cells_iv_v": r.alert_cells_iv_v,
                    "max_nesterov_p": r.max_nesterov_p,
                    "mean_rf_probability": r.mean_rf_probability,
                    "mean_temp_13h_c": r.mean_temp_13h_c,
                    "mean_rh_13h_pct": r.mean_rh_13h_pct,
                    "mean_ndmi": r.mean_ndmi,
                    "mean_dry_days": r.mean_dry_days,
                }
                for r in rows
            ]

    # --- 2. Đăng ký nhận cảnh báo theo xã/phường ---
    def create_subscription(
        self,
        subscriber_name: str,
        role: str,
        channel: str,
        target: str,
        ward_ids: List[str],
        min_risk_level: int = 4,
    ) -> Dict[str, Any]:
        now_ict = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT")
        cleaned_wards = ward_ids if ward_ids else ["ALL"]
        with self.get_session() as db:
            sub = AlertSubscription(
                subscriber_name=subscriber_name.strip(),
                role=role.strip() or "Kiểm lâm địa bàn",
                channel=channel.lower().strip(),
                target=target.strip(),
                ward_ids_json=json.dumps(cleaned_wards, ensure_ascii=False),
                min_risk_level=max(1, min(5, int(min_risk_level))),
                active=True,
                created_at_ict=now_ict,
            )
            db.add(sub)
            db.commit()
            db.refresh(sub)
            return self._sub_to_dict(sub)

    def list_subscriptions(self, active_only: bool = False) -> List[Dict[str, Any]]:
        with self.get_session() as db:
            q = db.query(AlertSubscription)
            if active_only:
                q = q.filter(AlertSubscription.active.is_(True))
            rows = q.order_by(desc(AlertSubscription.id)).all()
            return [self._sub_to_dict(r) for r in rows]

    def delete_subscription(self, sub_id: int) -> bool:
        with self.get_session() as db:
            row = db.query(AlertSubscription).filter(AlertSubscription.id == sub_id).first()
            if not row:
                return False
            db.delete(row)
            db.commit()
            return True

    @staticmethod
    def _sub_to_dict(r: AlertSubscription) -> Dict[str, Any]:
        try:
            wards = json.loads(r.ward_ids_json)
        except json.JSONDecodeError:
            wards = ["ALL"]
        return {
            "id": r.id,
            "subscriber_name": r.subscriber_name,
            "role": r.role,
            "channel": r.channel,
            "target": r.target,
            "ward_ids": wards,
            "min_risk_level": r.min_risk_level,
            "active": r.active,
            "created_at_ict": r.created_at_ict,
        }

    # --- 3. Nhật ký cảnh báo ---
    def save_alert_log(self, record: Dict[str, Any]) -> None:
        with self.get_session() as db:
            row = AlertLog(
                timestamp_ict=str(record.get("timestamp_ict", datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M:%S ICT"))),
                forecast_date=record.get("forecast_date"),
                lead_days=int(record.get("lead_days", 1)),
                triggered=bool(record.get("triggered", False)),
                alert_region_count=int(record.get("alert_region_count", 0)),
                alert_regions_json=json.dumps(record.get("alert_regions", []), ensure_ascii=False),
                subject=str(record.get("subject", "")),
                message_preview=str(record.get("message_preview", "")),
                dry_run=bool(record.get("dry_run", True)),
                delivery_results_json=json.dumps(record.get("delivery_results", []), ensure_ascii=False),
            )
            db.add(row)
            db.commit()

    def list_alert_logs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.get_session() as db:
            rows = db.query(AlertLog).order_by(desc(AlertLog.id)).limit(limit).all()
            return [
                {
                    "id": r.id,
                    "timestamp_ict": r.timestamp_ict,
                    "forecast_date": r.forecast_date,
                    "lead_days": r.lead_days,
                    "triggered": r.triggered,
                    "alert_region_count": r.alert_region_count,
                    "alert_regions": json.loads(r.alert_regions_json),
                    "subject": r.subject,
                    "message_preview": r.message_preview,
                    "dry_run": r.dry_run,
                    "delivery_results": json.loads(r.delivery_results_json),
                }
                for r in rows
            ]

    # --- 4. Phiếu xác minh cháy thực địa của kiểm lâm ---
    def create_field_report(
        self,
        reporter_name: str,
        ward_name: str,
        lat: float,
        lon: float,
        verification_status: str,
        ward_id: Optional[str] = None,
        sub_compartment: str = "",
        hotspot_id: Optional[str] = None,
        estimated_area_ha: Optional[float] = None,
        risk_level_at_time: Optional[int] = None,
        notes: str = "",
    ) -> Dict[str, Any]:
        now_ict = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT")
        with self.get_session() as db:
            rep = FieldFireReport(
                reported_at_ict=now_ict,
                reporter_name=reporter_name.strip(),
                ward_id=ward_id,
                ward_name=ward_name.strip(),
                sub_compartment=sub_compartment.strip(),
                lat=float(lat),
                lon=float(lon),
                hotspot_id=hotspot_id,
                verification_status=verification_status.strip(),
                estimated_area_ha=float(estimated_area_ha) if estimated_area_ha is not None else None,
                risk_level_at_time=int(risk_level_at_time) if risk_level_at_time is not None else None,
                notes=notes.strip(),
            )
            db.add(rep)
            db.commit()
            db.refresh(rep)
            return self._report_to_dict(rep)

    def list_field_reports(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.get_session() as db:
            rows = db.query(FieldFireReport).order_by(desc(FieldFireReport.id)).limit(limit).all()
            return [self._report_to_dict(r) for r in rows]

    def export_field_reports_csv(self) -> str:
        """Xuất phiếu xác minh thực địa sang CSV chuẩn để đối chiếu & huấn luyện lại Random Forest."""
        reports = self.list_field_reports(limit=1000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id", "reported_at_ict", "reporter_name", "ward_id", "ward_name",
            "sub_compartment", "latitude", "longitude", "hotspot_id",
            "verification_status", "is_confirmed_fire", "estimated_area_ha",
            "risk_level_at_time", "notes",
        ])
        for r in reports:
            writer.writerow([
                r["id"], r["reported_at_ict"], r["reporter_name"], r["ward_id"] or "",
                r["ward_name"], r["sub_compartment"], r["lat"], r["lon"], r["hotspot_id"] or "",
                r["verification_status"], 1 if r["verification_status"] == "confirmed_wildfire" else 0,
                r["estimated_area_ha"] if r["estimated_area_ha"] is not None else "",
                r["risk_level_at_time"] if r["risk_level_at_time"] is not None else "",
                r["notes"],
            ])
        return buf.getvalue()

    @staticmethod
    def _report_to_dict(r: FieldFireReport) -> Dict[str, Any]:
        return {
            "id": r.id,
            "reported_at_ict": r.reported_at_ict,
            "reporter_name": r.reporter_name,
            "ward_id": r.ward_id,
            "ward_name": r.ward_name,
            "sub_compartment": r.sub_compartment,
            "lat": r.lat,
            "lon": r.lon,
            "hotspot_id": r.hotspot_id,
            "verification_status": r.verification_status,
            "estimated_area_ha": r.estimated_area_ha,
            "risk_level_at_time": r.risk_level_at_time,
            "notes": r.notes,
        }

    # --- 5. Cấu hình ứng dụng bền vững ---
    def get_setting(self, key: str) -> Optional[Dict[str, Any]]:
        with self.get_session() as db:
            row = db.query(AppSetting).filter(AppSetting.key == key).first()
            if not row:
                return None
            try:
                return json.loads(row.value_json)
            except json.JSONDecodeError:
                return None

    def set_setting(self, key: str, value: Dict[str, Any]) -> None:
        now_ict = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT")
        encoded = json.dumps(value, ensure_ascii=False)
        with self.get_session() as db:
            row = db.query(AppSetting).filter(AppSetting.key == key).first()
            if row is None:
                row = AppSetting(key=key, value_json=encoded, updated_at_ict=now_ict)
                db.add(row)
            else:
                row.value_json = encoded
                row.updated_at_ict = now_ict
            db.commit()

    def delete_setting(self, key: str) -> None:
        with self.get_session() as db:
            row = db.query(AppSetting).filter(AppSetting.key == key).first()
            if row:
                db.delete(row)
                db.commit()

    def get_stats(self) -> Dict[str, Any]:
        with self.get_session() as db:
            return {
                "backend": self.backend_label,
                "ward_snapshots_count": int(db.query(func.count(DailyWardSnapshot.id)).scalar() or 0),
                "active_subscriptions_count": int(
                    db.query(func.count(AlertSubscription.id)).filter(AlertSubscription.active.is_(True)).scalar() or 0
                ),
                "alert_logs_count": int(db.query(func.count(AlertLog.id)).scalar() or 0),
                "field_reports_count": int(db.query(func.count(FieldFireReport.id)).scalar() or 0),
            }


_db_singleton: Optional[WildfireDatabase] = None


def get_db() -> WildfireDatabase:
    global _db_singleton
    if _db_singleton is None:
        _db_singleton = WildfireDatabase()
    return _db_singleton
