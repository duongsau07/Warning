import React from 'react';
import { AlertTriangle, Compass, Droplets, MapPin, Mountain, Thermometer, Wind } from 'lucide-react';
import type { GridCell } from '../types';

interface CellInspectorProps {
  cell: GridCell | null;
}

export const CellInspector: React.FC<CellInspectorProps> = ({ cell }) => {
  if (!cell) {
    return (
      <div style={{ textAlign: 'center', padding: '32px 14px', color: '#64748b' }}>
        <MapPin size={30} style={{ marginBottom: 8, opacity: 0.6 }} />
        <div style={{ fontWeight: 700, color: '#1e293b', marginBottom: 4 }}>Chưa chọn ô lưới 500 m</div>
        <div style={{ fontSize: 12 }}>
          Bấm vào bất kỳ ô rừng nào trên bản đồ để xem nhiệt độ, độ ẩm, số ngày không mưa, NDMI, độ dốc và giải thích nguyên nhân.
        </div>
      </div>
    );
  }

  const m = cell.metrics;
  const fmt = (val: number | null, suffix = '', digits = 1) =>
    val === null || val === undefined ? 'Thiếu dữ liệu' : `${val.toFixed(digits)}${suffix}`;

  return (
    <div>
      {/* Khung tổng quan cấp nguy cơ */}
      <div
        className="risk-hero"
        style={{
          borderLeft: `5px solid ${cell.risk_color}`,
          background: cell.risk_level === null ? '#f1f5f9' : '#fffaf5',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
          <div>
            <div style={{ fontSize: 11, color: '#64748b', fontWeight: 600 }}>
              Ô {cell.cell_id} · {cell.sub_compartment}
            </div>
            <div style={{ fontSize: 16, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
              {cell.ward_name}
            </div>
            <div style={{ fontSize: 11, color: '#64748b' }}>
              Tọa độ: {cell.lat.toFixed(4)}°N, {cell.lon.toFixed(4)}°E
            </div>
          </div>
          <div
            style={{
              background: cell.risk_color,
              color: '#ffffff',
              padding: '5px 10px',
              borderRadius: 8,
              textAlign: 'center',
              minWidth: 74,
            }}
          >
            <div style={{ fontSize: 10, opacity: 0.9 }}>CẤP</div>
            <div style={{ fontSize: 18, fontWeight: 900, lineHeight: 1.1 }}>{cell.risk_roman}</div>
          </div>
        </div>

        <div style={{ display: 'flex', gap: 12, marginTop: 10, fontSize: 12 }}>
          <div>
            <span style={{ color: '#64748b' }}>Nesterov P: </span>
            <strong>
              {cell.nesterov_p !== null ? Math.round(cell.nesterov_p).toLocaleString('vi-VN') : 'NO_DATA'}
            </strong>
          </div>
          <div>
            <span style={{ color: '#64748b' }}>Xác suất RF: </span>
            <strong>
              {cell.rf_probability !== null ? `${(cell.rf_probability * 100).toFixed(1)}%` : 'NO_DATA'}
            </strong>
          </div>
        </div>

        {cell.status_reason && (
          <div
            style={{
              marginTop: 10,
              padding: '7px 9px',
              borderRadius: 8,
              background: '#fef2f2',
              border: '1px solid #fecaca',
              color: '#991b1b',
              fontSize: 11.5,
              display: 'flex',
              gap: 6,
              alignItems: 'flex-start',
            }}
          >
            <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>{cell.status_reason}</span>
          </div>
        )}
      </div>

      {/* Bảng thông số chính */}
      <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 8, color: '#334155' }}>
        Thông số khí tượng, thực vật & địa hình (13h ICT)
      </div>
      <div className="metric-grid">
        <div className="metric-card">
          <div className="metric-card-label"><Thermometer size={11} /> Nhiệt độ / Điểm sương</div>
          <div className="metric-card-val">
            {fmt(m.temp_13h_c, '°C')} / {fmt(m.dewpoint_13h_c, '°C')}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-card-label"><Droplets size={11} /> Độ ẩm (RH) / Không mưa</div>
          <div className="metric-card-val">
            {fmt(m.rh_13h_pct, '%', 0)} · {m.dry_days !== null ? `${m.dry_days} ngày` : 'Thiếu'}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-card-label">Độ ẩm tán lá (NDMI / NDVI)</div>
          <div className="metric-card-val">
            {m.ndmi !== null ? m.ndmi.toFixed(2) : 'Mây che'} / {m.ndvi !== null ? m.ndvi.toFixed(2) : '—'}
          </div>
          <div style={{ fontSize: 10, color: '#64748b' }}>Tuổi ảnh S2: {m.s2_age_days ?? '?'} ngày</div>
        </div>
        <div className="metric-card">
          <div className="metric-card-label"><Wind size={11} /> Gió 13h / Mưa 24h</div>
          <div className="metric-card-val">
            {fmt(m.wind_ms, ' m/s')} · {fmt(m.rain_24h_mm, ' mm')}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-card-label"><Mountain size={11} /> Độ cao / Độ dốc (SRTM)</div>
          <div className="metric-card-val">
            {fmt(m.elevation_m, ' m', 0)} · {fmt(m.slope_deg, '°')}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-card-label"><Compass size={11} /> Hướng sườn / Cách nương rẫy</div>
          <div className="metric-card-val">
            {fmt(m.aspect_deg, '°', 0)} · {m.dist_human_m !== null ? `${m.dist_human_m} m` : '—'}
          </div>
        </div>
      </div>

      {/* Giải thích yếu tố đóng góp */}
      <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 8, color: '#334155' }}>
        Giải thích yếu tố rủi ro tại ô này
      </div>
      {cell.drivers.map((d, idx) => (
        <div key={idx} className="driver-item">
          <div className="driver-head">
            <span>{d.factor}</span>
            <span className={`sev-${d.severity}`}>{d.value}</span>
          </div>
          <div className="driver-note">{d.note}</div>
        </div>
      ))}
    </div>
  );
};
