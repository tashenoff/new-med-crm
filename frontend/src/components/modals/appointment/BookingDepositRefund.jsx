import React, { useEffect, useState, useRef } from 'react';
import PaymentMethodOptions from '../../common/PaymentMethodOptions';
import { canAction } from '../../../utils/permissions';
const API_BASE_URL = (import.meta.env?.VITE_BACKEND_URL || '') + '/api';

const money = value => new Intl.NumberFormat('ru-KZ', { style: 'currency', currency: 'KZT' }).format(value || 0);
export const canRefundBooking = user => ['administrator', 'admin', 'super_admin'].includes(user?.role) &&
  canAction(user, 'calendar_view', 'calendar_edit', 'patients_view');
const headers = () => ({ Authorization: 'Bearer ' + localStorage.getItem('token'), 'Content-Type': 'application/json' });
async function request(url, options = {}) {
  const response = await fetch(API_BASE_URL + url, { ...options, headers: headers() });
  const body = await response.json();
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Не удалось оформить возврат');
  return body;
}

export default function BookingDepositRefund({ appointment, user, onRecorded }) {
  const id = appointment?.id || appointment?._id;
  const [quote, setQuote] = useState(null);
  const [error, setError] = useState('');
  const [methods, setMethods] = useState([]);
  const [method, setMethod] = useState('');
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const active = Boolean(id && appointment?.status === 'cancelled' && Number(appointment?.deposit) > 0 && canRefundBooking(user));
  const current = useRef(id);
  current.current = id;

  useEffect(() => {
    if (!active) return;
    const abort = new AbortController();
    setQuote(null);
    setError('');
    setBusy(false);
    setMethod('');
    setMethods([]);
    Promise.all([
      request('/appointments/' + encodeURIComponent(id) + '/deposit-refund', { signal: abort.signal }),
      request('/payment-types', { signal: abort.signal }),
    ]).then(([result, types]) => {
      if (abort.signal.aborted) return;
      const options = Array.isArray(types) ? types.filter(type => type.is_active !== false) : [];
      setQuote(result);
      setMethods(options);
      if (options.some(type => type.id === result.payment_type_id)) setMethod(result.payment_type_id);
    }).catch(err => { if (!abort.signal.aborted) setError(err.message); });
    return () => abort.abort();
  }, [active, id, reload]);

  if (!active) return null;
  async function record() {
    if (!quote?.refundable_kzt || !method || busy) return;
    const label = methods.find(type => type.id === method)?.name;
    if (!window.confirm('Подтвердить фактический возврат ' + money(quote.refundable_kzt) + ' (' + label + ')? Система зафиксирует операцию, но не переводит деньги автоматически.')) return;
    setBusy(true);
    setError('');
    try {
      const result = await request('/appointments/' + encodeURIComponent(id) + '/deposit-refund', {
        method: 'POST', body: JSON.stringify({ amount_kzt: quote.refundable_kzt, payment_type_id: method })
      });
      if (current.current !== id) return;
      setQuote(result);
      onRecorded?.(result);
    } catch (err) {
      if (current.current === id) setError(err.message);
    } finally {
      if (current.current === id) setBusy(false);
    }
  }

  return <section className="mt-3 space-y-2 rounded-md border border-curai-border bg-curai-surface p-3" aria-label="Возврат предоплаты">
    <h4 className="font-medium text-curai-ink">Возврат предоплаты</h4>
    {error && <p role="alert" className="text-sm text-red-700">{error} <button type="button" className="underline" onClick={() => setReload(n => n + 1)} disabled={busy}>Обновить</button></p>}
    {!quote && !error && <p className="text-sm text-curai-muted">Проверка доступного остатка…</p>}
    {quote && <div className="space-y-2 text-sm">
      <p>Получено: <strong>{money(quote.received_kzt)}</strong></p>
      {quote.refunded_kzt > 0 ? <p role="status" className="font-medium text-green-700">Возврат оформлен: {money(quote.refunded_kzt)}{quote.refund?.payment_method_name ? ' · ' + quote.refund.payment_method_name : ''}</p>
      : <>
          {quote.assigned_kzt > 0 && <p>Зачислено в план лечения: {money(quote.assigned_kzt)}. Эти средства нельзя возвращать из записи.</p>}
          <p>Доступно к возврату: <strong>{money(quote.refundable_kzt)}</strong></p>
          {quote.refundable_kzt > 0 ? <>
            <PaymentMethodOptions title="Способ возврата *" paymentTypes={methods} loading={false}
              value={method} onChange={option => setMethod(option.id)} disabled={busy}/>
            <p className="text-xs text-curai-muted">Оформляйте после фактической выдачи или перевода денег пациенту.</p>
            <button type="button" className="curai-button curai-button-primary" onClick={record} disabled={!method || busy}>
              {busy ? 'Оформление…' : 'Подтвердить возврат'}
            </button>
          </> : <p className="text-curai-muted">Нет свободной предоплаты для возврата из записи.</p>}
        </>}
    </div>}
  </section>;
}

export function PatientBookingRefunds({ patientId, user, onRecorded }) {
  const [bookings, setBookings] = useState(null);
  const [opened, setOpened] = useState({});
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const allowed = patientId && canRefundBooking(user);
  useEffect(() => {
    if (!allowed) return;
    const abort = new AbortController();
    setBookings(null);
    setOpened({});
    setError('');
    request('/appointments?patient_id=' + encodeURIComponent(patientId), { signal: abort.signal })
      .then(rows => { if (!abort.signal.aborted) setBookings(rows.filter(a => a.status === 'cancelled' && Number(a.deposit) > 0)); })
      .catch(err => { if (!abort.signal.aborted) setError(err.message); });
    return () => abort.abort();
  }, [patientId, allowed, reload]);
  if (!allowed || (!error && !bookings?.length)) return null;
  return <section className="space-y-2 rounded-md border border-curai-border p-3">
    <h4 className="font-medium">Предоплаты отменённых записей</h4>
    {error && <p role="alert">{error} <button type="button" onClick={() => setReload(n => n + 1)}>Повторить</button></p>}
    {bookings?.map(appointment => <details key={appointment.id} onToggle={event => {
      const open = event.currentTarget.open;
      setOpened(previous => ({ ...previous, [appointment.id]: open }));
    }}>
      <summary className="cursor-pointer text-sm">{appointment.appointment_date} {appointment.appointment_time} · {appointment.doctor_name}
        {appointment.deposit_refunded_kzt > 0 ? ' · возврат оформлен' : ''}</summary>
      {opened[appointment.id] && <BookingDepositRefund appointment={appointment} user={user} onRecorded={result => {
        setBookings(previous => previous.map(a => a.id === appointment.id ? { ...a, deposit_refunded_kzt: result.refunded_kzt } : a));
        onRecorded?.(result);
      }}/>}
    </details>)}
  </section>;
}
