"""Cài đặt chỉ số nguy cơ cháy rừng Nesterov và quy tắc xử lý thiếu dữ liệu an toàn."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .config import RISK_LEVELS, get_active_nesterov_profiles


def dewpoint_from_t_rh(temp_c: float, rh_pct: float) -> float:
    """Tính điểm sương Td (°C) từ nhiệt độ không khí T (°C) và độ ẩm tương đối RH (%)."""
    rh_clamped = max(1.0, min(100.0, rh_pct))
    a, b = 17.625, 243.04
    gamma = math.log(rh_clamped / 100.0) + (a * temp_c) / (b + temp_c)
    td = (b * gamma) / (a - gamma)
    return min(td, temp_c)


def rh_from_t_td(temp_c: float, dewpoint_c: float) -> float:
    """Tính độ ẩm tương đối RH (%) từ nhiệt độ T (°C) và điểm sương Td (°C)."""
    a, b = 17.625, 243.04
    td = min(dewpoint_c, temp_c)
    es = math.exp((a * temp_c) / (b + temp_c))
    e = math.exp((a * td) / (b + td))
    return max(1.0, min(100.0, 100.0 * (e / es)))


def adjust_temp_by_elevation(
    temp_c: float,
    target_elev_m: float,
    reference_elev_m: float,
    lapse_rate_c_per_m: float = -0.0065,
) -> float:
    """Hiệu chỉnh nhiệt độ GFS/ERA5 (lưới thô) về ô lưới 500 m theo độ cao SRTM."""
    return temp_c + (target_elev_m - reference_elev_m) * lapse_rate_c_per_m


@dataclass
class DailyWeatherRecord:
    date: str
    temp_13h_c: Optional[float]
    dewpoint_13h_c: Optional[float]
    rain_mm: Optional[float]


@dataclass
class NesterovResult:
    p_value: Optional[float]
    level: Optional[int]
    roman: str
    label: str
    color: str
    dry_days: Optional[int]
    data_status: str  # OK | DEGRADED | NO_DATA
    status_reason: Optional[str] = None


def classify_nesterov(p_value: Optional[float], profile: str = "standard") -> Tuple[Optional[int], str, str, str]:
    """Phân chia chỉ số Nesterov P thành 5 cấp. Nếu P là None -> trả về NO_DATA (không báo an toàn giả)."""
    if p_value is None or math.isnan(p_value) or math.isinf(p_value):
        return None, "?", "Thiếu dữ liệu", "#64748B"

    profiles = get_active_nesterov_profiles()
    prof = profiles.get(profile, profiles["standard"])
    t1, t2, t3, t4 = prof["thresholds"]
    if p_value <= t1:
        lvl = 1
    elif p_value <= t2:
        lvl = 2
    elif p_value <= t3:
        lvl = 3
    elif p_value <= t4:
        lvl = 4
    else:
        lvl = 5

    meta = RISK_LEVELS[lvl]
    return lvl, meta["roman"], meta["label"], meta["color"]


def compute_nesterov_series(
    records: List[DailyWeatherRecord],
    rain_reset_mm: Optional[float] = None,
    profile: str = "standard",
    max_missing_days: int = 2,
) -> NesterovResult:
    """Tính chỉ số Nesterov cộng dồn P = Σ T × (T - Td) trên chuỗi ngày theo thứ tự thời gian.

    Quy tắc an toàn (Giai đoạn 6):
    - Nếu ngày cuối cùng (ngày cần dự báo) thiếu T hoặc Td -> trả về NO_DATA (level=None).
    - Nếu có quá `max_missing_days` ngày thiếu thời tiết trong cửa sổ cộng dồn -> trả về NO_DATA.
    - Nếu thiếu 1..max_missing_days ngày ở giữa -> giữ trạng thái DEGRADED và ghi rõ cảnh báo.
    - Không bao giờ mặc định trả về Cấp I ("Thấp / An toàn") khi dữ liệu đầu vào bị lỗi.
    """
    if not records:
        return NesterovResult(
            p_value=None,
            level=None,
            roman="?",
            label="Thiếu dữ liệu",
            color="#64748B",
            dry_days=None,
            data_status="NO_DATA",
            status_reason="Không có chuỗi dữ liệu thời tiết đầu vào.",
        )

    profiles = get_active_nesterov_profiles()
    prof = profiles.get(profile, profiles["standard"])
    reset_mm = prof["rain_reset_mm"] if rain_reset_mm is None else rain_reset_mm

    latest = records[-1]
    if latest.temp_13h_c is None or latest.dewpoint_13h_c is None:
        return NesterovResult(
            p_value=None,
            level=None,
            roman="?",
            label="Thiếu dữ liệu",
            color="#64748B",
            dry_days=None,
            data_status="NO_DATA",
            status_reason=f"Thiếu nhiệt độ hoặc điểm sương lúc 13h cho ngày {latest.date}.",
        )

    p_acc = 0.0
    dry_days = 0
    missing_weather_days = 0
    missing_rain_days = 0

    for rec in records:
        if rec.rain_mm is None:
            missing_rain_days += 1
        elif rec.rain_mm >= reset_mm:
            p_acc = 0.0
            dry_days = 0
            continue

        if rec.temp_13h_c is None or rec.dewpoint_13h_c is None:
            missing_weather_days += 1
            continue

        t = max(0.0, float(rec.temp_13h_c))
        td = min(float(rec.dewpoint_13h_c), t)
        daily_term = t * max(0.0, t - td)
        p_acc += daily_term
        dry_days += 1

    if missing_weather_days > max_missing_days or missing_rain_days > max_missing_days + 2:
        return NesterovResult(
            p_value=None,
            level=None,
            roman="?",
            label="Thiếu dữ liệu",
            color="#64748B",
            dry_days=None,
            data_status="NO_DATA",
            status_reason=(
                f"Chuỗi dữ liệu khuyết quá nhiều ({missing_weather_days} ngày thiếu T/Td, "
                f"{missing_rain_days} ngày thiếu mưa); hệ thống từ chối hiển thị mức an toàn giả."
            ),
        )

    lvl, roman, label, color = classify_nesterov(p_acc, profile=profile)
    status = "DEGRADED" if (missing_weather_days > 0 or missing_rain_days > 0) else "OK"
    reason = None
    if status == "DEGRADED":
        reason = (
            f"Thiếu {missing_weather_days} ngày T/Td và {missing_rain_days} ngày mưa trong chuỗi cộng dồn; "
            "cần đối chiếu trạm khí tượng địa phương."
        )

    return NesterovResult(
        p_value=round(p_acc, 1),
        level=lvl,
        roman=roman,
        label=label,
        color=color,
        dry_days=dry_days,
        data_status=status,
        status_reason=reason,
    )


def explain_cell_drivers(
    temp_c: Optional[float],
    rh_pct: Optional[float],
    dry_days: Optional[int],
    ndmi: Optional[float],
    slope_deg: Optional[float],
    wind_ms: Optional[float],
    dist_human_m: Optional[float],
) -> List[Dict[str, Any]]:
    """Tạo danh sách giải thích trực quan các yếu tố làm tăng nguy cơ cháy cho từng ô 500 m."""
    drivers: List[Dict[str, Any]] = []

    if dry_days is not None:
        severity = "high" if dry_days >= 14 else ("medium" if dry_days >= 7 else "low")
        drivers.append({
            "factor": "Chuỗi ngày không mưa",
            "value": f"{dry_days} ngày",
            "severity": severity,
            "note": "Vật liệu cháy (lá thông khô, thực bì) mất ẩm kéo dài." if severity != "low" else "Độ ẩm lớp thực bì còn duy trì.",
        })

    if temp_c is not None and rh_pct is not None:
        severity = "high" if (temp_c >= 27.5 and rh_pct <= 48) else ("medium" if (temp_c >= 25.0 or rh_pct <= 58) else "low")
        drivers.append({
            "factor": "Khí tượng 13h (T / RH)",
            "value": f"{temp_c:.1f} °C / {rh_pct:.0f}%",
            "severity": severity,
            "note": "Không khí trưa nóng khô, chênh lệch điểm sương lớn." if severity != "low" else "Điều kiện nhiệt ẩm buổi trưa dịu.",
        })

    if ndmi is None:
        drivers.append({
            "factor": "Độ ẩm tán lá (NDMI)",
            "value": "Mây che phủ",
            "severity": "unknown",
            "note": "Sentinel-2 bị mây che trong 15 ngày qua — dùng ảnh gần nhất nếu có hoặc đánh dấu thiếu dữ liệu.",
        })
    else:
        severity = "high" if ndmi < 0.08 else ("medium" if ndmi < 0.20 else "low")
        drivers.append({
            "factor": "Độ ẩm tán lá (NDMI)",
            "value": f"{ndmi:.2f}",
            "severity": severity,
            "note": "Tán rừng có dấu hiệu suy giảm độ ẩm mạnh." if severity == "high" else (
                "Độ ẩm tán lá ở mức trung bình thấp." if severity == "medium" else "Tán lá còn giữ ẩm tốt."
            ),
        })

    if slope_deg is not None:
        severity = "high" if slope_deg >= 20 else ("medium" if slope_deg >= 12 else "low")
        drivers.append({
            "factor": "Độ dốc địa hình (SRTM)",
            "value": f"{slope_deg:.1f}°",
            "severity": severity,
            "note": "Sườn dốc khiến lửa bắt nhanh và khó tiếp cận dập tắt." if severity != "low" else "Địa hình tương đối thoải.",
        })

    if wind_ms is not None:
        severity = "high" if wind_ms >= 5.5 else ("medium" if wind_ms >= 3.2 else "low")
        drivers.append({
            "factor": "Gió bề mặt 13h",
            "value": f"{wind_ms:.1f} m/s",
            "severity": severity,
            "note": "Gió mùa khô mạnh làm khô thực bì và tăng tốc độ cháy." if severity != "low" else "Gió nhẹ.",
        })

    if dist_human_m is not None:
        severity = "high" if dist_human_m <= 400 else ("medium" if dist_human_m <= 1000 else "low")
        drivers.append({
            "factor": "Khoảng cách tới nương rẫy/đường",
            "value": f"{int(dist_human_m)} m",
            "severity": severity,
            "note": "Giáp ranh khu canh tác/đường mòn — nguy cơ nguồn lửa nhân sinh cao." if severity != "low" else "Cách xa khu dân cư và nương rẫy.",
        })

    return drivers
