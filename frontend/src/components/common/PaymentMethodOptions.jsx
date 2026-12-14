import React, { useId } from 'react';
import { LoadingSpinner } from './LoadingIndicator';

export default function PaymentMethodOptions({
  paymentTypes, loading, value, onChange, disabled = false, title = 'Способ оплаты *',
}) {
  const group = useId();
  return (
    <div className="curai-payment-methods space-y-2 max-h-72 overflow-y-auto" role="radiogroup" aria-label={title} aria-busy={loading}>
      <h4>{title}</h4>
      {loading ? (
        <div role="status" className="text-center py-4 text-curai-muted"><LoadingSpinner />Загрузка способов оплаты...</div>
      ) : paymentTypes.length === 0 ? (
        <div className="text-center py-4 text-curai-muted">
          <p>Нет доступных способов оплаты</p>
          <p className="text-xs mt-1">Добавьте их в разделе «Тип оплаты» в справочнике</p>
        </div>
      ) : paymentTypes.map(pt => (
        <label key={pt.id}
          className={'flex items-center gap-3 w-full px-3 py-2.5 rounded-md border cursor-pointer transition-all ' +
            (value === pt.id ? 'border-curai-control bg-curai-selected' : 'border-curai-border bg-curai-subtle hover:bg-curai-selected')}>
          <input type="radio" name={group} checked={value === pt.id} value={pt.id} disabled={disabled}
            onChange={() => onChange(pt)} className="accent-blue-600" />
          <div className="flex-1 min-w-0">
            <div className="font-medium text-curai-ink text-sm">{pt.name}</div>
            {pt.description && <div className="text-xs text-curai-muted">{pt.description}</div>}
          </div>
        </label>
      ))}
    </div>
  );
}
