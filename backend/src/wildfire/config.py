"""Cấu hình trung tâm cho hệ thống cảnh báo cháy rừng Đà Lạt, Lâm Đồng."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT_DIR / "data"
OUTPUT_DIR = DATA_DIR / "outputs"
CONFIG_DIR = DATA_DIR / "config"
MODEL_DIR = DATA_DIR / "models"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
MODEL_DIR.mkdir(parents=True, exist_ok=True)

CUSTOM_BOUNDARY_PATH = CONFIG_DIR / "custom_boundary.geojson"
CUSTOM_THRESHOLDS_PATH = CONFIG_DIR / "custom_thresholds.json"

# Ranh giới TP. Đà Lạt [min_lon, min_lat, max_lon, max_lat]
DALAT_BBOX: Tuple[float, float, float, float] = (108.32, 11.80, 108.61, 12.03)
DALAT_CENTER: Tuple[float, float] = (11.9404, 108.4583)  # (lat, lon)
GRID_SIZE_METERS: int = 500
# ~500m tính theo độ tại vĩ độ 11.94°N
GRID_STEP_LAT: float = 0.0045
GRID_STEP_LON: float = 0.0046

# Các bộ dữ liệu Earth Engine chính thức (KHÔNG dùng MODIS Terra do đã ngừng từ 01/12/2026)
GEE_DATASETS: Dict[str, Dict[str, str]] = {
    "sentinel2": {
        "name": "Sentinel-2 SR Harmonized",
        "ee_id": "COPERNICUS/S2_SR_HARMONIZED",
        "purpose": "Tính chỉ số thực vật NDVI và độ ẩm tán lá NDMI = (B8 - B11)/(B8 + B11)",
        "cadence": "5 ngày (tổng hợp 10–15 ngày trước ngày dự báo)",
    },
    "cloud_score_plus": {
        "name": "Cloud Score+ S2",
        "ee_id": "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED",
        "purpose": "Lọc mây và bóng mây cho ảnh Sentinel-2 (cs_cdf ≥ 0,60)",
        "cadence": "Đồng bộ theo ảnh Sentinel-2",
    },
    "era5_land": {
        "name": "ERA5-Land Hourly",
        "ee_id": "ECMWF/ERA5_LAND/HOURLY",
        "purpose": "Nhiệt độ, điểm sương, gió quá khứ lúc 13h ICT (06 UTC)",
        "cadence": "Độ trễ ~5–7 ngày (dùng cho huấn luyện & cộng dồn lịch sử)",
    },
    "gfs": {
        "name": "NOAA GFS 0.25°",
        "ee_id": "NOAA/GFS0P25",
        "purpose": "Dự báo thời tiết 1–3 ngày gần thời gian thực lúc 13h ICT (06 UTC)",
        "cadence": "Cập nhật 6 giờ/lần (vận hành hằng ngày)",
    },
    "chirps": {
        "name": "CHIRPS Daily",
        "ee_id": "UCSB-CHG/CHIRPS/DAILY",
        "purpose": "Lượng mưa lịch sử tính số ngày không mưa và reset chỉ số Nesterov",
        "cadence": "Độ trễ ~2–5 ngày (bổ sung GFS cho các ngày mới nhất)",
    },
    "srtm": {
        "name": "SRTM GL1 30 m",
        "ee_id": "USGS/SRTMGL1_003",
        "purpose": "Độ cao, độ dốc, hướng sườn & hiệu chỉnh nhiệt độ theo độ cao",
        "cadence": "Lớp địa hình tĩnh",
    },
    "worldcover": {
        "name": "ESA WorldCover v200",
        "ee_id": "ESA/WorldCover/v200",
        "purpose": "Xác định mặt nạ rừng & khoảng cách tới nương rẫy/khu dân cư",
        "cadence": "Lớp che phủ tĩnh (2021 — khuyến nghị thay bằng bản đồ kiểm lâm khi có)",
    },
    "viirs_noaa20": {
        "name": "VIIRS NOAA-20 Active Fire",
        "ee_id": "NASA/LANCE/NOAA20_VIIRS/C2",
        "purpose": "Điểm cháy vệ tinh gần thời gian thực (không phụ thuộc MODIS Terra)",
        "cadence": "Gần thời gian thực (~3–6 giờ)",
    },
}

# Bảng cấp nguy cơ cháy rừng (5 cấp màu)
RISK_LEVELS: Dict[int, Dict[str, str]] = {
    1: {
        "roman": "I",
        "label": "Thấp",
        "color": "#2E7D32",
        "bg": "#E8F5E9",
        "advice": "Theo dõi định kỳ theo kế hoạch phòng cháy chữa cháy rừng.",
    },
    2: {
        "roman": "II",
        "label": "Trung bình",
        "color": "#8BC34A",
        "bg": "#F1F8E9",
        "advice": "Tăng cường tuần tra các khu vực giáp ranh nương rẫy, kiểm soát nguồn lửa.",
    },
    3: {
        "roman": "III",
        "label": "Cao",
        "color": "#FBC02D",
        "bg": "#FFFDE7",
        "advice": "Hạn chế đốt dọn thực bì; bố trí trực gác tại chòi canh lửa vào buổi trưa chiều.",
    },
    4: {
        "roman": "IV",
        "label": "Nguy hiểm",
        "color": "#F57C00",
        "bg": "#FFF3E0",
        "advice": "CẤM đốt nương làm rẫy; kích hoạt cảnh báo kiểm lâm & trực chiến 24/24.",
    },
    5: {
        "roman": "V",
        "label": "Cực kỳ nguy hiểm",
        "color": "#C62828",
        "bg": "#FFEBEE",
        "advice": "BÁO ĐỘNG ĐỎ: Sẵn sàng lực lượng, phương tiện chữa cháy tại chỗ; kiểm soát chặt người ra vào rừng.",
    },
}

# Cấu hình ngưỡng chỉ số Nesterov (gốc & biến thể tham khảo cho Việt Nam)
NESTEROV_PROFILES: Dict[str, Dict] = {
    "standard": {
        "name": "Ngưỡng Nesterov gốc (Tham khảo chuẩn)",
        "rain_reset_mm": 3.0,
        "thresholds": [300.0, 1000.0, 4000.0, 10000.0],
        "note": "Công thức gốc P = Σ T × (T - Td), đặt lại P = 0 khi mưa ngày ≥ 3 mm.",
    },
    "vietnam": {
        "name": "Biến thể hiệu chỉnh địa phương (Rừng thông Đà Lạt)",
        "rain_reset_mm": 5.0,
        "thresholds": [400.0, 1200.0, 3500.0, 8500.0],
        "note": "Ngưỡng đề xuất cho rừng thông lá kim nhiều thực bì khô, reset mưa ≥ 5 mm (cần Chi cục Kiểm lâm Lâm Đồng xác nhận trước khi áp dụng chính thức).",
    },
}


@dataclass(frozen=True)
class WardInfo:
    """Thông tin hành chính & đặc trưng địa hình đại diện của các xã/phường TP. Đà Lạt."""

    ward_id: str
    name: str
    sub_compartment: str  # Tiểu khu rừng đại diện
    lat: float
    lon: float
    radius_km: float
    mean_elev_m: float
    forest_ratio: float  # Tỷ lệ che phủ rừng (0..1)
    dryness_bias: float  # Mức độ khô gió cục bộ (-0.25..+0.35)


# 16 đơn vị hành chính TP. Đà Lạt (12 phường & 4 xã ngoại thành nhiều rừng thông)
DALAT_WARDS: List[WardInfo] = [
    WardInfo("DL-P01", "Phường 1", "Khu vực nội ô", 11.9416, 108.4383, 1.3, 1485, 0.12, -0.15),
    WardInfo("DL-P02", "Phường 2", "TK 156", 11.9502, 108.4415, 1.5, 1505, 0.22, -0.10),
    WardInfo("DL-P03", "Phường 3 (Đèo Prenn)", "TK 158A - 266", 11.9035, 108.4420, 4.2, 1420, 0.72, 0.22),
    WardInfo("DL-P04", "Phường 4 (Hồ Tuyền Lâm)", "TK 157B - 266", 11.9120, 108.4140, 4.4, 1445, 0.78, 0.18),
    WardInfo("DL-P05", "Phường 5 (Cam Ly - Vạn Thành)", "TK 157A", 11.9465, 108.4045, 3.8, 1460, 0.62, 0.08),
    WardInfo("DL-P06", "Phường 6", "TK 156B", 11.9460, 108.4275, 1.8, 1490, 0.25, -0.05),
    WardInfo("DL-P07", "Phường 7 (Măng Lin - Ankroet)", "TK 144A - 145", 11.9850, 108.4090, 4.6, 1540, 0.76, 0.15),
    WardInfo("DL-P08", "Phường 8 (Thung Lũng Tình Yêu)", "TK 144B - 145B", 11.9720, 108.4520, 3.5, 1525, 0.58, 0.06),
    WardInfo("DL-P09", "Phường 9 (Thái Phiên)", "TK 155A", 11.9535, 108.4720, 3.0, 1510, 0.42, 0.02),
    WardInfo("DL-P10", "Phường 10 (Mimosa)", "TK 158B", 11.9235, 108.4630, 3.2, 1475, 0.64, 0.16),
    WardInfo("DL-P11", "Phường 11 (Trại Mát)", "TK 155B - 160", 11.9330, 108.4960, 3.8, 1515, 0.55, 0.12),
    WardInfo("DL-P12", "Phường 12 (Thái Phiên Đông)", "TK 146 - 154", 11.9760, 108.4980, 4.0, 1555, 0.68, 0.14),
    WardInfo("DL-XT", "Xã Xuân Thọ", "TK 154 - 161", 11.9400, 108.5340, 4.8, 1490, 0.74, 0.24),
    WardInfo("DL-XTR", "Xã Xuân Trường (Cầu Đất)", "TK 162 - 163", 11.8820, 108.5450, 5.2, 1460, 0.76, 0.28),
    WardInfo("DL-TH", "Xã Trạm Hành", "TK 164 - 166", 11.8380, 108.5560, 5.0, 1385, 0.80, 0.30),
    WardInfo("DL-TN", "Xã Tà Nung", "TK 159 - 157C", 11.9150, 108.3520, 5.2, 1180, 0.82, 0.32),
]

DISCLAIMER_TEXT = (
    "Ứng dụng dự báo điều kiện dễ cháy trên ô lưới 500 m dựa trên dữ liệu vệ tinh và khí tượng; "
    "không khẳng định nơi nào chắc chắn xảy ra cháy và không thay thế thông báo cảnh báo chính thức "
    "của Cục Kiểm lâm / Chi cục Kiểm lâm tỉnh Lâm Đồng."
)


def get_env_str(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def get_active_nesterov_profiles() -> Dict[str, Dict[str, Any]]:
    """Trả về bảng ngưỡng Nesterov kèm cấu hình hiệu chỉnh lưu bền vững trong DB (hoặc file cục bộ)."""
    profiles = {k: dict(v) for k, v in NESTEROV_PROFILES.items()}
    custom: Optional[Dict[str, Any]] = None
    try:
        from .database import get_db

        custom = get_db().get_setting("nesterov_thresholds")
    except Exception:  # noqa: BLE001
        custom = None

    if custom is None and CUSTOM_THRESHOLDS_PATH.exists():
        try:
            custom = json.loads(CUSTOM_THRESHOLDS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            custom = None

    if isinstance(custom, dict):
        if "vietnam" in custom and isinstance(custom["vietnam"], dict):
            profiles["vietnam"].update(custom["vietnam"])
        if "standard" in custom and isinstance(custom["standard"], dict):
            profiles["standard"].update(custom["standard"])
    return profiles


def save_custom_nesterov_profile(
    profile_key: str,
    rain_reset_mm: float,
    thresholds: List[float],
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """Lưu bảng ngưỡng Nesterov đã xác nhận với Chi cục Kiểm lâm vào DB + file."""
    if len(thresholds) != 4 or sorted(thresholds) != list(thresholds):
        raise ValueError("Cần đúng 4 mốc ngưỡng tăng dần cho 5 cấp (VD: [400, 1200, 3500, 8500]).")
    existing: Dict[str, Any] = {}
    try:
        from .database import get_db

        existing = get_db().get_setting("nesterov_thresholds") or {}
    except Exception:  # noqa: BLE001
        existing = {}
    if not existing and CUSTOM_THRESHOLDS_PATH.exists():
        try:
            existing = json.loads(CUSTOM_THRESHOLDS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    existing[profile_key] = {
        "rain_reset_mm": float(rain_reset_mm),
        "thresholds": [float(x) for x in thresholds],
        "note": note or "Ngưỡng hiệu chỉnh bởi quản trị viên / Chi cục Kiểm lâm Lâm Đồng.",
    }
    try:
        from .database import get_db

        get_db().set_setting("nesterov_thresholds", existing)
    except Exception:  # noqa: BLE001
        pass
    CUSTOM_THRESHOLDS_PATH.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_active_nesterov_profiles()


def get_custom_boundary_geojson() -> Optional[Dict[str, Any]]:
    """Đọc ranh giới GeoJSON tùy chỉnh ưu tiên từ Database (bền vững trên Cloud)."""
    try:
        from .database import get_db

        geo = get_db().get_setting("custom_boundary")
        if isinstance(geo, dict) and geo.get("type"):
            return geo
    except Exception:  # noqa: BLE001
        pass
    if CUSTOM_BOUNDARY_PATH.exists():
        try:
            return json.loads(CUSTOM_BOUNDARY_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    return None


def get_custom_boundary_info() -> Dict[str, Any]:
    """Kiểm tra trạng thái ranh giới tiểu khu/hành chính tùy chỉnh (GeoJSON)."""
    geo = get_custom_boundary_geojson()
    if not geo:
        return {"loaded": False, "path": None, "feature_count": 0}
    feats = geo.get("features", []) if geo.get("type") == "FeatureCollection" else [geo]
    return {
        "loaded": True,
        "path": "database:app_settings/custom_boundary",
        "feature_count": len(feats),
    }
