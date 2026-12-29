"""Đọc, lọc và khử trùng lặp lịch sử điểm cháy vệ tinh từ NASA FIRMS (VIIRS NOAA-20)."""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

from .config import DALAT_BBOX, get_env_str


@dataclass
class FirePoint:
    latitude: float
    longitude: float
    acq_date: str  # YYYY-MM-DD
    acq_time_utc: str  # HHMM
    confidence: str  # low | nominal | high
    frp: float
    satellite: str
    fire_type: int  # 0 = presumed vegetation fire in NASA FIRMS
    in_forest: bool = True

    @property
    def timestamp_utc(self) -> datetime:
        hhmm = self.acq_time_utc.zfill(4)
        return datetime.strptime(f"{self.acq_date} {hhmm}", "%Y-%m-%d %H%M")


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Tính khoảng cách địa lý (mét) giữa hai tọa độ."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def parse_firms_csv(
    csv_path: Path,
    bbox: Tuple[float, float, float, float] = DALAT_BBOX,
) -> List[FirePoint]:
    """Đọc tệp CSV tải từ NASA FIRMS archive và lọc theo khung ranh giới Đà Lạt."""
    min_lon, min_lat, max_lon, max_lat = bbox
    points: List[FirePoint] = []
    with csv_path.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                lat = float(row["latitude"])
                lon = float(row["longitude"])
                if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                    continue
                conf_raw = str(row.get("confidence", "nominal")).strip().lower()
                conf_map = {"l": "low", "n": "nominal", "h": "high"}
                conf = conf_map.get(conf_raw, conf_raw)
                ftype = int(row.get("type", 0) or 0)
                frp = float(row.get("frp", 0.0) or 0.0)
                sat = str(row.get("satellite", "N20") or "N20")
                # Bỏ qua MODIS Terra cho dữ liệu sau 01/12/2026
                acq_date = str(row["acq_date"]).strip()
                if sat.upper() in {"T", "TERRA"} and acq_date >= "2026-12-01":
                    continue
                points.append(
                    FirePoint(
                        latitude=lat,
                        longitude=lon,
                        acq_date=acq_date,
                        acq_time_utc=str(row.get("acq_time", "0600")).strip().zfill(4),
                        confidence=conf,
                        frp=frp,
                        satellite=sat,
                        fire_type=ftype,
                    )
                )
            except (KeyError, ValueError):
                continue
    return points


def filter_and_deduplicate_fires(
    points: Iterable[FirePoint],
    min_frp: float = 1.5,
    dedup_radius_m: float = 500.0,
    dedup_hours: float = 24.0,
    exclude_low_confidence: bool = True,
    persistent_industrial_spots: Optional[List[Tuple[float, float]]] = None,
) -> Tuple[List[FirePoint], Dict[str, int]]:
    """Gom điểm cháy trong rừng; loại nguồn nhiệt không phải cháy rừng và điểm trùng lặp."""
    stats = {
        "input_total": 0,
        "dropped_non_vegetation": 0,
        "dropped_non_forest": 0,
        "dropped_low_confidence_or_frp": 0,
        "dropped_industrial_hotspot": 0,
        "dropped_duplicates": 0,
        "kept": 0,
    }
    industrial = persistent_industrial_spots or []
    candidates: List[FirePoint] = []

    for pt in points:
        stats["input_total"] += 1
        if pt.fire_type != 0:
            stats["dropped_non_vegetation"] += 1
            continue
        if not pt.in_forest:
            stats["dropped_non_forest"] += 1
            continue
        if (exclude_low_confidence and pt.confidence == "low") or pt.frp < min_frp:
            stats["dropped_low_confidence_or_frp"] += 1
            continue
        if any(haversine_m(pt.latitude, pt.longitude, ilat, ilon) <= 600.0 for ilat, ilon in industrial):
            stats["dropped_industrial_hotspot"] += 1
            continue
        candidates.append(pt)

    # Sắp xếp ưu tiên FRP lớn hơn và sớm hơn để giữ điểm đại diện chính xác nhất
    candidates.sort(key=lambda p: (p.timestamp_utc, -p.frp))
    kept: List[FirePoint] = []

    for pt in candidates:
        is_dup = False
        for existing in kept:
            dt_hours = abs((pt.timestamp_utc - existing.timestamp_utc).total_seconds()) / 3600.0
            if dt_hours <= dedup_hours and haversine_m(pt.latitude, pt.longitude, existing.latitude, existing.longitude) <= dedup_radius_m:
                is_dup = True
                break
        if is_dup:
            stats["dropped_duplicates"] += 1
        else:
            kept.append(pt)

    stats["kept"] = len(kept)
    return kept, stats


def fetch_firms_nrt_viirs_noaa20(
    days: int = 2,
    bbox: Tuple[float, float, float, float] = DALAT_BBOX,
    map_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Lấy trực tiếp điểm cháy gần thời gian thực VIIRS NOAA-20 từ NASA FIRMS API (nếu có NASA_FIRMS_MAP_KEY).

    Không dùng MODIS Terra do vệ tinh Terra đã ngừng quan sát từ 01/12/2026.
    """
    key = (map_key or get_env_str("NASA_FIRMS_MAP_KEY")).strip()
    if not key:
        return []

    min_lon, min_lat, max_lon, max_lat = bbox
    area = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    day_range = max(1, min(10, int(days)))
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/VIIRS_NOAA20_NRT/{area}/{day_range}"

    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    ict_tz = timezone(timedelta(hours=7))
    hotspots: List[Dict[str, Any]] = []
    reader = csv.DictReader(io.StringIO(resp.text))
    for idx, row in enumerate(reader):
        try:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
            acq_date = str(row["acq_date"]).strip()
            acq_time = str(row.get("acq_time", "0000")).strip().zfill(4)
            dt_utc = datetime.strptime(f"{acq_date} {acq_time}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
            dt_ict = dt_utc.astimezone(ict_tz)
            conf_raw = str(row.get("confidence", "nominal")).strip().lower()
            conf = {"l": "low", "n": "nominal", "h": "high"}.get(conf_raw, conf_raw)
            frp = float(row.get("frp", 0.0) or 0.0)
            hotspots.append({
                "hotspot_id": f"FIRMS-N20-{idx + 1:03d}",
                "satellite": "NOAA-20 VIIRS NRT (375 m)",
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "ward_name": "TP. Đà Lạt (NASA FIRMS)",
                "sub_compartment": "Cần đối chiếu tiểu khu",
                "observed_ict": dt_ict.strftime("%Y-%m-%d %H:%M ICT"),
                "observed_utc": dt_utc.strftime("%Y-%m-%d %H:%M UTC"),
                "confidence": conf,
                "frp_mw": round(frp, 1),
                "in_forest": True,
                "note": "Điểm nhiệt thực tế từ NASA FIRMS VIIRS NOAA-20 NRT; cần kiểm lâm xác minh thực địa.",
            })
        except (KeyError, ValueError):
            continue
    return hotspots

