"""Pipeline gọi Google Earth Engine API thực tế (Nesterov ERA5+CHIRPS+GFS, VIIRS NOAA-20, Tile Raster) + Cache + chế độ DEMO."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    DALAT_BBOX,
    DALAT_CENTER,
    DALAT_WARDS,
    DISCLAIMER_TEXT,
    GEE_DATASETS,
    GRID_SIZE_METERS,
    GRID_STEP_LAT,
    GRID_STEP_LON,
    OUTPUT_DIR,
    RISK_LEVELS,
    WardInfo,
    get_active_nesterov_profiles,
    get_custom_boundary_geojson,
    get_env_str,
)
from .database import get_db
from .firms_loader import fetch_firms_nrt_viirs_noaa20
from .ml_model import ml_service
from .nesterov import (
    DailyWeatherRecord,
    adjust_temp_by_elevation,
    classify_nesterov,
    compute_nesterov_series,
    dewpoint_from_t_rh,
    explain_cell_drivers,
    rh_from_t_td,
)

ICT_TZ = timezone(timedelta(hours=7))
CACHE_DIR = OUTPUT_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _deterministic_noise(seed_str: str) -> float:
    """Trả về số thực ổn định trong [0, 1) từ chuỗi khóa (đảm bảo lặp lại đúng theo tọa độ & ngày)."""
    h = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def _nearest_ward(lat: float, lon: float) -> Tuple[WardInfo, float]:
    best = DALAT_WARDS[0]
    best_dist_km = 999.0
    for w in DALAT_WARDS:
        dlat = (lat - w.lat) * 111.0
        dlon = (lon - w.lon) * 108.5
        d_km = math.hypot(dlat, dlon)
        if d_km < best_dist_km:
            best_dist_km = d_km
            best = w
    return best, best_dist_km


def _risk_level_from_rf_prob(prob: Optional[float]) -> Optional[int]:
    if prob is None:
        return None
    if prob < 0.20:
        return 1
    if prob < 0.38:
        return 2
    if prob < 0.58:
        return 3
    if prob < 0.78:
        return 4
    return 5


def _empty_gee_tiles(reason: str) -> Dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "layers": {
            "sentinel2_rgb": None,
            "ndmi": None,
            "nesterov_raster": None,
        },
    }


class GEEWildfirePipeline:
    """Pipeline dữ liệu vệ tinh & khí tượng cho hệ thống cảnh báo cháy rừng Đà Lạt."""

    def __init__(self, mode: Optional[str] = None, cache_dir: Optional[Path] = None) -> None:
        self.requested_mode = (mode or get_env_str("WILDFIRE_DATA_MODE", "auto")).lower()
        self.cache_dir = cache_dir or CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._ee = None
        self._ee_initialized = False
        self._ee_init_error: Optional[str] = None
        self._compute_lock = threading.Lock()

    def _cache_ttl_minutes(self, source_mode: str = "DEMO_SIMULATED") -> int:
        raw = get_env_str("FORECAST_CACHE_TTL_MINUTES", "360")
        try:
            configured = max(5, int(raw))
        except ValueError:
            configured = 360
        # Tile URL từ GEE hết hạn sau vài giờ nên giới hạn tối đa 180 phút ở chế độ LIVE_GEE
        return min(configured, 180) if source_mode == "LIVE_GEE" else configured

    def _cache_key(self, lead_days: int, model_mode: str, nesterov_profile: str) -> str:
        return f"forecast_cache:{model_mode}:{nesterov_profile}:D+{lead_days}"

    def _cache_path(self, lead_days: int, model_mode: str, nesterov_profile: str) -> Path:
        return self.cache_dir / f"forecast_{model_mode}_{nesterov_profile}_D+{lead_days}.json"

    def load_cached_forecast(
        self,
        lead_days: int,
        model_mode: str,
        nesterov_profile: str,
        expected_forecast_date: str,
    ) -> Optional[Dict[str, Any]]:
        """Đọc kết quả dự báo đã tính sẵn (ưu tiên đĩa cục bộ, sau đó PostgreSQL Cloud để không mất khi Render ngủ đông)."""
        data: Optional[Dict[str, Any]] = None
        path = self._cache_path(lead_days, model_mode, nesterov_profile)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = None

        if data is None:
            try:
                db_cached = get_db().get_setting(self._cache_key(lead_days, model_mode, nesterov_profile))
                if isinstance(db_cached, dict):
                    data = db_cached
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except Exception:  # noqa: BLE001
                data = None

        if data is None:
            return None

        if data.get("forecast_date") != expected_forecast_date:
            return None
        if data.get("status") == "ERROR_DISCONNECTED":
            return None

        # Nếu người dùng bắt buộc chế độ GEE thật nhưng cache là DEMO -> bỏ qua cache
        if self.requested_mode == "gee" and data.get("source_mode") != "LIVE_GEE":
            return None

        cached_at_iso = data.get("cache_info", {}).get("cached_at_utc")
        if not cached_at_iso:
            return None
        try:
            cached_dt = datetime.fromisoformat(cached_at_iso)
        except ValueError:
            return None

        ttl_min = self._cache_ttl_minutes(data.get("source_mode", "DEMO_SIMULATED"))
        age_min = (datetime.now(timezone.utc) - cached_dt).total_seconds() / 60.0
        if age_min > ttl_min:
            return None

        data["cache_info"] = {
            "hit": True,
            "cached_at_utc": cached_at_iso,
            "cached_at_ict": cached_dt.astimezone(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT"),
            "age_minutes": round(age_min, 1),
            "ttl_minutes": ttl_min,
        }
        return data

    def save_forecast_cache(
        self,
        payload: Dict[str, Any],
        lead_days: int,
        model_mode: str,
        nesterov_profile: str,
    ) -> None:
        """Lưu kết quả dự báo hợp lệ xuống đĩa VÀ PostgreSQL Cloud (bền vững qua giấc ngủ của Render Free)."""
        if payload.get("status") == "ERROR_DISCONNECTED":
            return
        now_utc = datetime.now(timezone.utc)
        ttl_min = self._cache_ttl_minutes(payload.get("source_mode", "DEMO_SIMULATED"))
        payload["cache_info"] = {
            "hit": False,
            "cached_at_utc": now_utc.isoformat(),
            "cached_at_ict": now_utc.astimezone(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT"),
            "age_minutes": 0.0,
            "ttl_minutes": ttl_min,
        }
        path = self._cache_path(lead_days, model_mode, nesterov_profile)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            db = get_db()
            db.save_ward_snapshots(payload)
            db.set_setting(self._cache_key(lead_days, model_mode, nesterov_profile), payload)
        except Exception:  # noqa: BLE001
            pass

    def get_forecast_with_cache(
        self,
        lead_days: int = 1,
        model_mode: str = "combined",
        nesterov_profile: str = "standard",
        reference_date: Optional[str] = None,
        scenario: str = "normal",
        use_cache: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Lấy dự báo ưu tiên từ cache (đĩa/PostgreSQL); dùng khóa single-flight tránh 2 request GEE chạy chồng nhau gây 502."""
        lead_days = max(0, min(3, int(lead_days)))
        can_cache = use_cache and scenario == "normal" and reference_date is None

        if can_cache and not force_refresh:
            expected_date = (datetime.now(ICT_TZ) + timedelta(days=lead_days)).strftime("%Y-%m-%d")
            cached = self.load_cached_forecast(lead_days, model_mode, nesterov_profile, expected_date)
            if cached is not None:
                return cached

        with self._compute_lock:
            # Kiểm tra lại cache sau khi vào khóa (tránh tính lại nếu request khác vừa tính xong)
            if can_cache and not force_refresh:
                expected_date = (datetime.now(ICT_TZ) + timedelta(days=lead_days)).strftime("%Y-%m-%d")
                cached = self.load_cached_forecast(lead_days, model_mode, nesterov_profile, expected_date)
                if cached is not None:
                    return cached

            payload = self.run_forecast(
                lead_days=lead_days,
                model_mode=model_mode,
                nesterov_profile=nesterov_profile,
                reference_date=reference_date,
                scenario=scenario,
            )

            if can_cache and payload.get("status") != "ERROR_DISCONNECTED":
                self.save_forecast_cache(payload, lead_days, model_mode, nesterov_profile)
            else:
                now_utc = datetime.now(timezone.utc)
                payload["cache_info"] = {
                    "hit": False,
                    "cached_at_utc": now_utc.isoformat(),
                    "cached_at_ict": now_utc.astimezone(ICT_TZ).strftime("%Y-%m-%d %H:%M ICT"),
                    "age_minutes": 0.0,
                    "ttl_minutes": 0,
                }
            return payload

    def try_init_ee(self) -> bool:
        """Khởi tạo kết nối Google Earth Engine API bằng Service Account hoặc xác thực OAuth cục bộ."""
        if self._ee_initialized:
            return True
        if self.requested_mode == "demo":
            self._ee_init_error = "Đang chạy ở chế độ DEMO (WILDFIRE_DATA_MODE=demo)."
            return False

        try:
            import ee  # type: ignore

            project_id = get_env_str("GEE_PROJECT_ID")
            sa_email = get_env_str("GEE_SERVICE_ACCOUNT_EMAIL")
            sa_key_path = get_env_str("GEE_PRIVATE_KEY_PATH")
            sa_key_json = get_env_str("GEE_SERVICE_ACCOUNT_JSON")

            resolved_key_path = ""
            if sa_key_path:
                kp = Path(sa_key_path)
                if not kp.is_absolute():
                    kp = OUTPUT_DIR.parents[1] / kp
                resolved_key_path = str(kp)

            if sa_key_json:
                from google.oauth2 import service_account  # type: ignore

                raw_json = sa_key_json.strip()
                # Xử lý trường hợp nền tảng Cloud bọc thêm dấu nháy kép hoặc escape \n hai lần
                if (raw_json.startswith("'") and raw_json.endswith("'")) or (
                    raw_json.startswith('"') and raw_json.endswith('"')
                ):
                    raw_json = raw_json[1:-1]
                info = json.loads(raw_json, strict=False)
                if isinstance(info, str):
                    info = json.loads(info, strict=False)
                if "private_key" in info and isinstance(info["private_key"], str):
                    info["private_key"] = info["private_key"].replace("\\n", "\n")
                creds = service_account.Credentials.from_service_account_info(
                    info,
                    scopes=[
                        "https://www.googleapis.com/auth/earthengine",
                        "https://www.googleapis.com/auth/cloud-platform",
                    ],
                )
                ee.Initialize(credentials=creds, project=project_id or info.get("project_id") or None)
            elif resolved_key_path and os.path.exists(resolved_key_path):
                from google.oauth2 import service_account  # type: ignore

                info = json.loads(Path(resolved_key_path).read_text(encoding="utf-8"))
                if "private_key" in info and isinstance(info["private_key"], str):
                    info["private_key"] = info["private_key"].replace("\\n", "\n")
                creds = service_account.Credentials.from_service_account_info(
                    info,
                    scopes=[
                        "https://www.googleapis.com/auth/earthengine",
                        "https://www.googleapis.com/auth/cloud-platform",
                    ],
                )
                ee.Initialize(credentials=creds, project=project_id or info.get("project_id") or None)
            else:
                ee.Initialize(project=project_id or None)

            self._ee = ee
            self._ee_initialized = True
            self._ee_init_error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self._ee_initialized = False
            self._ee_init_error = str(exc)
            return False

    def get_data_freshness(
        self,
        reference_dt: Optional[datetime] = None,
        scenario: str = "normal",
    ) -> Dict[str, Any]:
        """Trả về ngày/giờ dữ liệu mới nhất của từng nguồn vệ tinh & khí tượng."""
        now_ict = (reference_dt or datetime.now(ICT_TZ)).astimezone(ICT_TZ)
        now_utc = now_ict.astimezone(timezone.utc)

        if scenario == "gee_disconnected":
            return {
                "checked_at_ict": now_ict.strftime("%Y-%m-%d %H:%M ICT"),
                "connection_status": "DISCONNECTED",
                "warning": (
                    "Mất kết nối Google Earth Engine / API vệ tinh. Hệ thống TỪ CHỐI hiển thị "
                    "mức 'An toàn' giả; vui lòng kiểm tra xác thực GEE hoặc mạng."
                ),
                "sources": [
                    {
                        "key": k,
                        "name": v["name"],
                        "ee_id": v["ee_id"],
                        "purpose": v["purpose"],
                        "latest_utc": None,
                        "age_hours": None,
                        "status": "ERROR",
                        "note": "Không thể truy vấn Earth Engine Catalog.",
                    }
                    for k, v in GEE_DATASETS.items()
                ],
            }

        if self.requested_mode in {"gee", "auto"} and self.try_init_ee() and scenario == "normal":
            return self._query_live_gee_freshness(now_ict, now_utc)

        offsets_hours = {
            "sentinel2": 432 if scenario == "heavy_cloud" else 74,
            "cloud_score_plus": 432 if scenario == "heavy_cloud" else 74,
            "era5_land": 144,
            "gfs": None if scenario == "missing_weather" else 4,
            "chirps": 72,
            "srtm": 0,
            "worldcover": 0,
            "viirs_noaa20": 3,
        }

        sources: List[Dict[str, Any]] = []
        for key, meta in GEE_DATASETS.items():
            off = offsets_hours[key]
            if key in {"srtm", "worldcover"}:
                sources.append({
                    "key": key,
                    "name": meta["name"],
                    "ee_id": meta["ee_id"],
                    "purpose": meta["purpose"],
                    "latest_utc": "2021-01-01 (Tĩnh)" if key == "worldcover" else "2000-02-11 (Tĩnh)",
                    "age_hours": 0,
                    "status": "STATIC",
                    "note": meta["cadence"],
                })
                continue

            if off is None:
                sources.append({
                    "key": key,
                    "name": meta["name"],
                    "ee_id": meta["ee_id"],
                    "purpose": meta["purpose"],
                    "latest_utc": None,
                    "age_hours": None,
                    "status": "MISSING",
                    "note": "Thiếu bản tin dự báo GFS — không thể tính chỉ số nguy cơ an toàn.",
                })
                continue

            latest_dt = now_utc - timedelta(hours=off)
            if scenario == "heavy_cloud" and key in {"sentinel2", "cloud_score_plus"}:
                status = "STALE"
                note = "Mây dày che phủ >90% trong 15 ngày qua; đang dùng ảnh sạch cũ hơn (18 ngày)."
            elif key in {"era5_land", "chirps"}:
                status = "DELAYED_NORMAL"
                note = f"Độ trễ tự nhiên ~{off // 24} ngày (dùng GFS bù cho vận hành hằng ngày)."
            else:
                status = "FRESH"
                note = meta["cadence"]

            sources.append({
                "key": key,
                "name": meta["name"],
                "ee_id": meta["ee_id"],
                "purpose": meta["purpose"],
                "latest_utc": latest_dt.strftime("%Y-%m-%d %H:%M UTC"),
                "age_hours": off,
                "status": status,
                "note": note,
            })

        return {
            "checked_at_ict": now_ict.strftime("%Y-%m-%d %H:%M ICT"),
            "connection_status": "DEMO_MODE",
            "warning": (
                "Đang chạy dữ liệu mô phỏng địa hình/khí hậu Đà Lạt (DEMO_MODE) do chưa kết nối khóa Google Earth Engine. "
                "Chạy `earthengine authenticate` hoặc điền GEE_PROJECT_ID trong .env để chuyển sang ảnh vệ tinh trực tiếp."
            ),
            "terra_notice": "Không sử dụng MODIS Terra (vệ tinh Terra đã ngừng quan sát từ 01/12/2026); dùng VIIRS NOAA-20 làm nguồn điểm cháy chính.",
            "sources": sources,
        }

    def _query_live_gee_freshness(self, now_ict: datetime, now_utc: datetime) -> Dict[str, Any]:
        """Truy vấn gộp toàn bộ tuổi dữ liệu từ GEE chỉ trong 1 lần gọi RPC (nhanh gấp 5 lần so với gọi lẻ từng nguồn)."""
        ee = self._ee
        roi = ee.Geometry.Rectangle(list(DALAT_BBOX))
        sources: List[Dict[str, Any]] = []
        window_days = {
            "sentinel2": 30,
            "cloud_score_plus": 30,
            "era5_land": 30,
            "gfs": 5,
            "chirps": 75,
            "viirs_noaa20": 10,
        }
        end_str = (now_utc + timedelta(days=2)).strftime("%Y-%m-%d")

        # Gộp cả 6 truy vấn vào 1 ee.Dictionary duy nhất -> chỉ tốn 1 HTTP round-trip!
        ts_exprs: Dict[str, Any] = {}
        for key, meta in GEE_DATASETS.items():
            if key in {"srtm", "worldcover"}:
                continue
            start_str = (now_utc - timedelta(days=window_days.get(key, 30))).strftime("%Y-%m-%d")
            col = (
                ee.ImageCollection(meta["ee_id"])
                .filterDate(start_str, end_str)
                .filterBounds(roi)
                .limit(1, "system:time_start", False)
            )
            ts_exprs[key] = ee.Algorithms.If(col.size().gt(0), col.first().get("system:time_start"), None)

        ts_map: Dict[str, Any] = {}
        try:
            ts_map = ee.Dictionary(ts_exprs).getInfo() or {}
        except Exception:  # noqa: BLE001
            ts_map = {}

        for key, meta in GEE_DATASETS.items():
            if key in {"srtm", "worldcover"}:
                sources.append({
                    "key": key,
                    "name": meta["name"],
                    "ee_id": meta["ee_id"],
                    "purpose": meta["purpose"],
                    "latest_utc": "Lớp tĩnh trên GEE",
                    "age_hours": 0,
                    "status": "STATIC",
                    "note": meta["cadence"],
                })
                continue

            ts_ms = ts_map.get(key)
            if ts_ms is None:
                sources.append({
                    "key": key,
                    "name": meta["name"],
                    "ee_id": meta["ee_id"],
                    "purpose": meta["purpose"],
                    "latest_utc": None,
                    "age_hours": None,
                    "status": "ERROR",
                    "note": "Không có ảnh trong cửa sổ kiểm tra GEE.",
                })
            else:
                dt_utc = datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=timezone.utc)
                age_h = max(0, int((now_utc - dt_utc).total_seconds() // 3600))
                status = "FRESH" if age_h <= 120 else "DELAYED_NORMAL"
                sources.append({
                    "key": key,
                    "name": meta["name"],
                    "ee_id": meta["ee_id"],
                    "purpose": meta["purpose"],
                    "latest_utc": dt_utc.strftime("%Y-%m-%d %H:%M UTC"),
                    "age_hours": age_h,
                    "status": status,
                    "note": meta["cadence"],
                })

        return {
            "checked_at_ict": now_ict.strftime("%Y-%m-%d %H:%M ICT"),
            "connection_status": "LIVE_GEE",
            "warning": None,
            "terra_notice": "Sử dụng VIIRS NOAA-20 (không dùng MODIS Terra sau 01/12/2026).",
            "sources": sources,
        }

    def run_forecast(
        self,
        lead_days: int = 1,
        model_mode: str = "combined",
        nesterov_profile: str = "standard",
        reference_date: Optional[str] = None,
        scenario: str = "normal",
    ) -> Dict[str, Any]:
        """Chạy dự báo nguy cơ cháy rừng lưới 500 m cho ngày D+lead_days (0..3)."""
        lead_days = max(0, min(3, int(lead_days)))
        now_ict = datetime.now(ICT_TZ)
        if reference_date:
            base_dt = datetime.strptime(reference_date, "%Y-%m-%d").replace(tzinfo=ICT_TZ)
        else:
            base_dt = now_ict
        target_dt = base_dt + timedelta(days=lead_days)
        target_date_str = target_dt.strftime("%Y-%m-%d")

        freshness = self.get_data_freshness(reference_dt=base_dt, scenario=scenario)

        if scenario == "gee_disconnected" or (self.requested_mode == "gee" and not self.try_init_ee()):
            return {
                "status": "ERROR_DISCONNECTED",
                "source_mode": "DISCONNECTED",
                "reference_date": base_dt.strftime("%Y-%m-%d"),
                "forecast_date": target_date_str,
                "lead_days": lead_days,
                "model_mode": model_mode,
                "nesterov_profile": nesterov_profile,
                "error_message": (
                    "Không thể kết nối Google Earth Engine. Hệ thống KHÔNG hiển thị trạng thái 'An toàn' giả. "
                    f"Chi tiết: {self._ee_init_error or 'Mô phỏng kịch bản mất kết nối Giai đoạn 6.'}"
                ),
                "disclaimer": DISCLAIMER_TEXT,
                "center": {"lat": DALAT_CENTER[0], "lon": DALAT_CENTER[1]},
                "grid_size_m": GRID_SIZE_METERS,
                "summary": {
                    "total_forest_cells": 0,
                    "no_data_cells": 0,
                    "alert_cells_iv_v": 0,
                    "level_counts": {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "no_data": 0},
                    "max_level": None,
                    "max_nesterov_p": None,
                },
                "cells": [],
                "wards": [],
                "viirs_hotspots": [],
                "gee_tiles": _empty_gee_tiles("Mất kết nối Google Earth Engine."),
                "freshness": freshness,
            }

        if self.requested_mode in {"gee", "auto"} and self.try_init_ee() and scenario == "normal":
            try:
                return self._run_live_gee_forecast(
                    base_dt=base_dt,
                    target_dt=target_dt,
                    lead_days=lead_days,
                    model_mode=model_mode,
                    nesterov_profile=nesterov_profile,
                    freshness=freshness,
                )
            except Exception as exc:  # noqa: BLE001
                if self.requested_mode == "gee":
                    raise
                freshness["warning"] = f"Truy vấn GEE trực tiếp lỗi ({exc}); tạm chuyển sang chế độ DEMO có cảnh báo."

        return self._run_dalat_grid_model(
            base_dt=base_dt,
            target_dt=target_dt,
            lead_days=lead_days,
            model_mode=model_mode,
            nesterov_profile=nesterov_profile,
            scenario=scenario,
            freshness=freshness,
        )

    def _build_gee_nesterov_and_weather(
        self,
        ee: Any,
        roi: Any,
        srtm: Any,
        base_dt: datetime,
        lead_days: int,
        rain_reset_mm: float,
    ) -> Tuple[Any, Any]:
        """Tính chuỗi Nesterov P & số ngày không mưa THẬT từ ERA5-Land + CHIRPS (30 ngày) nối tiếp GFS 06 UTC (D+lead_days)."""
        now_utc = base_dt.astimezone(timezone.utc)
        recent_start = (now_utc - timedelta(days=45)).strftime("%Y-%m-%d")
        recent_end = (now_utc + timedelta(days=2)).strftime("%Y-%m-%d")

        # 1. Xác định mốc mới nhất có ERA5-Land (đã lọc 45 ngày gần nhất để chạy < 1s)
        era5_latest_img = (
            ee.ImageCollection(GEE_DATASETS["era5_land"]["ee_id"])
            .filterDate(recent_start, recent_end)
            .filterBounds(roi)
            .limit(1, "system:time_start", False)
            .first()
        )
        era5_end_raw = ee.Date(era5_latest_img.get("system:time_start"))
        # Làm tròn về 00:00 UTC của ngày ERA5 hoàn chỉnh gần nhất để luôn có đủ khung 06:00 UTC
        era5_end_day = ee.Date.fromYMD(
            era5_end_raw.get("year"), era5_end_raw.get("month"), era5_end_raw.get("day")
        )
        era5_start = era5_end_day.advance(-24, "day")

        # Độ cao tham chiếu trung bình cao nguyên Đà Lạt (1.450 m) để hiệu chỉnh lapse-rate theo SRTM (tránh maxPixels)
        ref_elev = ee.Image.constant(1450.0)
        delta_elev = srtm.subtract(ref_elev)

        # 2. Cộng dồn Nesterov P & dry_days theo từng ngày trên cửa sổ 24 ngày hoàn chỉnh (ERA5-Land + CHIRPS)
        day_offsets = ee.List.sequence(0, 23)
        init_state = ee.Image.cat([
            ee.Image.constant(0).toFloat().rename("nesterov_P"),
            ee.Image.constant(0).toFloat().rename("dry_days"),
        ]).clip(roi)

        def _accumulate_era5_day(offset, acc_img):
            acc = ee.Image(acc_img)
            d0 = era5_start.advance(ee.Number(offset), "day")
            d1 = d0.advance(1, "day")

            day_col = (
                ee.ImageCollection(GEE_DATASETS["era5_land"]["ee_id"])
                .filterBounds(roi)
                .filterDate(d0, d1)
            )
            at_06_col = day_col.filter(ee.Filter.calendarRange(6, 6, "hour"))

            def _compute_day_update():
                hourly = ee.Image(at_06_col.first())
                t_c = hourly.select("temperature_2m").subtract(273.15).add(delta_elev.multiply(-0.0065))
                td_c = hourly.select("dewpoint_temperature_2m").subtract(273.15).add(delta_elev.multiply(-0.002)).min(t_c)

                chirps_col = ee.ImageCollection(GEE_DATASETS["chirps"]["ee_id"]).filterBounds(roi).filterDate(d0, d1)
                era5_rain_mm = day_col.select("total_precipitation_hourly").sum().multiply(1000.0).unmask(0).rename("rain_mm")
                rain_img = ee.Image(
                    ee.Algorithms.If(
                        chirps_col.size().gt(0),
                        chirps_col.sum().select([0], ["rain_mm"]).unmask(0),
                        era5_rain_mm,
                    )
                )
                daily_term = t_c.max(0).multiply(t_c.subtract(td_c).max(0))
                is_rain = rain_img.gte(rain_reset_mm)
                new_p = acc.select("nesterov_P").add(daily_term).where(is_rain, 0).rename("nesterov_P")
                new_dry = acc.select("dry_days").add(1).where(is_rain, 0).rename("dry_days")
                return ee.Image.cat([new_p, new_dry])

            return ee.Image(ee.Algorithms.If(at_06_col.size().gt(0), _compute_day_update(), acc))

        hist_state = ee.Image(day_offsets.iterate(_accumulate_era5_day, init_state))

        # 3. Nối tiếp bằng GFS 0.25° gần thời gian thực (06 UTC = 13h ICT) cho các ngày dự báo D+0..D+lead_days
        gfs_recent_start = (now_utc - timedelta(days=3)).strftime("%Y-%m-%d")
        latest_gfs = (
            ee.ImageCollection(GEE_DATASETS["gfs"]["ee_id"])
            .filterDate(gfs_recent_start, recent_end)
            .limit(1, "creation_time", False)
            .first()
        )
        creation_ms = latest_gfs.get("creation_time")
        creation_dt = ee.Date(creation_ms)
        gfs_run_col = (
            ee.ImageCollection(GEE_DATASETS["gfs"]["ee_id"])
            .filterDate(gfs_recent_start, (now_utc + timedelta(days=5)).strftime("%Y-%m-%d"))
            .filter(ee.Filter.eq("creation_time", creation_ms))
        )

        target_weather = None
        state_img = hist_state
        for step_d in range(0, lead_days + 1):
            step_day_str = (base_dt + timedelta(days=step_d)).strftime("%Y-%m-%d")
            step_13h = ee.Date(step_day_str).advance(6, "hour")
            lead_h = step_13h.difference(creation_dt, "hour").round().max(0)

            gfs_cand = (
                gfs_run_col
                .filter(ee.Filter.gte("forecast_hours", lead_h.subtract(6)))
                .filter(ee.Filter.lte("forecast_hours", lead_h.add(6)))
                .sort("forecast_hours")
            )
            gfs_step = ee.Image(
                ee.Algorithms.If(gfs_cand.size().gt(0), gfs_cand.first(), gfs_run_col.sort("forecast_hours").first())
            )

            t_adj = gfs_step.select("temperature_2m_above_ground").add(delta_elev.multiply(-0.0065)).rename("T_13h_C")
            rh_raw = gfs_step.select("relative_humidity_2m_above_ground").clamp(5, 100).rename("RH_13h_pct")
            td_adj = gfs_step.select("dew_point_temperature_2m_above_ground").add(
                delta_elev.multiply(-0.002)
            ).min(t_adj).rename("Td_13h_C")

            wind_ms = gfs_step.select("u_component_of_wind_10m_above_ground").hypot(
                gfs_step.select("v_component_of_wind_10m_above_ground")
            ).rename("wind_ms")

            rain_win = (
                gfs_run_col
                .filter(ee.Filter.gt("forecast_hours", lead_h.subtract(24)))
                .filter(ee.Filter.lte("forecast_hours", lead_h))
                .filter(ee.Filter.listContains("system:band_names", "precipitation_rate"))
                .select("precipitation_rate")
            )
            rain_24h = ee.Image(
                ee.Algorithms.If(
                    rain_win.size().gt(0),
                    rain_win.mean().multiply(86400.0).unmask(0).rename("rain_mm"),
                    ee.Image.constant(0).toFloat().rename("rain_mm"),
                )
            )

            daily_term = t_adj.max(0).multiply(t_adj.subtract(td_adj).max(0))
            is_rain = rain_24h.gte(rain_reset_mm)
            upd_p = state_img.select("nesterov_P").add(daily_term).where(is_rain, 0).rename("nesterov_P")
            upd_dry = state_img.select("dry_days").add(1).where(is_rain, 0).rename("dry_days")
            state_img = ee.Image.cat([upd_p, upd_dry])
            target_weather = ee.Image.cat([t_adj, td_adj, rh_raw, wind_ms, rain_24h])

        return state_img.clip(roi), target_weather.clip(roi)

    def _fetch_live_viirs_hotspots(self, ee: Any, roi: Any, base_dt: datetime) -> List[Dict[str, Any]]:
        """Lấy điểm cháy VIIRS NOAA-20 thực tế: ưu tiên NASA FIRMS NRT API nếu có MAP_KEY, ngược lại đọc trực tiếp GEE."""
        firms_points = fetch_firms_nrt_viirs_noaa20(days=2, bbox=DALAT_BBOX)
        if firms_points:
            for pt in firms_points:
                ward, _ = _nearest_ward(pt["lat"], pt["lon"])
                pt["ward_name"] = ward.name
                pt["sub_compartment"] = ward.sub_compartment
            return firms_points

        hotspots: List[Dict[str, Any]] = []
        try:
            end_d = ee.Date(base_dt.strftime("%Y-%m-%d")).advance(1, "day")
            start_d = end_d.advance(-3, "day")
            viirs_col = (
                ee.ImageCollection(GEE_DATASETS["viirs_noaa20"]["ee_id"])
                .filterDate(start_d, end_d)
                .filterBounds(roi)
                .sort("system:time_start", False)
            )
            fire_img = viirs_col.select(["confidence", "frp", "acq_epoch"]).max()
            fire_mask = fire_img.select("confidence").gt(0).selfMask()
            pts = (
                fire_img.updateMask(fire_mask)
                .sample(region=roi, scale=375, geometries=True, numPixels=50)
                .getInfo()
            )
            conf_map = {1: "low", 2: "nominal", 3: "high"}
            for idx, feat in enumerate(pts.get("features", [])):
                lon, lat = feat["geometry"]["coordinates"]
                props = feat.get("properties", {})
                ward, _ = _nearest_ward(lat, lon)
                conf_code = int(props.get("confidence", 2) or 2)
                frp_val = float(props.get("frp", 0.0) or 0.0)
                epoch_s = props.get("acq_epoch")
                if epoch_s:
                    obs_utc = datetime.fromtimestamp(float(epoch_s), tz=timezone.utc)
                else:
                    obs_utc = base_dt.astimezone(timezone.utc)
                obs_ict = obs_utc.astimezone(ICT_TZ)
                hotspots.append({
                    "hotspot_id": f"GEE-VIIRS-{idx + 1:03d}",
                    "satellite": "NOAA-20 VIIRS (GEE LANCE C2)",
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "ward_name": ward.name,
                    "sub_compartment": ward.sub_compartment,
                    "observed_ict": obs_ict.strftime("%Y-%m-%d %H:%M ICT"),
                    "observed_utc": obs_utc.strftime("%Y-%m-%d %H:%M UTC"),
                    "confidence": conf_map.get(conf_code, "nominal"),
                    "frp_mw": round(frp_val, 1),
                    "in_forest": True,
                    "note": "Điểm dị thường nhiệt thực tế từ NASA/LANCE/NOAA20_VIIRS/C2 trên GEE; cần kiểm lâm xác minh.",
                })
        except Exception:  # noqa: BLE001
            return []
        return hotspots

    @staticmethod
    def _build_gee_tile_layers(
        s2_rgb: Any,
        s2_ndmi: Any,
        risk_raster: Any,
        forest_mask: Any,
        roi: Any,
    ) -> Dict[str, Any]:
        """Xuất các đường dẫn XYZ Tile thật (`getMapId`) từ Google Earth Engine để Leaflet hiển thị trực tiếp."""
        layers: Dict[str, Optional[Dict[str, Any]]] = {
            "sentinel2_rgb": None,
            "ndmi": None,
            "nesterov_raster": None,
        }

        def _extract_url(ee_img: Any, vis: Dict[str, Any]) -> Optional[str]:
            try:
                map_id = ee_img.getMapId(vis)
                fetcher = map_id.get("tile_fetcher")
                if fetcher is not None and hasattr(fetcher, "url_format"):
                    return str(fetcher.url_format)
                if "tile_url" in map_id:
                    return str(map_id["tile_url"])
            except Exception:  # noqa: BLE001
                return None
            return None

        rgb_url = _extract_url(
            s2_rgb.clip(roi),
            {"bands": ["B4", "B3", "B2"], "min": 200, "max": 2800, "gamma": 1.2},
        )
        if rgb_url:
            layers["sentinel2_rgb"] = {
                "label": "Ảnh màu thật Sentinel-2 (GEE)",
                "url": rgb_url,
                "opacity": 0.9,
            }

        ndmi_url = _extract_url(
            s2_ndmi.updateMask(forest_mask).clip(roi),
            {"min": -0.2, "max": 0.45, "palette": ["#8D2D1E", "#E67E22", "#F4D03F", "#52BE80", "#145A32"]},
        )
        if ndmi_url:
            layers["ndmi"] = {
                "label": "Độ ẩm tán lá NDMI (GEE)",
                "url": ndmi_url,
                "opacity": 0.8,
            }

        nest_url = _extract_url(
            risk_raster.updateMask(forest_mask).clip(roi),
            {"min": 1, "max": 5, "palette": ["#2E7D32", "#8BC34A", "#FBC02D", "#F57C00", "#C62828"]},
        )
        if nest_url:
            layers["nesterov_raster"] = {
                "label": "Raster Nesterov 500m (GEE)",
                "url": nest_url,
                "opacity": 0.78,
            }

        has_any = any(v is not None for v in layers.values())
        return {
            "available": has_any,
            "reason": None if has_any else "Không thể tạo Tile URL từ Google Earth Engine.",
            "layers": layers,
        }

    @staticmethod
    def _get_active_roi_ee(ee: Any) -> Any:
        """Lấy ranh giới Đà Lạt cho GEE: ưu tiên GeoJSON tiểu khu Kiểm lâm lưu trong DB/đĩa nếu có."""
        geo = get_custom_boundary_geojson()
        if geo:
            try:
                if geo.get("type") == "FeatureCollection":
                    return ee.FeatureCollection(geo).geometry()
                if geo.get("type") == "Feature":
                    return ee.Feature(geo).geometry()
                return ee.Geometry(geo)
            except Exception:  # noqa: BLE001
                pass
        return ee.Geometry.Rectangle(list(DALAT_BBOX))

    def _run_live_gee_forecast(
        self,
        base_dt: datetime,
        target_dt: datetime,
        lead_days: int,
        model_mode: str,
        nesterov_profile: str,
        freshness: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Truy vấn toàn bộ ảnh & lưới vuông 500 m phủ kín rừng thực tế từ Google Earth Engine."""
        ee = self._ee
        roi = self._get_active_roi_ee(ee)
        target_str = target_dt.strftime("%Y-%m-%d")
        profiles = get_active_nesterov_profiles()
        prof = profiles.get(nesterov_profile, profiles["standard"])
        rain_reset_mm = float(prof["rain_reset_mm"])
        t1, t2, t3, t4 = prof["thresholds"]

        # 1. Sentinel-2 SR + Cloud Score+ (chỉ dùng ảnh trước ngày dự báo)
        s2_end = ee.Date(base_dt.strftime("%Y-%m-%d"))
        s2_start = s2_end.advance(-15, "day")
        s2 = ee.ImageCollection(GEE_DATASETS["sentinel2"]["ee_id"]).filterBounds(roi).filterDate(s2_start, s2_end)
        cs = ee.ImageCollection(GEE_DATASETS["cloud_score_plus"]["ee_id"]).filterBounds(roi).filterDate(s2_start, s2_end)
        linked = s2.linkCollection(cs, ["cs_cdf"])

        def _mask_s2(img):
            mask = img.select("cs_cdf").gte(0.60)
            ndvi = img.normalizedDifference(["B8", "B4"]).rename("NDVI")
            ndmi = img.normalizedDifference(["B8", "B11"]).rename("NDMI")
            age_days = ee.Image.constant(s2_end.difference(img.date(), "day")).toFloat().rename("s2_age_days")
            return img.addBands([ndvi, ndmi, age_days]).select(["B4", "B3", "B2", "NDVI", "NDMI", "s2_age_days"]).updateMask(mask)

        s2_masked = linked.map(_mask_s2)
        s2_median = s2_masked.select(["B4", "B3", "B2", "NDVI", "NDMI"]).median()
        s2_min_age = s2_masked.select("s2_age_days").min().rename("s2_age_days")

        # 2. SRTM + WorldCover (mặt nạ rừng & khoảng cách tới nương rẫy/đô thị)
        srtm = ee.Image(GEE_DATASETS["srtm"]["ee_id"]).select("elevation").clip(roi)
        terrain = ee.Terrain.products(srtm)
        wc = ee.ImageCollection(GEE_DATASETS["worldcover"]["ee_id"]).first().select("Map").clip(roi)
        forest_binary = wc.eq(10).toFloat().rename("forest_frac")
        forest_mask = wc.eq(10).selfMask()
        dist_human = (
            wc.eq(40).Or(wc.eq(50))
            .fastDistanceTransform(256).sqrt().multiply(10).clamp(0, 5000).rename("dist_human_m")
        )

        # 3. Chuỗi Nesterov P & thời tiết 13h THẬT từ ERA5-Land + CHIRPS + GFS
        nesterov_state, weather_img = self._build_gee_nesterov_and_weather(
            ee=ee,
            roi=roi,
            srtm=srtm,
            base_dt=base_dt,
            lead_days=lead_days,
            rain_reset_mm=rain_reset_mm,
        )

        p_img = nesterov_state.select("nesterov_P")
        risk_raster = (
            ee.Image.constant(1).toByte()
            .where(p_img.gt(t1).And(p_img.lte(t2)), 2)
            .where(p_img.gt(t2).And(p_img.lte(t3)), 3)
            .where(p_img.gt(t3).And(p_img.lte(t4)), 4)
            .where(p_img.gt(t4), 5)
            .updateMask(p_img.mask())
            .rename("risk_level")
        )

        # 4. Tạo đường dẫn XYZ Tile thật cho bản đồ Leaflet
        gee_tiles = self._build_gee_tile_layers(
            s2_rgb=s2_median.select(["B4", "B3", "B2"]),
            s2_ndmi=s2_median.select("NDMI"),
            risk_raster=risk_raster,
            forest_mask=forest_mask,
            roi=roi,
        )

        # 5. Lưới vuông 500 m phủ kín đều toàn bộ vùng rừng Đà Lạt (coveringGrid + reduceRegions)
        grid_fc = roi.coveringGrid(proj="EPSG:4326", scale=GRID_SIZE_METERS)
        stack = ee.Image.cat([
            forest_binary,
            s2_median.select(["NDVI", "NDMI"]),
            s2_min_age,
            weather_img,
            nesterov_state,
            srtm,
            terrain.select(["slope", "aspect"]),
            dist_human,
        ]).clip(roi)

        reduced = (
            stack.reduceRegions(
                collection=grid_fc,
                reducer=ee.Reducer.mean(),
                scale=GRID_SIZE_METERS,
                tileScale=4,
            )
            .filter(ee.Filter.gte("forest_frac", 0.20))
        )

        # Đưa tọa độ biên ô lưới thành thuộc tính gọn nhẹ để truyền cực nhanh qua API (tránh payload GeoJSON nặng)
        def _attach_bbox_props(feat):
            coords = ee.List(feat.geometry().bounds(1).coordinates().get(0))
            sw = ee.List(coords.get(0))
            ne = ee.List(coords.get(2))
            return feat.set({
                "min_lon": sw.get(0),
                "min_lat": sw.get(1),
                "max_lon": ne.get(0),
                "max_lat": ne.get(1),
            }).setGeometry(None)

        reduced_light = reduced.map(_attach_bbox_props).getInfo()
        features = reduced_light.get("features", [])

        feature_rows: List[Dict[str, Optional[float]]] = []
        for feat in features:
            props = feat.get("properties", {})
            feature_rows.append({
                "NDVI": props.get("NDVI"),
                "NDMI": props.get("NDMI"),
                "T_13h_C": props.get("T_13h_C"),
                "Td_13h_C": props.get("Td_13h_C"),
                "RH_13h_pct": props.get("RH_13h_pct"),
                "wind_ms": props.get("wind_ms"),
                "rain_mm": props.get("rain_mm"),
                "dry_days": props.get("dry_days"),
                "nesterov_P": props.get("nesterov_P"),
                "elevation": props.get("elevation"),
                "slope": props.get("slope"),
                "aspect": props.get("aspect"),
                "dist_human_m": props.get("dist_human_m"),
            })

        rf_probs = ml_service.predict_probabilities_batch(feature_rows)

        cells: List[Dict[str, Any]] = []
        level_counts = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "no_data": 0}
        for idx, (feat, rf_prob) in enumerate(zip(features, rf_probs)):
            props = feat.get("properties", {})
            min_lat = float(props["min_lat"])
            min_lon = float(props["min_lon"])
            max_lat = float(props["max_lat"])
            max_lon = float(props["max_lon"])
            lat = (min_lat + max_lat) / 2.0
            lon = (min_lon + max_lon) / 2.0
            ward, _ = _nearest_ward(lat, lon)

            p_val = props.get("nesterov_P")
            nest_lvl, _, _, _ = classify_nesterov(p_val, profile=nesterov_profile)
            final_lvl = self._select_display_level(model_mode, nest_lvl, rf_prob)
            key = str(final_lvl) if final_lvl is not None else "no_data"
            level_counts[key] += 1
            meta = RISK_LEVELS.get(final_lvl) if final_lvl else None

            t_val = props.get("T_13h_C")
            td_val = props.get("Td_13h_C")
            rh_val = props.get("RH_13h_pct")
            ndmi_val = props.get("NDMI")
            dry_val = int(round(props["dry_days"])) if props.get("dry_days") is not None else None
            data_status = "NO_DATA" if final_lvl is None else ("DEGRADED" if ndmi_val is None else "OK")
            status_reason = (
                "Thiếu dữ liệu khí tượng tại ô lưới."
                if final_lvl is None
                else ("Mây che ảnh Sentinel-2 trong 15 ngày qua; NDMI tạm khuyết." if ndmi_val is None else None)
            )

            cells.append({
                "cell_id": f"GEE-{idx:04d}",
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "bounds": [
                    [round(min_lat, 5), round(min_lon, 5)],
                    [round(max_lat, 5), round(max_lon, 5)],
                ],
                "ward_id": ward.ward_id,
                "ward_name": ward.name,
                "sub_compartment": ward.sub_compartment,
                "risk_level": final_lvl,
                "risk_roman": meta["roman"] if meta else "?",
                "risk_label": meta["label"] if meta else "Thiếu dữ liệu",
                "risk_color": meta["color"] if meta else "#64748B",
                "nesterov_p": round(float(p_val), 1) if p_val is not None else None,
                "nesterov_level": nest_lvl,
                "rf_probability": rf_prob,
                "data_status": data_status,
                "status_reason": status_reason,
                "metrics": {
                    "temp_13h_c": round(float(t_val), 1) if t_val is not None else None,
                    "dewpoint_13h_c": round(float(td_val), 1) if td_val is not None else None,
                    "rh_13h_pct": round(float(rh_val), 1) if rh_val is not None else None,
                    "wind_ms": round(float(props["wind_ms"]), 1) if props.get("wind_ms") is not None else None,
                    "rain_24h_mm": round(float(props["rain_mm"]), 1) if props.get("rain_mm") is not None else None,
                    "dry_days": dry_val,
                    "ndvi": round(float(props["NDVI"]), 3) if props.get("NDVI") is not None else None,
                    "ndmi": round(float(ndmi_val), 3) if ndmi_val is not None else None,
                    "s2_age_days": int(round(props["s2_age_days"])) if props.get("s2_age_days") is not None else None,
                    "elevation_m": round(float(props["elevation"]), 0) if props.get("elevation") is not None else None,
                    "slope_deg": round(float(props["slope"]), 1) if props.get("slope") is not None else None,
                    "aspect_deg": round(float(props["aspect"]), 0) if props.get("aspect") is not None else None,
                    "dist_human_m": int(round(props["dist_human_m"])) if props.get("dist_human_m") is not None else None,
                },
                "drivers": explain_cell_drivers(
                    t_val, rh_val, dry_val, ndmi_val, props.get("slope"), props.get("wind_ms"), props.get("dist_human_m")
                ),
            })

        wards_agg = self._aggregate_by_ward(cells)
        hotspots = self._fetch_live_viirs_hotspots(ee=ee, roi=roi, base_dt=base_dt)

        valid_lvls = [c["risk_level"] for c in cells if c["risk_level"] is not None]
        valid_ps = [c["nesterov_p"] for c in cells if c["nesterov_p"] is not None]
        return {
            "status": "OK",
            "source_mode": "LIVE_GEE",
            "reference_date": base_dt.strftime("%Y-%m-%d"),
            "forecast_date": target_str,
            "lead_days": lead_days,
            "model_mode": model_mode,
            "nesterov_profile": nesterov_profile,
            "profile_meta": prof,
            "error_message": None,
            "disclaimer": DISCLAIMER_TEXT,
            "center": {"lat": DALAT_CENTER[0], "lon": DALAT_CENTER[1]},
            "grid_size_m": GRID_SIZE_METERS,
            "summary": {
                "total_forest_cells": len(cells),
                "no_data_cells": level_counts["no_data"],
                "alert_cells_iv_v": level_counts["4"] + level_counts["5"],
                "level_counts": level_counts,
                "max_level": max(valid_lvls) if valid_lvls else None,
                "max_nesterov_p": max(valid_ps) if valid_ps else None,
            },
            "cells": cells,
            "wards": wards_agg,
            "viirs_hotspots": hotspots,
            "gee_tiles": gee_tiles,
            "freshness": freshness,
        }

    @staticmethod
    def _select_display_level(model_mode: str, nesterov_lvl: Optional[int], rf_prob: Optional[float]) -> Optional[int]:
        if nesterov_lvl is None:
            return None
        rf_lvl = _risk_level_from_rf_prob(rf_prob)
        if model_mode == "nesterov" or rf_lvl is None:
            return nesterov_lvl
        if model_mode == "rf":
            return rf_lvl
        return max(1, min(5, int(math.ceil((nesterov_lvl + rf_lvl) / 2.0))))

    def _run_dalat_grid_model(
        self,
        base_dt: datetime,
        target_dt: datetime,
        lead_days: int,
        model_mode: str,
        nesterov_profile: str,
        scenario: str,
        freshness: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Tạo bản đồ lưới 500 m phủ các tiểu khu rừng TP. Đà Lạt theo mùa khô và địa hình thực tế (chế độ DEMO)."""
        target_str = target_dt.strftime("%Y-%m-%d")
        month = target_dt.month
        dry_season_factor = 1.0 if month in (1, 2, 3, 4) else (0.88 if month == 12 else 0.35)
        lead_heat_delta = [0.0, 0.7, 1.4, 1.9][lead_days] * dry_season_factor
        lead_rh_delta = [0.0, -3.5, -6.5, -8.5][lead_days] * dry_season_factor

        cells: List[Dict[str, Any]] = []
        level_counts = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "no_data": 0}
        feature_rows: List[Dict[str, Optional[float]]] = []
        raw_items: List[Dict[str, Any]] = []

        min_lon, min_lat, max_lon, max_lat = DALAT_BBOX
        step_lat = GRID_STEP_LAT * 2.0
        step_lon = GRID_STEP_LON * 2.0

        row_idx = 0
        lat = min_lat + step_lat / 2
        while lat < max_lat:
            col_idx = 0
            lon = min_lon + step_lon / 2
            while lon < max_lon:
                ward, dist_km = _nearest_ward(lat, lon)
                n_forest = _deterministic_noise(f"forest-{row_idx}-{col_idx}")
                if dist_km <= ward.radius_km and n_forest <= ward.forest_ratio:
                    n_topo = _deterministic_noise(f"topo-{row_idx}-{col_idx}")
                    n_day = _deterministic_noise(f"day-{target_str}-{row_idx}-{col_idx}")
                    n_human = _deterministic_noise(f"human-{row_idx}-{col_idx}")

                    elev_m = round(ward.mean_elev_m + (n_topo - 0.5) * 260.0, 0)
                    slope_deg = round(6.0 + n_topo * 24.0 + (4.0 if ward.ward_id in {"DL-P03", "DL-TN", "DL-TH"} else 0.0), 1)
                    aspect_deg = round(_deterministic_noise(f"asp-{row_idx}-{col_idx}") * 360.0, 0)
                    dist_human_m = int(120 + (n_human ** 1.4) * 2400)

                    base_temp_1450m = 21.5 + 2.4 * dry_season_factor + ward.dryness_bias * 7.5 + lead_heat_delta + (n_day - 0.5) * 2.8
                    temp_13h = round(adjust_temp_by_elevation(base_temp_1450m, elev_m, 1450.0), 1)
                    rh_13h = round(
                        max(28.0, min(92.0, 74.0 - 11.0 * dry_season_factor - ward.dryness_bias * 42.0 + lead_rh_delta + (n_day - 0.5) * 14.0)),
                        1,
                    )
                    td_13h = round(dewpoint_from_t_rh(temp_13h, rh_13h), 1)
                    wind_ms = round(2.0 + 2.0 * dry_season_factor + ward.dryness_bias * 3.2 + n_day * 1.4, 1)

                    base_dry = int(max(1, round((5.5 + ward.dryness_bias * 28.0 + lead_days * 1.5 + (n_topo - 0.35) * 11.0) * dry_season_factor)))
                    rain_24h = 0.0 if (dry_season_factor >= 0.7 and (ward.dryness_bias > -0.05 or n_day > 0.25)) else round(n_day * 6.5, 1)

                    if scenario == "missing_weather":
                        daily_records = [
                            DailyWeatherRecord(
                                date=(target_dt - timedelta(days=d)).strftime("%Y-%m-%d"),
                                temp_13h_c=None if d == 0 else temp_13h,
                                dewpoint_13h_c=None if d == 0 else td_13h,
                                rain_mm=None if d == 0 else 0.0,
                            )
                            for d in range(min(base_dry, 25), -1, -1)
                        ]
                    else:
                        daily_records = []
                        for d in range(min(base_dry, 35), -1, -1):
                            day_dt = target_dt - timedelta(days=d)
                            if d == min(base_dry, 35):
                                r_mm = 8.5
                            elif d == 0:
                                r_mm = rain_24h
                            else:
                                r_mm = 0.0
                            t_d = temp_13h - 0.06 * d
                            td_d = min(t_d, td_13h + 0.04 * d)
                            daily_records.append(
                                DailyWeatherRecord(
                                    date=day_dt.strftime("%Y-%m-%d"),
                                    temp_13h_c=t_d,
                                    dewpoint_13h_c=td_d,
                                    rain_mm=r_mm,
                                )
                            )

                    nest_res = compute_nesterov_series(daily_records, profile=nesterov_profile)

                    cloud_blocked = scenario == "heavy_cloud" and _deterministic_noise(f"cloud-{row_idx}-{col_idx}") < 0.78
                    if cloud_blocked:
                        ndvi = None
                        ndmi = None
                        s2_age_days = 18
                    else:
                        ndvi = round(max(0.28, min(0.86, 0.72 - 0.14 * dry_season_factor - ward.dryness_bias * 0.25 + (n_topo - 0.5) * 0.12)), 3)
                        ndmi = round(max(-0.18, min(0.45, 0.28 - 0.19 * dry_season_factor - ward.dryness_bias * 0.30 + (n_topo - 0.5) * 0.14)), 3)
                        s2_age_days = 3 if scenario != "heavy_cloud" else 14

                    feature_rows.append({
                        "NDVI": ndvi,
                        "NDMI": ndmi,
                        "T_13h_C": None if scenario == "missing_weather" else temp_13h,
                        "Td_13h_C": None if scenario == "missing_weather" else td_13h,
                        "RH_13h_pct": None if scenario == "missing_weather" else rh_13h,
                        "wind_ms": None if scenario == "missing_weather" else wind_ms,
                        "rain_mm": None if scenario == "missing_weather" else rain_24h,
                        "dry_days": float(nest_res.dry_days) if nest_res.dry_days is not None else None,
                        "nesterov_P": nest_res.p_value,
                        "elevation": elev_m,
                        "slope": slope_deg,
                        "aspect": aspect_deg,
                        "dist_human_m": float(dist_human_m),
                    })
                    raw_items.append({
                        "row_idx": row_idx,
                        "col_idx": col_idx,
                        "lat": lat,
                        "lon": lon,
                        "ward": ward,
                        "nest_res": nest_res,
                        "cloud_blocked": cloud_blocked,
                        "ndvi": ndvi,
                        "ndmi": ndmi,
                        "s2_age_days": s2_age_days,
                        "temp_13h": temp_13h,
                        "td_13h": td_13h,
                        "rh_13h": rh_13h,
                        "wind_ms": wind_ms,
                        "rain_24h": rain_24h,
                        "elev_m": elev_m,
                        "slope_deg": slope_deg,
                        "aspect_deg": aspect_deg,
                        "dist_human_m": dist_human_m,
                    })
                lon += step_lon
                col_idx += 1
            lat += step_lat
            row_idx += 1

        rf_probs = ml_service.predict_probabilities_batch(feature_rows)
        for item, rf_prob in zip(raw_items, rf_probs):
            ward = item["ward"]
            nest_res = item["nest_res"]
            final_lvl = self._select_display_level(model_mode, nest_res.level, rf_prob)
            data_status = nest_res.data_status
            status_reason = nest_res.status_reason
            if item["cloud_blocked"] and data_status == "OK":
                data_status = "DEGRADED"
                status_reason = "Mây dày che Sentinel-2 (>15 ngày không có ảnh sạch); NDMI tạm khuyết, chỉ số chủ yếu dựa trên khí tượng."

            lvl_key = str(final_lvl) if final_lvl is not None else "no_data"
            level_counts[lvl_key] += 1
            meta = RISK_LEVELS.get(final_lvl) if final_lvl else None
            lat_v = item["lat"]
            lon_v = item["lon"]
            temp_13h = item["temp_13h"]
            td_13h = item["td_13h"]
            rh_13h = item["rh_13h"]
            wind_ms = item["wind_ms"]
            rain_24h = item["rain_24h"]
            dist_human_m = item["dist_human_m"]

            cells.append({
                "cell_id": f"DL-{item['row_idx']:02d}{item['col_idx']:02d}",
                "lat": round(lat_v, 5),
                "lon": round(lon_v, 5),
                "bounds": [
                    [round(lat_v - step_lat / 2, 5), round(lon_v - step_lon / 2, 5)],
                    [round(lat_v + step_lat / 2, 5), round(lon_v + step_lon / 2, 5)],
                ],
                "ward_id": ward.ward_id,
                "ward_name": ward.name,
                "sub_compartment": ward.sub_compartment,
                "risk_level": final_lvl,
                "risk_roman": meta["roman"] if meta else "?",
                "risk_label": meta["label"] if meta else "Thiếu dữ liệu",
                "risk_color": meta["color"] if meta else "#64748B",
                "nesterov_p": nest_res.p_value,
                "nesterov_level": nest_res.level,
                "rf_probability": rf_prob,
                "data_status": data_status,
                "status_reason": status_reason,
                "metrics": {
                    "temp_13h_c": None if scenario == "missing_weather" else temp_13h,
                    "dewpoint_13h_c": None if scenario == "missing_weather" else td_13h,
                    "rh_13h_pct": None if scenario == "missing_weather" else round(rh_from_t_td(temp_13h, td_13h), 1),
                    "wind_ms": None if scenario == "missing_weather" else wind_ms,
                    "rain_24h_mm": None if scenario == "missing_weather" else rain_24h,
                    "dry_days": nest_res.dry_days,
                    "ndvi": item["ndvi"],
                    "ndmi": item["ndmi"],
                    "s2_age_days": item["s2_age_days"],
                    "elevation_m": item["elev_m"],
                    "slope_deg": item["slope_deg"],
                    "aspect_deg": item["aspect_deg"],
                    "dist_human_m": dist_human_m,
                },
                "drivers": explain_cell_drivers(
                    None if scenario == "missing_weather" else temp_13h,
                    None if scenario == "missing_weather" else rh_13h,
                    nest_res.dry_days,
                    item["ndmi"],
                    item["slope_deg"],
                    None if scenario == "missing_weather" else wind_ms,
                    float(dist_human_m),
                ),
            })

        wards_agg = self._aggregate_by_ward(cells)
        hotspots = self._generate_recent_viirs_hotspots(base_dt, cells)

        valid_lvls = [c["risk_level"] for c in cells if c["risk_level"] is not None]
        valid_ps = [c["nesterov_p"] for c in cells if c["nesterov_p"] is not None]

        overall_status = "OK"
        error_msg = None
        if scenario == "missing_weather":
            overall_status = "NO_DATA_WEATHER"
            error_msg = (
                "Thiếu dữ liệu thời tiết dự báo GFS lúc 13h (06 UTC). Tất cả ô lưới được chuyển sang "
                "'Thiếu dữ liệu' (màu xám) — hệ thống không hiển thị mức 'An toàn' giả."
            )
        elif scenario == "heavy_cloud":
            overall_status = "DEGRADED_CLOUD"
            error_msg = (
                "Cảnh báo mây dày: hơn 75% ô rừng Đà Lạt không có ảnh Sentinel-2 sạch trong 15 ngày qua. "
                "Độ ẩm tán lá NDMI tạm thiếu hoặc dùng ảnh cũ (>14 ngày); độ tin cậy giảm."
            )

        return {
            "status": overall_status,
            "source_mode": "DEMO_SIMULATED",
            "reference_date": base_dt.strftime("%Y-%m-%d"),
            "forecast_date": target_str,
            "lead_days": lead_days,
            "model_mode": model_mode,
            "nesterov_profile": nesterov_profile,
            "profile_meta": get_active_nesterov_profiles().get(nesterov_profile, get_active_nesterov_profiles()["standard"]),
            "error_message": error_msg,
            "disclaimer": DISCLAIMER_TEXT,
            "center": {"lat": DALAT_CENTER[0], "lon": DALAT_CENTER[1]},
            "grid_size_m": GRID_SIZE_METERS,
            "summary": {
                "total_forest_cells": len(cells),
                "no_data_cells": level_counts["no_data"],
                "alert_cells_iv_v": level_counts["4"] + level_counts["5"],
                "level_counts": level_counts,
                "max_level": max(valid_lvls) if valid_lvls else None,
                "max_nesterov_p": round(max(valid_ps), 1) if valid_ps else None,
            },
            "cells": cells,
            "wards": wards_agg,
            "viirs_hotspots": hotspots,
            "gee_tiles": _empty_gee_tiles(
                "Chưa kết nối Google Earth Engine (đang ở chế độ DEMO). Xác thực GEE để phủ lớp ảnh Sentinel-2 / NDMI / Nesterov thật."
            ),
            "freshness": freshness,
        }

    @staticmethod
    def _aggregate_by_ward(cells: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Gộp ô lưới 500 m theo từng Xã/Phường & Tiểu khu rừng."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for c in cells:
            grouped.setdefault(c["ward_id"], []).append(c)

        ward_lookup = {w.ward_id: w for w in DALAT_WARDS}
        result: List[Dict[str, Any]] = []
        for ward_id, w_cells in grouped.items():
            w = ward_lookup[ward_id]
            valid_lvls = [c["risk_level"] for c in w_cells if c["risk_level"] is not None]
            valid_ps = [c["nesterov_p"] for c in w_cells if c["nesterov_p"] is not None]
            valid_probs = [c["rf_probability"] for c in w_cells if c["rf_probability"] is not None]
            valid_temps = [c["metrics"]["temp_13h_c"] for c in w_cells if c["metrics"]["temp_13h_c"] is not None]
            valid_rhs = [c["metrics"]["rh_13h_pct"] for c in w_cells if c["metrics"]["rh_13h_pct"] is not None]
            valid_ndmis = [c["metrics"]["ndmi"] for c in w_cells if c["metrics"]["ndmi"] is not None]
            valid_dry = [c["metrics"]["dry_days"] for c in w_cells if c["metrics"]["dry_days"] is not None]

            max_lvl = max(valid_lvls) if valid_lvls else None
            if valid_lvls:
                sorted_lvls = sorted(valid_lvls)
                rep_lvl = sorted_lvls[int(0.85 * (len(sorted_lvls) - 1))]
            else:
                rep_lvl = None

            meta = RISK_LEVELS.get(rep_lvl) if rep_lvl else None
            alert_cells = sum(1 for v in valid_lvls if v >= 4)
            no_data_cells = sum(1 for c in w_cells if c["risk_level"] is None)

            result.append({
                "ward_id": w.ward_id,
                "ward_name": w.name,
                "sub_compartment": w.sub_compartment,
                "lat": w.lat,
                "lon": w.lon,
                "total_cells": len(w_cells),
                "alert_cells_iv_v": alert_cells,
                "no_data_cells": no_data_cells,
                "risk_level": rep_lvl,
                "max_risk_level": max_lvl,
                "risk_roman": meta["roman"] if meta else "?",
                "risk_label": meta["label"] if meta else "Thiếu dữ liệu",
                "risk_color": meta["color"] if meta else "#64748B",
                "advice": meta["advice"] if meta else "Thiếu dữ liệu đầu vào — cần kiểm tra nguồn khí tượng/vệ tinh.",
                "mean_nesterov_p": round(sum(valid_ps) / len(valid_ps), 1) if valid_ps else None,
                "max_nesterov_p": round(max(valid_ps), 1) if valid_ps else None,
                "mean_rf_probability": round(sum(valid_probs) / len(valid_probs), 3) if valid_probs else None,
                "mean_temp_13h_c": round(sum(valid_temps) / len(valid_temps), 1) if valid_temps else None,
                "mean_rh_13h_pct": round(sum(valid_rhs) / len(valid_rhs), 1) if valid_rhs else None,
                "mean_ndmi": round(sum(valid_ndmis) / len(valid_ndmis), 3) if valid_ndmis else None,
                "mean_dry_days": round(sum(valid_dry) / len(valid_dry), 1) if valid_dry else None,
            })

        result.sort(key=lambda x: (x["risk_level"] or -1, x["max_nesterov_p"] or -1), reverse=True)
        return result

    @staticmethod
    def _generate_recent_viirs_hotspots(base_dt: datetime, cells: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Tạo lớp điểm cháy vệ tinh VIIRS NOAA-20 gần thời gian thực (48h gần nhất) ở chế độ DEMO."""
        high_risk = [c for c in cells if (c["risk_level"] or 0) >= 4]
        candidates = high_risk if high_risk else cells
        if not candidates:
            return []

        picked = sorted(candidates, key=lambda c: c["nesterov_p"] or 0.0, reverse=True)[:4]
        hotspots: List[Dict[str, Any]] = []
        hours_ago_list = [4, 15, 27, 41]
        conf_list = ["high", "nominal", "nominal", "low"]
        frp_list = [14.8, 7.6, 5.2, 2.4]

        for idx, cell in enumerate(picked):
            obs_ict = base_dt - timedelta(hours=hours_ago_list[idx])
            obs_utc = obs_ict.astimezone(timezone.utc)
            hotspots.append({
                "hotspot_id": f"VIIRS-N20-{idx + 1:02d}",
                "satellite": "NOAA-20 VIIRS (375 m)",
                "lat": round(cell["lat"] + 0.0012 * (idx - 1), 5),
                "lon": round(cell["lon"] - 0.0011 * (idx - 1), 5),
                "ward_name": cell["ward_name"],
                "sub_compartment": cell["sub_compartment"],
                "observed_ict": obs_ict.strftime("%Y-%m-%d %H:%M ICT"),
                "observed_utc": obs_utc.strftime("%Y-%m-%d %H:%M UTC"),
                "confidence": conf_list[idx],
                "frp_mw": frp_list[idx],
                "in_forest": True,
                "note": "Điểm dị thường nhiệt vệ tinh; cần kiểm lâm xác minh thực địa (có thể là đốt thực bì có kiểm soát).",
            })
        return hotspots


pipeline = GEEWildfirePipeline()
