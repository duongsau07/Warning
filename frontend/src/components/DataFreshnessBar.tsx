import React from 'react';
import { Clock } from 'lucide-react';
import type { FreshnessPayload } from '../types';

interface DataFreshnessBarProps {
  freshness: FreshnessPayload | null;
  disclaimer: string;
}

export const DataFreshnessBar: React.FC<DataFreshnessBarProps> = ({ freshness, disclaimer }) => {
  const dotClass = (status: string) => {
    if (status === 'FRESH') return 'dot dot-fresh';
    if (status === 'DELAYED_NORMAL') return 'dot dot-delayed';
    if (status === 'STALE') return 'dot dot-stale';
    if (status === 'STATIC') return 'dot dot-static';
    return 'dot dot-error';
  };

  return (
    <footer className="freshness-bar">
      <div className="freshness-sources">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontWeight: 700, color: '#f8fafc' }}>
          <Clock size={12} /> Tuổi dữ liệu ({freshness?.checked_at_ict ?? '—'}):
        </span>
        {freshness?.sources.map((src) => (
          <span
            key={src.key}
            className="source-pill"
            title={`${src.ee_id} — ${src.purpose}\n${src.note}`}
          >
            <span className={dotClass(src.status)} />
            <strong>{src.name}:</strong>
            <span style={{ color: src.latest_utc ? '#cbd5e1' : '#fca5a5' }}>
              {src.latest_utc ?? 'KHÔNG KHẢ DỤNG'}
            </span>
          </span>
        ))}
      </div>
      <div className="disclaimer-line">
        <span>⚠ {disclaimer}</span>
        <span>Nguồn điểm cháy: VIIRS NOAA-20 (không dựa vào MODIS Terra từ 01/12/2026)</span>
      </div>
    </footer>
  );
};
