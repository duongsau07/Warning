"""FastAPI server cung cấp API cho ứng dụng web cảnh báo sớm nguy cơ cháy rừng Đà Lạt."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .alerts import dispatch_alerts, extract_alert_regions, format_alert_message, read_alert_history
from .config import (
    CUSTOM_BOUNDARY_PATH,
    DALAT_WARDS,
    DISCLAIMER_TEXT,
    GEE_DATASETS,
    RISK_LEVELS,
    ROOT_DIR,
    get_active_nesterov_profiles,
    get_custom_boundary_info,
    get_env_str,
    save_custom_nesterov_profile,
)
from .database import get_db
from .gee_pipeline import GEEWildfirePipeline
from .ml_model import ml_service

load_dotenv(ROOT_DIR / ".env", override=True)
pipeline = GEEWildfirePipeline()

app = FastAPI(
    title="Cảnh báo sớm nguy cơ cháy rừng — Đà Lạt, Lâm Đồng",
    description="API bản đồ nguy cơ cháy rừng lưới 500 m sử dụng Google Earth Engine, Nesterov và Random Forest.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AlertRequest(BaseModel):
    lead_days: int = 1
    model_mode: str = "combined"
    nesterov_profile: str = "standard"
    channels: List[str] = ["telegram", "email"]
    dry_run: bool = True


class ThresholdUpdateRequest(BaseModel):
    profile_key: str = "vietnam"
    rain_reset_mm: float = 5.0
    thresholds: List[float] = [400.0, 1200.0, 3500.0, 8500.0]
    note: Optional[str] = None


class BoundaryUploadRequest(BaseModel):
    geojson: Dict[str, Any]


class SubscriptionCreateRequest(BaseModel):
    subscriber_name: str
    role: str = "Kiểm lâm địa bàn"
    channel: str = "telegram"  # telegram | email
    target: str
    ward_ids: List[str] = ["ALL"]
    min_risk_level: int = 4


class FieldReportCreateRequest(BaseModel):
    reporter_name: str
    ward_id: Optional[str] = None
    ward_name: str
    sub_compartment: str = ""
    lat: float
    lon: float
    hotspot_id: Optional[str] = None
    verification_status: str = "investigating"  # confirmed_wildfire | controlled_burn | false_alarm | investigating
    estimated_area_ha: Optional[float] = None
    risk_level_at_time: Optional[int] = None
    notes: str = ""


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "dalat-wildfire-warning",
        "version": "1.0.0",
        "disclaimer": DISCLAIMER_TEXT,
    }


@app.get("/api/forecast")
def get_forecast(
    lead_days: int = Query(1, ge=0, le=3, description="Số ngày dự báo trước (0: Hôm nay, 1..3: Dự báo 1-3 ngày)"),
    model: str = Query("combined", pattern="^(nesterov|rf|combined)$"),
    profile: str = Query("standard", pattern="^(standard|vietnam)$"),
    reference_date: Optional[str] = Query(None, description="Ngày tham chiếu YYYY-MM-DD"),
    scenario: str = Query("normal", pattern="^(normal|heavy_cloud|missing_weather|gee_disconnected)$"),
    use_cache: bool = Query(True, description="Đọc từ cache định kỳ (< 50 ms) nếu còn hạn"),
) -> Dict[str, Any]:
    return pipeline.get_forecast_with_cache(
        lead_days=lead_days,
        model_mode=model,
        nesterov_profile=profile,
        reference_date=reference_date,
        scenario=scenario,
        use_cache=use_cache,
        force_refresh=False,
    )


@app.post("/api/forecast/refresh")
def refresh_forecast(
    lead_days: int = Query(1, ge=0, le=3),
    model: str = Query("combined", pattern="^(nesterov|rf|combined)$"),
    profile: str = Query("standard", pattern="^(standard|vietnam)$"),
) -> Dict[str, Any]:
    """Làm mới trực tiếp từ Google Earth Engine (bỏ qua cache cũ) và cập nhật lại đĩa."""
    return pipeline.get_forecast_with_cache(
        lead_days=lead_days,
        model_mode=model,
        nesterov_profile=profile,
        scenario="normal",
        use_cache=True,
        force_refresh=True,
    )


@app.get("/api/freshness")
def get_freshness(
    scenario: str = Query("normal", pattern="^(normal|heavy_cloud|missing_weather|gee_disconnected)$"),
) -> Dict[str, Any]:
    return pipeline.get_data_freshness(scenario=scenario)


@app.get("/api/evaluation")
def get_evaluation() -> Dict[str, Any]:
    return ml_service.get_report_dict()


@app.get("/api/thresholds")
def get_thresholds() -> Dict[str, Any]:
    return {
        "risk_levels": RISK_LEVELS,
        "nesterov_profiles": get_active_nesterov_profiles(),
        "datasets": GEE_DATASETS,
        "disclaimer": DISCLAIMER_TEXT,
    }


@app.get("/api/admin/status")
def admin_status() -> Dict[str, Any]:
    """Kiểm tra trạng thái sẵn sàng triển khai thực tế của toàn hệ thống."""
    sa_path = ROOT_DIR / "service-account-key.json"
    cached_files = sorted(p.name for p in pipeline.cache_dir.glob("*.json")) if pipeline.cache_dir.exists() else []
    return {
        "data_mode": pipeline.requested_mode,
        "gee_project_id": get_env_str("GEE_PROJECT_ID") or None,
        "service_account_key_present": sa_path.exists() or bool(get_env_str("GEE_SERVICE_ACCOUNT_JSON")),
        "service_account_configured": bool(get_env_str("GEE_SERVICE_ACCOUNT_EMAIL")),
        "telegram_configured": bool(get_env_str("TELEGRAM_BOT_TOKEN") and get_env_str("TELEGRAM_CHAT_ID")),
        "email_configured": bool(get_env_str("SMTP_HOST") and get_env_str("ALERT_EMAIL_TO")),
        "firms_nrt_key_configured": bool(get_env_str("NASA_FIRMS_MAP_KEY")),
        "rf_training_source": ml_service.training_data_source,
        "custom_boundary": get_custom_boundary_info(),
        "nesterov_profiles": get_active_nesterov_profiles(),
        "cached_forecasts": cached_files,
        "database": get_db().get_stats(),
    }


@app.post("/api/admin/thresholds")
def update_thresholds(req: ThresholdUpdateRequest) -> Dict[str, Any]:
    """Lưu bảng ngưỡng Nesterov hiệu chỉnh theo xác nhận của Chi cục Kiểm lâm."""
    if req.profile_key not in {"standard", "vietnam"}:
        raise HTTPException(status_code=400, detail="profile_key phải là 'standard' hoặc 'vietnam'.")
    try:
        updated = save_custom_nesterov_profile(
            profile_key=req.profile_key,
            rain_reset_mm=req.rain_reset_mm,
            thresholds=req.thresholds,
            note=req.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Xóa cache của profile vừa sửa để áp dụng ngay
    for p in pipeline.cache_dir.glob(f"*_{req.profile_key}_*.json"):
        p.unlink(missing_ok=True)
    return {"status": "updated", "nesterov_profiles": updated}


@app.post("/api/admin/boundary")
def upload_boundary(req: BoundaryUploadRequest) -> Dict[str, Any]:
    """Tải lên ranh giới tiểu khu/hành chính GeoJSON chính thức của Chi cục Kiểm lâm (lưu bền vững trong DB)."""
    geo = req.geojson
    gtype = geo.get("type")
    if gtype not in {"FeatureCollection", "Feature", "Polygon", "MultiPolygon"}:
        raise HTTPException(status_code=400, detail="GeoJSON không hợp lệ (cần FeatureCollection/Feature/Polygon).")
    get_db().set_setting("custom_boundary", geo)
    CUSTOM_BOUNDARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    CUSTOM_BOUNDARY_PATH.write_text(json.dumps(geo, ensure_ascii=False), encoding="utf-8")
    for p in pipeline.cache_dir.glob("*.json"):
        p.unlink(missing_ok=True)
    return {"status": "saved", "custom_boundary": get_custom_boundary_info()}


@app.delete("/api/admin/boundary")
def reset_boundary() -> Dict[str, Any]:
    get_db().delete_setting("custom_boundary")
    if CUSTOM_BOUNDARY_PATH.exists():
        CUSTOM_BOUNDARY_PATH.unlink(missing_ok=True)
    for p in pipeline.cache_dir.glob("*.json"):
        p.unlink(missing_ok=True)
    return {"status": "reset", "custom_boundary": get_custom_boundary_info()}


# --- Đăng ký nhận cảnh báo theo từng Xã/Phường ---
@app.get("/api/subscriptions")
def list_subscriptions() -> Dict[str, Any]:
    return {
        "items": get_db().list_subscriptions(active_only=False),
        "wards": [{"ward_id": w.ward_id, "ward_name": w.name, "sub_compartment": w.sub_compartment} for w in DALAT_WARDS],
    }


@app.post("/api/subscriptions")
def create_subscription(req: SubscriptionCreateRequest) -> Dict[str, Any]:
    if req.channel.lower() not in {"telegram", "email"}:
        raise HTTPException(status_code=400, detail="Kênh nhận tin phải là 'telegram' hoặc 'email'.")
    if not req.subscriber_name.strip() or not req.target.strip():
        raise HTTPException(status_code=400, detail="Cần nhập họ tên và Telegram Chat ID / Email.")
    return get_db().create_subscription(
        subscriber_name=req.subscriber_name,
        role=req.role,
        channel=req.channel,
        target=req.target,
        ward_ids=req.ward_ids,
        min_risk_level=req.min_risk_level,
    )


@app.delete("/api/subscriptions/{sub_id}")
def delete_subscription(sub_id: int) -> Dict[str, Any]:
    ok = get_db().delete_subscription(sub_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy đăng ký cảnh báo.")
    return {"deleted": True, "id": sub_id}


# --- Phiếu xác minh điểm cháy thực địa của kiểm lâm ---
@app.get("/api/reports")
def list_field_reports(limit: int = Query(50, ge=1, le=200)) -> Dict[str, Any]:
    return {"items": get_db().list_field_reports(limit=limit)}


@app.post("/api/reports")
def create_field_report(req: FieldReportCreateRequest) -> Dict[str, Any]:
    valid_statuses = {"confirmed_wildfire", "controlled_burn", "false_alarm", "investigating"}
    if req.verification_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Trạng thái phải thuộc {sorted(valid_statuses)}.")
    if not req.reporter_name.strip() or not req.ward_name.strip():
        raise HTTPException(status_code=400, detail="Cần nhập tên cán bộ kiểm lâm và tên xã/phường.")
    return get_db().create_field_report(
        reporter_name=req.reporter_name,
        ward_id=req.ward_id,
        ward_name=req.ward_name,
        sub_compartment=req.sub_compartment,
        lat=req.lat,
        lon=req.lon,
        hotspot_id=req.hotspot_id,
        verification_status=req.verification_status,
        estimated_area_ha=req.estimated_area_ha,
        risk_level_at_time=req.risk_level_at_time,
        notes=req.notes,
    )


@app.get("/api/reports/export.csv")
def export_field_reports_csv() -> PlainTextResponse:
    csv_text = get_db().export_field_reports_csv()
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=dalat_field_fire_reports.csv"},
    )


# --- Lịch sử diễn biến nguy cơ theo xã/phường ---
@app.get("/api/history/wards")
def ward_risk_history(
    ward_id: Optional[str] = Query(None),
    limit: int = Query(60, ge=1, le=365),
) -> Dict[str, Any]:
    return {"items": get_db().list_ward_history(ward_id=ward_id, limit=limit)}


@app.get("/api/alerts/preview")
def preview_alerts(
    lead_days: int = Query(1, ge=0, le=3),
    model: str = Query("combined", pattern="^(nesterov|rf|combined)$"),
    profile: str = Query("standard", pattern="^(standard|vietnam)$"),
    scenario: str = Query("normal", pattern="^(normal|heavy_cloud|missing_weather|gee_disconnected)$"),
) -> Dict[str, Any]:
    payload = pipeline.get_forecast_with_cache(
        lead_days=lead_days, model_mode=model, nesterov_profile=profile, scenario=scenario
    )
    regions = extract_alert_regions(payload, min_level=4)
    formatted = format_alert_message(payload, regions)
    return {
        "forecast_date": payload["forecast_date"],
        "lead_days": lead_days,
        "triggered": len(regions) > 0,
        "alert_regions": regions,
        "subject": formatted["subject"],
        "message_text": formatted["text"],
    }


@app.post("/api/alerts/send")
def trigger_alert(req: AlertRequest) -> Dict[str, Any]:
    payload = pipeline.get_forecast_with_cache(
        lead_days=req.lead_days,
        model_mode=req.model_mode,
        nesterov_profile=req.nesterov_profile,
    )
    return dispatch_alerts(payload, channels=req.channels, min_level=4, dry_run=req.dry_run)


@app.get("/api/alerts/history")
def alert_history(limit: int = Query(20, ge=1, le=100)) -> Dict[str, Any]:
    return {"items": read_alert_history(limit=limit)}


# Phục vụ trực tiếp bản build frontend & PWA (manifest, service worker, icons)
FRONTEND_DIST: Path = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
    icons_dir = FRONTEND_DIST / "icons"
    if icons_dir.exists():
        app.mount("/icons", StaticFiles(directory=str(icons_dir)), name="icons")

    @app.get("/manifest.webmanifest")
    def serve_manifest() -> FileResponse:
        return FileResponse(str(FRONTEND_DIST / "manifest.webmanifest"), media_type="application/manifest+json")

    @app.get("/sw.js")
    def serve_sw() -> FileResponse:
        return FileResponse(str(FRONTEND_DIST / "sw.js"), media_type="application/javascript")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIST / "index.html"))
