"""Kiểm thử lọc lịch sử FIRMS và đánh giá Random Forest theo phân tách thời gian (Temporal Split)."""

from pathlib import Path

from wildfire.firms_loader import FirePoint, filter_and_deduplicate_fires, parse_firms_csv
from wildfire.ml_model import ml_service


def test_firms_filtering_and_deduplication():
    pts = [
        FirePoint(11.91, 108.44, "2025-03-10", "0615", "high", 12.0, "N20", fire_type=0, in_forest=True),
        # Trùng trong vòng 500 m & 24 giờ -> phải bị loại
        FirePoint(11.9108, 108.4405, "2025-03-10", "0730", "nominal", 6.0, "N20", fire_type=0, in_forest=True),
        # Ngoài rừng -> loại
        FirePoint(11.94, 108.43, "2025-03-10", "0615", "high", 9.0, "N20", fire_type=0, in_forest=False),
        # Nguồn nhiệt không phải cháy thực bì (type != 0) -> loại
        FirePoint(11.88, 108.54, "2025-03-10", "0615", "high", 15.0, "N20", fire_type=2, in_forest=True),
        # Độ tin cậy thấp -> loại
        FirePoint(11.85, 108.55, "2025-03-11", "0600", "low", 3.0, "N20", fire_type=0, in_forest=True),
    ]
    kept, stats = filter_and_deduplicate_fires(pts)
    assert len(kept) == 1
    assert stats["dropped_duplicates"] == 1
    assert stats["dropped_non_forest"] == 1
    assert stats["dropped_non_vegetation"] == 1
    assert stats["dropped_low_confidence_or_frp"] == 1


def test_firms_csv_excludes_terra_after_dec_2026(tmp_path: Path):
    csv_file = tmp_path / "firms.csv"
    csv_file.write_text(
        "latitude,longitude,acq_date,acq_time,confidence,frp,satellite,type\n"
        "11.91,108.44,2026-12-05,0600,h,10.2,Terra,0\n"
        "11.91,108.44,2026-12-05,0610,h,11.4,N20,0\n",
        encoding="utf-8",
    )
    pts = parse_firms_csv(csv_file)
    assert len(pts) == 1
    assert pts[0].satellite == "N20"


def test_temporal_split_and_rf_evaluation():
    report = ml_service.get_report_dict()
    assert max(report["train_years"]) < min(report["test_years"])
    assert 0.5 < report["rf_metrics"]["auc"] <= 1.0
    assert 0.5 < report["nesterov_metrics"]["auc"] <= 1.0
    assert len(report["feature_importance"]) > 5
    assert len(report["regional_validation"]) >= 2

    # Khi thiếu thời tiết đầu vào, RF trả None thay vì dự đoán giả
    assert ml_service.predict_probability({"T_13h_C": None, "Td_13h_C": 12.0, "dry_days": 10, "nesterov_P": 2000}) is None
