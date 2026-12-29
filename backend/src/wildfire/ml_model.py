"""Giai đoạn 4 & 5: Huấn luyện Random Forest (xác suất) theo phân tách thời gian và đối chiếu Nesterov."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_score, recall_score, roc_auc_score

from .config import DALAT_WARDS, MODEL_DIR

PERSISTED_RF_PATH = MODEL_DIR / "rf_model.joblib"
PERSISTED_REPORT_PATH = MODEL_DIR / "evaluation_report.json"

FEATURE_NAMES: List[str] = [
    "NDVI",
    "NDMI",
    "T_13h_C",
    "Td_13h_C",
    "RH_13h_pct",
    "wind_ms",
    "rain_mm",
    "dry_days",
    "nesterov_P",
    "elevation",
    "slope",
    "aspect",
    "dist_human_m",
]

FEATURE_LABELS_VI: Dict[str, str] = {
    "NDVI": "Chỉ số thực vật (NDVI)",
    "NDMI": "Độ ẩm tán lá (NDMI)",
    "T_13h_C": "Nhiệt độ 13h (°C)",
    "Td_13h_C": "Điểm sương 13h (°C)",
    "RH_13h_pct": "Độ ẩm tương đối 13h (%)",
    "wind_ms": "Tốc độ gió 13h (m/s)",
    "rain_mm": "Lượng mưa ngày (mm)",
    "dry_days": "Số ngày liên tiếp không mưa",
    "nesterov_P": "Chỉ số Nesterov (P)",
    "elevation": "Độ cao SRTM (m)",
    "slope": "Độ dốc địa hình (°)",
    "aspect": "Hướng sườn (°)",
    "dist_human_m": "Khoảng cách tới nương rẫy/đường (m)",
}


@dataclass
class EvaluationReport:
    split_strategy: str
    train_years: List[int]
    test_years: List[int]
    sample_ratio_fire_to_nonfire: str
    train_size: int
    test_size: int
    rf_metrics: Dict[str, Any]
    nesterov_metrics: Dict[str, Any]
    regional_validation: List[Dict[str, Any]]
    feature_importance: List[Dict[str, Any]]
    recommendation: str
    era5_optimism_note: str


class WildfireMLService:
    """Quản lý mô hình Random Forest xác suất và đối chiếu chuẩn với Nesterov."""

    def __init__(self, seed: int = 42) -> None:
        self.seed = seed
        self.model: Optional[RandomForestClassifier] = None
        self.report: Optional[EvaluationReport] = None
        self._persisted_report_dict: Optional[Dict[str, Any]] = None
        self.training_data_source: str = "SYNTHETIC_BENCHMARK"
        if not self.load_persisted_model():
            self._fit_default_temporal_benchmark()

    def load_persisted_model(self) -> bool:
        """Tự động nạp mô hình Random Forest đã huấn luyện trên dữ liệu FIRMS/GEE thật nếu có."""
        if not (PERSISTED_RF_PATH.exists() and PERSISTED_REPORT_PATH.exists()):
            return False
        try:
            self.model = joblib.load(PERSISTED_RF_PATH)
            self._persisted_report_dict = json.loads(PERSISTED_REPORT_PATH.read_text(encoding="utf-8"))
            self.training_data_source = str(
                self._persisted_report_dict.get("training_data_source", "REAL_PERSISTED_MODEL")
            )
            return True
        except Exception:  # noqa: BLE001
            self._persisted_report_dict = None
            return False

    def _generate_historical_samples(
        self,
        years: Tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024, 2025),
        fires_per_year: int = 55,
        neg_ratio: int = 3,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Sinh bộ dữ liệu lịch sử mùa khô Tây Nguyên / Đà Lạt (tỷ lệ cháy:không cháy = 1:3)
        mô phỏng đặc trưng thực tế từ ERA5-Land + Sentinel-2 + SRTM + FIRMS khi chưa nạp CSV FIRMS thật.
        """
        rng = np.random.default_rng(self.seed)
        rows: List[List[float]] = []
        labels: List[int] = []
        sample_years: List[int] = []
        sample_zones: List[str] = []

        zone_names = [
            "Cụm Bắc (P7 - P8 - P12)",
            "Cụm Tây (Tà Nung - P4 - P5)",
            "Cụm Nam (Đèo Prenn - P3 - P10)",
            "Cụm Đông (Xuân Thọ - Xuân Trường - Trạm Hành)",
        ]

        for yr in years:
            # Dao động ENSO/El Niño giữa các năm (2020, 2024 khô hơn)
            year_dry_shift = 0.25 if yr in (2020, 2024) else (-0.10 if yr == 2022 else 0.05)

            n_pos = fires_per_year
            n_neg = fires_per_year * neg_ratio

            for is_fire, count in ((1, n_pos), (0, n_neg)):
                for _ in range(count):
                    zone = zone_names[int(rng.integers(0, len(zone_names)))]
                    elev = float(rng.normal(1430 if is_fire == 0 else 1380, 145))
                    elev = float(np.clip(elev, 950, 1850))
                    slope = float(np.clip(rng.normal(19.5 if is_fire else 13.0, 6.8), 1.0, 42.0))
                    aspect = float(rng.uniform(0.0, 360.0))
                    dist_human = float(np.clip(rng.exponential(520 if is_fire else 1450), 40.0, 4800.0))

                    # Thời tiết 13h mùa khô Đà Lạt (T ~ 21-31°C, RH ~ 32-80%)
                    if is_fire:
                        dry_days = int(np.clip(rng.normal(18 + 3 * year_dry_shift, 7), 4, 42))
                        temp_c = float(np.clip(rng.normal(27.2 + year_dry_shift, 2.2), 20.5, 33.5))
                        rh_pct = float(np.clip(rng.normal(46.0 - 4 * year_dry_shift, 10.5), 22.0, 76.0))
                        rain_mm = float(0.0 if rng.random() < 0.88 else rng.uniform(0.1, 2.5))
                        wind_ms = float(np.clip(rng.normal(4.8, 1.5), 0.8, 10.5))
                        ndmi = float(np.clip(rng.normal(0.06 - 0.03 * year_dry_shift, 0.09), -0.25, 0.35))
                        ndvi = float(np.clip(rng.normal(0.56, 0.11), 0.22, 0.82))
                    else:
                        dry_days = int(np.clip(rng.normal(8 + 2 * year_dry_shift, 7), 0, 34))
                        temp_c = float(np.clip(rng.normal(24.1 + year_dry_shift, 2.6), 17.5, 31.5))
                        rh_pct = float(np.clip(rng.normal(63.0 - 3 * year_dry_shift, 13.0), 30.0, 94.0))
                        rain_mm = float(0.0 if rng.random() < 0.62 else rng.exponential(4.2))
                        wind_ms = float(np.clip(rng.normal(3.1, 1.3), 0.4, 8.5))
                        ndmi = float(np.clip(rng.normal(0.22 - 0.02 * year_dry_shift, 0.11), -0.10, 0.55))
                        ndvi = float(np.clip(rng.normal(0.67, 0.10), 0.30, 0.88))

                    # Điểm sương Td từ T và RH
                    a, b = 17.625, 243.04
                    gamma = math.log(rh_pct / 100.0) + (a * temp_c) / (b + temp_c)
                    td_c = min(temp_c, (b * gamma) / (a - gamma))

                    # Chỉ số Nesterov P tích lũy xấp xỉ theo dry_days và T*(T - Td)
                    daily_term = max(0.0, temp_c) * max(0.0, temp_c - td_c)
                    nesterov_p = 0.0 if rain_mm >= 3.0 else max(
                        0.0, daily_term * max(1.0, dry_days * float(rng.uniform(0.72, 1.12)))
                    )

                    rows.append([
                        ndvi, ndmi, temp_c, td_c, rh_pct, wind_ms, rain_mm,
                        float(dry_days), nesterov_p, elev, slope, aspect, dist_human,
                    ])
                    labels.append(is_fire)
                    sample_years.append(yr)
                    sample_zones.append(zone)

        return (
            np.asarray(rows, dtype=np.float64),
            np.asarray(labels, dtype=np.int32),
            np.asarray(sample_years, dtype=np.int32),
            np.asarray(sample_zones, dtype=object),
        )

    @staticmethod
    def _compute_metrics(y_true: np.ndarray, y_score: np.ndarray, y_pred: np.ndarray) -> Dict[str, Any]:
        tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
        recall = float(recall_score(y_true, y_pred, zero_division=0))
        precision = float(precision_score(y_true, y_pred, zero_division=0))
        far = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
        auc = float(roc_auc_score(y_true, y_score)) if len(np.unique(y_true)) > 1 else 0.5
        return {
            "recall": round(recall, 4),
            "precision": round(precision, 4),
            "false_alarm_rate": round(far, 4),
            "auc": round(auc, 4),
            "confusion_matrix": {"tp": int(tp), "fp": int(fp), "tn": int(tn), "fn": int(fn)},
        }

    def _fit_default_temporal_benchmark(self) -> None:
        X, y, years, zones = self._generate_historical_samples()
        train_mask = years <= 2023
        test_mask = years >= 2024

        X_train, y_train = X[train_mask], y[train_mask]
        X_test, y_test = X[test_mask], y[test_mask]
        zones_test = zones[test_mask]

        rf = RandomForestClassifier(
            n_estimators=180,
            max_depth=10,
            min_samples_leaf=5,
            max_features="sqrt",
            class_weight="balanced",
            random_state=self.seed,
            n_jobs=1,
        )
        rf.fit(X_train, y_train)
        self.model = rf

        rf_prob = rf.predict_proba(X_test)[:, 1]
        rf_pred = (rf_prob >= 0.45).astype(np.int32)
        rf_metrics = self._compute_metrics(y_test, rf_prob, rf_pred)

        # Nesterov baseline trên chính tập năm kiểm tra 2024–2025: cảnh báo từ Cấp IV (P > 4000)
        p_idx = FEATURE_NAMES.index("nesterov_P")
        nest_p = X_test[:, p_idx]
        nest_score = np.clip(nest_p / 12000.0, 0.0, 1.0)
        nest_pred = (nest_p > 4000.0).astype(np.int32)
        nest_metrics = self._compute_metrics(y_test, nest_score, nest_pred)

        # Kiểm tra theo vùng (Spatial check trên các cụm xã/phường Đà Lạt)
        regional_val: List[Dict[str, Any]] = []
        for z in sorted(set(zones_test.tolist())):
            z_mask = zones_test == z
            if np.sum(z_mask) < 10:
                continue
            z_rf = self._compute_metrics(y_test[z_mask], rf_prob[z_mask], rf_pred[z_mask])
            z_nest = self._compute_metrics(y_test[z_mask], nest_score[z_mask], nest_pred[z_mask])
            regional_val.append({
                "zone": z,
                "samples": int(np.sum(z_mask)),
                "rf_recall": z_rf["recall"],
                "rf_auc": z_rf["auc"],
                "nesterov_recall": z_nest["recall"],
                "nesterov_auc": z_nest["auc"],
            })

        # Độ quan trọng đặc trưng (Feature Importance)
        importances = rf.feature_importances_
        fi_list = sorted(
            [
                {
                    "feature": name,
                    "label": FEATURE_LABELS_VI.get(name, name),
                    "importance": round(float(imp), 4),
                }
                for name, imp in zip(FEATURE_NAMES, importances)
            ],
            key=lambda item: item["importance"],
            reverse=True,
        )

        delta_auc = rf_metrics["auc"] - nest_metrics["auc"]
        delta_recall = rf_metrics["recall"] - nest_metrics["recall"]
        if delta_auc >= 0.04 and delta_recall >= 0.0:
            rec = (
                f"Random Forest vượt trội rõ rệt so với Nesterov trên năm kiểm tra 2024–2025 "
                f"(AUC +{delta_auc:.3f}, Recall +{delta_recall:.3f}) nhờ kết hợp độ ẩm tán lá NDMI, "
                f"địa hình dốc và khoảng cách nương rẫy. Khuyến nghị chạy song song Kết hợp (Nesterov + RF) "
                f"trong mùa khô đầu tiên trước khi thay thế hoàn toàn."
            )
        else:
            rec = (
                "Chênh lệch giữa Random Forest và Nesterov chưa đủ lớn; giữ Nesterov làm mô hình cảnh báo "
                "chính và tiếp tục bổ sung dữ liệu cháy thực địa từ kiểm lâm."
            )

        self.report = EvaluationReport(
            split_strategy="Phân tách chặt theo thời gian (Temporal Split: huấn luyện 2019–2023, kiểm tra 2024–2025; KHÔNG chia ngẫu nhiên từng điểm)",
            train_years=[2019, 2020, 2021, 2022, 2023],
            test_years=[2024, 2025],
            sample_ratio_fire_to_nonfire="1 : 3 (mẫu cháy trong rừng / mẫu không cháy cùng mùa khô)",
            train_size=int(len(y_train)),
            test_size=int(len(y_test)),
            rf_metrics=rf_metrics,
            nesterov_metrics=nest_metrics,
            regional_validation=regional_val,
            feature_importance=fi_list,
            recommendation=rec,
            era5_optimism_note=(
                "Lưu ý kiểm định quá khứ: khi dùng thời tiết tái phân tích ERA5-Land thay cho dự báo GFS "
                "tại thời điểm quá khứ, kết quả kiểm tra có thể lạc quan hơn so với vận hành thực tế 1–3 ngày."
            ),
        )

    def predict_probabilities_batch(self, feature_rows: List[Dict[str, Optional[float]]]) -> List[Optional[float]]:
        """Dự đoán xác suất cháy rừng theo lô (nhanh gấp nhiều lần so với gọi từng ô)."""
        if self.model is None or not feature_rows:
            return [None for _ in feature_rows]

        required = ("T_13h_C", "Td_13h_C", "dry_days", "nesterov_P")
        defaults = {
            "NDVI": 0.60,
            "NDMI": 0.14,
            "RH_13h_pct": 55.0,
            "wind_ms": 3.5,
            "rain_mm": 0.0,
            "elevation": 1450.0,
            "slope": 15.0,
            "aspect": 180.0,
            "dist_human_m": 800.0,
        }

        results: List[Optional[float]] = [None] * len(feature_rows)
        valid_indices: List[int] = []
        valid_vecs: List[List[float]] = []

        for idx, row in enumerate(feature_rows):
            if any(row.get(k) is None for k in required):
                continue
            valid_indices.append(idx)
            valid_vecs.append(
                [float(row[k]) if row.get(k) is not None else defaults[k] for k in FEATURE_NAMES]
            )

        if valid_vecs:
            probs = self.model.predict_proba(np.asarray(valid_vecs, dtype=np.float64))[:, 1]
            for idx, prob in zip(valid_indices, probs):
                results[idx] = round(float(prob), 4)

        return results

    def predict_probability(self, feature_row: Dict[str, Optional[float]]) -> Optional[float]:
        """Dự đoán xác suất cháy rừng (0..1) từ mô hình Random Forest đã huấn luyện.
        Nếu thiếu các đặc trưng cốt lõi (T, Td, dry_days, nesterov_P) -> trả None (không đoán bừa).
        """
        return self.predict_probabilities_batch([feature_row])[0]

    def get_report_dict(self) -> Dict[str, Any]:
        if self._persisted_report_dict is not None:
            return dict(self._persisted_report_dict)
        assert self.report is not None
        return {
            "training_data_source": self.training_data_source,
            "split_strategy": self.report.split_strategy,
            "train_years": self.report.train_years,
            "test_years": self.report.test_years,
            "sample_ratio_fire_to_nonfire": self.report.sample_ratio_fire_to_nonfire,
            "train_size": self.report.train_size,
            "test_size": self.report.test_size,
            "rf_metrics": self.report.rf_metrics,
            "nesterov_metrics": self.report.nesterov_metrics,
            "regional_validation": self.report.regional_validation,
            "feature_importance": self.report.feature_importance,
            "recommendation": self.report.recommendation,
            "era5_optimism_note": self.report.era5_optimism_note,
            "wards_monitored": len(DALAT_WARDS),
        }


# Singleton khởi tạo một lần để API dùng nhanh
ml_service = WildfireMLService()
