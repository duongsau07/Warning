import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import type { ForecastPayload, GeeOverlayKey, GridCell, MapDisplayMode, WardSummary } from '../types';

interface RiskMapProps {
  forecast: ForecastPayload | null;
  displayMode: MapDisplayMode;
  selectedCellId: string | null;
  focusTarget: { lat: number; lon: number; zoom?: number } | null;
  onSelectCell: (cell: GridCell) => void;
  onSelectWard: (ward: WardSummary) => void;
}

const LEGEND_ITEMS = [
  { roman: 'I', label: 'Thấp (≤ 300)', color: '#2E7D32' },
  { roman: 'II', label: 'Trung bình (301–1.000)', color: '#8BC34A' },
  { roman: 'III', label: 'Cao (1.001–4.000)', color: '#FBC02D' },
  { roman: 'IV', label: 'Nguy hiểm (4.001–10.000)', color: '#F57C00' },
  { roman: 'V', label: 'Cực kỳ nguy hiểm (> 10.000)', color: '#C62828' },
  { roman: '?', label: 'Thiếu dữ liệu / Không báo an toàn giả', color: '#64748B' },
];

export const RiskMap: React.FC<RiskMapProps> = ({
  forecast,
  displayMode,
  selectedCellId,
  focusTarget,
  onSelectCell,
  onSelectWard,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const baseLayerRef = useRef<L.TileLayer | null>(null);
  const geeTileLayerRef = useRef<L.TileLayer | null>(null);
  const riskLayerRef = useRef<L.LayerGroup | null>(null);
  const viirsLayerRef = useRef<L.LayerGroup | null>(null);
  const gpsMarkerRef = useRef<L.CircleMarker | null>(null);

  const [showViirs, setShowViirs] = useState(true);
  const [basemap, setBasemap] = useState<'satellite' | 'street'>('satellite');
  const [geeOverlay, setGeeOverlay] = useState<GeeOverlayKey>('none');
  const [locating, setLocating] = useState(false);

  // Khởi tạo bản đồ Leaflet 1 lần (dùng preferCanvas để vẽ mượt 2.000+ ô lưới 500 m trên cả điện thoại)
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      center: [11.93, 108.46],
      zoom: 12,
      zoomControl: true,
      preferCanvas: true,
    });

    riskLayerRef.current = L.layerGroup().addTo(map);
    viirsLayerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Chuyển bản đồ nền (Ảnh vệ tinh / Bản đồ đường)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (baseLayerRef.current) {
      map.removeLayer(baseLayerRef.current);
    }

    const url =
      basemap === 'satellite'
        ? 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
        : 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
    const attribution =
      basemap === 'satellite'
        ? 'Imagery © Esri | Đà Lạt Wildfire Warning'
        : '© OpenStreetMap contributors';

    baseLayerRef.current = L.tileLayer(url, { attribution, maxZoom: 18 }).addTo(map);
    baseLayerRef.current.bringToBack();
  }, [basemap]);

  // Phủ lớp ảnh vệ tinh thật từ Google Earth Engine (Sentinel-2 RGB / NDMI / Nesterov Raster)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (geeTileLayerRef.current) {
      map.removeLayer(geeTileLayerRef.current);
      geeTileLayerRef.current = null;
    }

    if (geeOverlay === 'none' || !forecast?.gee_tiles?.available) return;
    const layerMeta = forecast.gee_tiles.layers[geeOverlay];
    if (!layerMeta?.url) return;

    geeTileLayerRef.current = L.tileLayer(layerMeta.url, {
      opacity: layerMeta.opacity ?? 0.8,
      attribution: 'Google Earth Engine (Sentinel-2 / ERA5 / GFS)',
      maxZoom: 18,
    }).addTo(map);
  }, [geeOverlay, forecast?.gee_tiles]);

  // Di chuyển camera khi chọn xã/phường
  useEffect(() => {
    if (mapRef.current && focusTarget) {
      mapRef.current.flyTo([focusTarget.lat, focusTarget.lon], focusTarget.zoom ?? 13, {
        duration: 0.6,
      });
    }
  }, [focusTarget]);

  // Vẽ lớp nguy cơ (Lưới 500 m hoặc Xã/Phường)
  useEffect(() => {
    const riskGroup = riskLayerRef.current;
    if (!riskGroup || !forecast) return;
    riskGroup.clearLayers();

    if (displayMode === 'grid') {
      forecast.cells.forEach((cell) => {
        const isSelected = cell.cell_id === selectedCellId;
        const rect = L.rectangle(cell.bounds, {
          color: isSelected ? '#0F172A' : '#ffffff',
          weight: isSelected ? 2.5 : 0.6,
          fillColor: cell.risk_color,
          fillOpacity: cell.risk_level === null ? 0.55 : 0.76,
        });

        const pText = cell.nesterov_p !== null ? `P=${Math.round(cell.nesterov_p)}` : 'Thiếu dữ liệu';
        const rfText = cell.rf_probability !== null ? ` · RF ${(cell.rf_probability * 100).toFixed(0)}%` : '';
        rect.bindTooltip(
          `<strong>${cell.ward_name}</strong> (${cell.sub_compartment})<br/>Cấp ${cell.risk_roman} — ${cell.risk_label} (${pText}${rfText})`,
          { sticky: true },
        );
        rect.on('click', () => onSelectCell(cell));
        rect.addTo(riskGroup);
      });
    } else {
      forecast.wards.forEach((ward) => {
        const radius = Math.max(12, Math.min(28, 10 + Math.sqrt(ward.total_cells) * 3.2));
        const marker = L.circleMarker([ward.lat, ward.lon], {
          radius,
          color: '#0f172a',
          weight: 2,
          fillColor: ward.risk_color,
          fillOpacity: 0.85,
        });
        marker.bindTooltip(
          `<strong>${ward.ward_name}</strong> (${ward.sub_compartment})<br/>Cấp ${ward.risk_roman} — ${ward.risk_label}<br/>Ô rừng ≥ IV: ${ward.alert_cells_iv_v}/${ward.total_cells}`,
          { direction: 'top' },
        );
        marker.on('click', () => onSelectWard(ward));
        marker.addTo(riskGroup);
      });
    }
  }, [forecast, displayMode, selectedCellId, onSelectCell, onSelectWard]);

  // Vẽ lớp điểm cháy gần đây VIIRS NOAA-20
  useEffect(() => {
    const viirsGroup = viirsLayerRef.current;
    if (!viirsGroup || !forecast) return;
    viirsGroup.clearLayers();
    if (!showViirs) return;

    forecast.viirs_hotspots.forEach((pt) => {
      const icon = L.divIcon({
        className: 'viirs-pin',
        html: `<div style="width:18px;height:18px;border-radius:50%;background:#ff1744;border:2px solid #ffffff;box-shadow:0 0 0 4px rgba(255,23,68,0.35);display:flex;align-items:center;justify-content:center;color:white;font-size:10px;font-weight:900;">🔥</div>`,
        iconSize: [18, 18],
        iconAnchor: [9, 9],
      });
      const marker = L.marker([pt.lat, pt.lon], { icon });
      marker.bindPopup(
        `<div style="font-size:12px;line-height:1.45;min-width:210px;">
          <strong style="color:#c62828;">Điểm nhiệt VIIRS NOAA-20</strong><br/>
          <b>Vị trí:</b> ${pt.ward_name} (${pt.sub_compartment})<br/>
          <b>Giờ quan sát:</b> ${pt.observed_ict}<br/>
          <span style="color:#64748b;">(${pt.observed_utc})</span><br/>
          <b>Công suất bức xạ (FRP):</b> ${pt.frp_mw} MW<br/>
          <b>Độ tin cậy:</b> ${pt.confidence.toUpperCase()}<br/>
          <i style="color:#475569;font-size:11px;">${pt.note}</i>
        </div>`,
      );
      marker.addTo(viirsGroup);
    });
  }, [forecast, showViirs]);

  const handleLocateMe = () => {
    if (!navigator.geolocation || !mapRef.current) return;
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const { latitude, longitude } = pos.coords;
        const map = mapRef.current;
        if (!map) return;
        if (gpsMarkerRef.current) map.removeLayer(gpsMarkerRef.current);
        gpsMarkerRef.current = L.circleMarker([latitude, longitude], {
          radius: 8,
          color: '#ffffff',
          weight: 3,
          fillColor: '#2563eb',
          fillOpacity: 1,
        })
          .bindTooltip('Vị trí GPS của bạn', { direction: 'top' })
          .addTo(map);
        map.flyTo([latitude, longitude], 14, { duration: 0.7 });

        // Tự chọn ô lưới 500 m gần vị trí kiểm lâm nhất
        if (forecast && forecast.cells.length > 0) {
          let best = forecast.cells[0];
          let bestD = Infinity;
          for (const c of forecast.cells) {
            const d = (c.lat - latitude) ** 2 + (c.lon - longitude) ** 2;
            if (d < bestD) {
              bestD = d;
              best = c;
            }
          }
          onSelectCell(best);
        }
      },
      () => setLocating(false),
      { enableHighAccuracy: true, timeout: 8000 },
    );
  };

  const summary = forecast?.summary;

  return (
    <div className="map-column">
      <div ref={containerRef} className="leaflet-container" />

      {/* Thẻ thống kê nhanh trên bản đồ */}
      {summary && (
        <div className="map-overlay-top">
          <div className="kpi-chip">
            <div className="kpi-label">Ô rừng 500 m</div>
            <div className="kpi-value">{summary.total_forest_cells}</div>
          </div>
          <div className="kpi-chip">
            <div className="kpi-label">Ô Cấp IV–V</div>
            <div className="kpi-value" style={{ color: summary.alert_cells_iv_v > 0 ? '#c62828' : '#15803d' }}>
              {summary.alert_cells_iv_v}
            </div>
          </div>
          <div className="kpi-chip">
            <div className="kpi-label">Nesterov P cao nhất</div>
            <div className="kpi-value">
              {summary.max_nesterov_p !== null ? Math.round(summary.max_nesterov_p).toLocaleString('vi-VN') : 'NO_DATA'}
            </div>
          </div>
          {summary.no_data_cells > 0 && (
            <div className="kpi-chip" style={{ borderColor: '#ef4444', background: '#fef2f2' }}>
              <div className="kpi-label" style={{ color: '#991b1b' }}>Ô thiếu dữ liệu</div>
              <div className="kpi-value" style={{ color: '#991b1b' }}>{summary.no_data_cells}</div>
            </div>
          )}
        </div>
      )}

      {/* Bật/tắt lớp bản đồ */}
      <div className="map-layer-toggle">
        <label className="toggle-check">
          <input type="checkbox" checked={showViirs} onChange={(e) => setShowViirs(e.target.checked)} />
          <span>Điểm cháy VIIRS ({forecast?.viirs_hotspots.length ?? 0})</span>
        </label>
        <div style={{ display: 'flex', gap: 4 }}>
          <button
            type="button"
            className="btn-outline"
            style={{
              padding: '4px 8px',
              fontSize: 11,
              background: basemap === 'satellite' ? '#0f172a' : '#fff',
              color: basemap === 'satellite' ? '#fff' : '#0f172a',
            }}
            onClick={() => setBasemap('satellite')}
          >
            Vệ tinh
          </button>
          <button
            type="button"
            className="btn-outline"
            style={{
              padding: '4px 8px',
              fontSize: 11,
              background: basemap === 'street' ? '#0f172a' : '#fff',
              color: basemap === 'street' ? '#fff' : '#0f172a',
            }}
            onClick={() => setBasemap('street')}
          >
            Địa hình
          </button>
        </div>
        <div style={{ borderTop: '1px solid #e2e8f0', paddingTop: 6 }}>
          <div style={{ fontSize: 10.5, fontWeight: 700, color: '#475569', marginBottom: 4 }}>
            Ảnh raster GEE thật {forecast?.gee_tiles?.available ? '● Sẵn sàng' : '○ Cần khóa GEE'}
          </div>
          <select
            aria-label="Chọn lớp ảnh vệ tinh GEE thật"
            value={geeOverlay}
            onChange={(e) => setGeeOverlay(e.target.value as GeeOverlayKey)}
            disabled={!forecast?.gee_tiles?.available}
            title={forecast?.gee_tiles?.reason ?? 'Phủ trực tiếp ảnh tile từ Google Earth Engine'}
            style={{
              width: '100%',
              fontSize: 11,
              padding: '4px 6px',
              borderRadius: 6,
              border: '1px solid #cbd5e1',
              background: forecast?.gee_tiles?.available ? '#ffffff' : '#f1f5f9',
              color: '#0f172a',
            }}
          >
            <option value="none">Tắt lớp phủ ảnh GEE</option>
            <option value="sentinel2_rgb">Sentinel-2 RGB sạch mây</option>
            <option value="ndmi">Bản đồ độ ẩm tán lá NDMI</option>
            <option value="nesterov_raster">Raster Nesterov 500 m</option>
          </select>
        </div>
        <button
          type="button"
          className="btn-outline"
          style={{ padding: '5px 8px', fontSize: 11, marginTop: 2 }}
          onClick={handleLocateMe}
          disabled={locating}
          title="Định vị GPS trên điện thoại để xem cấp nguy cơ tại tiểu khu đang đứng"
        >
          {locating ? 'Đang định vị GPS...' : '📍 Vị trí GPS của tôi'}
        </button>
      </div>

      {/* Chú giải 5 cấp màu */}
      <div className="map-legend">
        <div className="legend-title">5 Cấp nguy cơ cháy rừng (P)</div>
        {LEGEND_ITEMS.map((item) => (
          <div key={item.roman} className="legend-item">
            <span className="legend-swatch" style={{ background: item.color }} />
            <span>
              <strong>Cấp {item.roman}:</strong> {item.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};
