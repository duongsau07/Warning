import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { fetchEvaluation } from '../api';
import type { EvaluationPayload } from '../types';

interface EvaluationModalProps {
  open: boolean;
  onClose: () => void;
}

export const EvaluationModal: React.FC<EvaluationModalProps> = ({ open, onClose }) => {
  const [data, setData] = useState<EvaluationPayload | null>(null);

  useEffect(() => {
    if (open && !data) {
      fetchEvaluation().then(setData).catch(() => {});
    }
  }, [open, data]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Đánh giá mô hình: Random Forest vs Nesterov</h2>
            <div style={{ fontSize: 12, color: '#64748b' }}>
              Kiểm chứng theo thời gian & theo vùng (Giai đoạn 3–5)
            </div>
          </div>
          <button type="button" className="btn-outline" style={{ flex: 'none', padding: '6px 10px' }} onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {!data ? (
          <div>Đang tải báo cáo đánh giá...</div>
        ) : (
          <>
            <div
              style={{
                background: '#f0fdf4',
                border: '1px solid #bbf7d0',
                borderRadius: 10,
                padding: '10px 12px',
                fontSize: 12.5,
                color: '#166534',
                marginBottom: 12,
              }}
            >
              <strong>Khuyến nghị triển khai:</strong> {data.recommendation}
            </div>

            <div style={{ fontSize: 12, color: '#334155', marginBottom: 10 }}>
              • <strong>Nguồn dữ liệu huấn luyện RF:</strong>{' '}
              <span style={{ fontWeight: 700, color: data.training_data_source?.startsWith('REAL') ? '#15803d' : '#b45309' }}>
                {data.training_data_source ?? 'SYNTHETIC_BENCHMARK'}
              </span><br />
              • <strong>Chiến lược chia dữ liệu:</strong> {data.split_strategy} ({data.train_size} mẫu huấn luyện / {data.test_size} mẫu kiểm tra)<br />
              • <strong>Tỷ lệ mẫu:</strong> {data.sample_ratio_fire_to_nonfire}
            </div>

            <table className="eval-table">
              <thead>
                <tr>
                  <th>Mô hình (Tập kiểm tra {data.test_years.join('–')})</th>
                  <th>Recall (Báo trước cháy)</th>
                  <th>Precision</th>
                  <th>Tỷ lệ báo nhầm (FAR)</th>
                  <th>ROC-AUC</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>Random Forest (Xác suất)</strong></td>
                  <td style={{ fontWeight: 700, color: '#15803d' }}>{(data.rf_metrics.recall * 100).toFixed(1)}%</td>
                  <td>{(data.rf_metrics.precision * 100).toFixed(1)}%</td>
                  <td>{(data.rf_metrics.false_alarm_rate * 100).toFixed(1)}%</td>
                  <td style={{ fontWeight: 700 }}>{data.rf_metrics.auc.toFixed(3)}</td>
                </tr>
                <tr>
                  <td><strong>Nesterov Baseline (P &gt; 4.000)</strong></td>
                  <td>{(data.nesterov_metrics.recall * 100).toFixed(1)}%</td>
                  <td>{(data.nesterov_metrics.precision * 100).toFixed(1)}%</td>
                  <td>{(data.nesterov_metrics.false_alarm_rate * 100).toFixed(1)}%</td>
                  <td>{data.nesterov_metrics.auc.toFixed(3)}</td>
                </tr>
              </tbody>
            </table>

            <h3 style={{ fontSize: 14, margin: '10px 0 6px 0' }}>Kiểm tra theo cụm vùng Đà Lạt</h3>
            <table className="eval-table">
              <thead>
                <tr>
                  <th>Cụm vùng</th>
                  <th>Số mẫu</th>
                  <th>RF Recall / AUC</th>
                  <th>Nesterov Recall / AUC</th>
                </tr>
              </thead>
              <tbody>
                {data.regional_validation.map((r) => (
                  <tr key={r.zone}>
                    <td>{r.zone}</td>
                    <td>{r.samples}</td>
                    <td><strong>{(r.rf_recall * 100).toFixed(1)}%</strong> / {r.rf_auc.toFixed(3)}</td>
                    <td>{(r.nesterov_recall * 100).toFixed(1)}% / {r.nesterov_auc.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3 style={{ fontSize: 14, margin: '10px 0 6px 0' }}>Độ quan trọng đặc trưng (Feature Importance)</h3>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '8px 18px', marginBottom: 14 }}>
              {data.feature_importance.slice(0, 10).map((fi) => (
                <div key={fi.feature}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 3 }}>
                    <span>{fi.label}</span>
                    <strong>{(fi.importance * 100).toFixed(1)}%</strong>
                  </div>
                  <div className="fi-bar-track">
                    <div className="fi-bar-fill" style={{ width: `${Math.min(100, fi.importance * 350)}%` }} />
                  </div>
                </div>
              ))}
            </div>

            <div
              style={{
                background: '#fffbeb',
                border: '1px solid #fde68a',
                borderRadius: 8,
                padding: '9px 11px',
                fontSize: 11.5,
                color: '#92400e',
              }}
            >
              <strong>Lưu ý khoa học:</strong> {data.era5_optimism_note}
            </div>
          </>
        )}
      </div>
    </div>
  );
};
