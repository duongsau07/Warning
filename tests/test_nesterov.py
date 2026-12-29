"""Kiểm thử công thức Nesterov, quy tắc reset mưa và xử lý an toàn khi thiếu dữ liệu."""

from wildfire.nesterov import (
    DailyWeatherRecord,
    adjust_temp_by_elevation,
    classify_nesterov,
    compute_nesterov_series,
    dewpoint_from_t_rh,
    rh_from_t_td,
)


def test_nesterov_accumulation_and_rain_reset():
    records = [
        DailyWeatherRecord("2026-02-01", 28.0, 14.0, 0.0),  # 28 * 14 = 392
        DailyWeatherRecord("2026-02-02", 29.0, 13.0, 4.5),  # Mưa >= 3 mm -> reset P = 0
        DailyWeatherRecord("2026-02-03", 26.0, 16.0, 0.0),  # 26 * 10 = 260
        DailyWeatherRecord("2026-02-04", 28.0, 14.0, 1.2),  # Mưa < 3 mm -> cộng dồn: 260 + 392 = 652
    ]
    res = compute_nesterov_series(records, rain_reset_mm=3.0, profile="standard")
    assert res.data_status == "OK"
    assert res.p_value == 652.0
    assert res.dry_days == 2
    assert res.level == 2
    assert res.roman == "II"


def test_nesterov_five_levels():
    assert classify_nesterov(150.0)[0] == 1
    assert classify_nesterov(300.0)[0] == 1
    assert classify_nesterov(301.0)[0] == 2
    assert classify_nesterov(1500.0)[0] == 3
    assert classify_nesterov(5200.0)[0] == 4
    assert classify_nesterov(10500.0)[0] == 5


def test_missing_weather_never_shows_false_safe():
    """Giai đoạn 6: Thiếu dữ liệu ngày dự báo KHÔNG được trả về Cấp I 'An toàn' giả."""
    records = [
        DailyWeatherRecord("2026-02-01", 28.0, 14.0, 0.0),
        DailyWeatherRecord("2026-02-02", None, None, None),
    ]
    res = compute_nesterov_series(records)
    assert res.data_status == "NO_DATA"
    assert res.level is None
    assert res.p_value is None
    assert res.roman == "?"


def test_dewpoint_rh_roundtrip_and_lapse_rate():
    td = dewpoint_from_t_rh(27.0, 50.0)
    rh = rh_from_t_td(27.0, td)
    assert abs(rh - 50.0) < 0.2
    # Cao hơn 500 m phải mát hơn 3.25 °C
    t_high = adjust_temp_by_elevation(25.0, target_elev_m=1700.0, reference_elev_m=1200.0)
    assert abs(t_high - 21.75) < 0.01
