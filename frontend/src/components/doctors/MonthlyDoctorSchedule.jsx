import React, { useEffect, useState } from 'react';
import Modal from '../modals/Modal';
import { inputClasses, selectClasses, buttonPrimaryClasses, buttonSecondaryClasses } from '../modals/modalUtils';
import { scheduleErrorMessage } from './scheduleValidation';

const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const pad = n => String(n).padStart(2, '0');
const initialMonth = () => new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Almaty', year: 'numeric', month: '2-digit',
}).format(new Date());
export function makeMonthDays(month) {
  if (!/^20\d{2}-(0[1-9]|1[0-2])$/.test(month)) return [];
  const [year, m] = month.split('-').map(Number);
  return Array.from({ length: new Date(Date.UTC(year, m, 0)).getUTCDate() }, (_, i) => ({
    date: month + '-' + pad(i + 1),
    number: i + 1,
    weekday: (new Date(Date.UTC(year, m - 1, i + 1)).getUTCDay() + 6) % 7,
  }));
}
const defaultsForNew = { room_id: '', start_time: '09:00', end_time: '18:00' };

export default function MonthlyDoctorSchedule({ api, doctors, rooms, onClose, onSaved }) {
  const [doctor, setDoctor] = useState('');
  const [month, setMonth] = useState(initialMonth);
  const [revision, setRevision] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const [recovery, setRecovery] = useState(false);
  const [reload, setReload] = useState(0);
  const [template, setTemplate] = useState(defaultsForNew);
  const [draft, setDraft] = useState({});
  const days = makeMonthDays(month);
  const endpoint = api + '/api/doctors/' + encodeURIComponent(doctor) + '/schedule-month';
  const headers = () => ({ Authorization: 'Bearer ' + localStorage.getItem('token'), 'Content-Type': 'application/json' });

  useEffect(() => {
    if (!doctor || makeMonthDays(month).length === 0) return;
    const request = new AbortController();
    setLoading(true);
    setRevision(null);
    setError('');
    setRecovery(false);
    fetch(endpoint + '?month=' + encodeURIComponent(month), { headers: headers(), signal: request.signal })
      .then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(scheduleErrorMessage(body.detail) || 'Не удалось загрузить график месяца.');
        if (!request.signal.aborted) {
          setRevision(body.revision);
          setSaved(body.shifts !== null);
          setDraft(Object.fromEntries((body.shifts || []).map(row => [row.date, row])));
        }
      })
      .catch(err => { if (!request.signal.aborted) setError(err.message); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [doctor, month, endpoint, reload]);

  const changeScope = (set, value) => {
    setRevision(null);
    setSaved(false);
    setDraft({});
    setError('');
    setRecovery(false);
    setLoading(false);
    set(value);
  };
  const ready = revision !== null && !loading && !saving;
  const selected = days.filter(day => draft[day.date]);
  const chooseDates = weekdaysOnly => {
    setDraft(old => {
      const next = { ...old };
      for (const day of days) {
        if ((!weekdaysOnly || day.weekday < 5) && !next[day.date]) {
          next[day.date] = { ...template, date: day.date };
        }
      }
      return next;
    });
  };
  const flipDate = day => setDraft(old => {
    const next = { ...old };
    if (next[day.date]) delete next[day.date];
    else next[day.date] = { ...template, date: day.date };
    return next;
  });
  const changeRow = (day, field, value) => setDraft(old => ({
    ...old, [day]: { ...old[day], [field]: value },
  }));

  const save = async restoreWeekly => {
    if (!ready) return;
    const shifts = restoreWeekly ? null : selected.map(day => draft[day.date]);
    if (!restoreWeekly) {
      if (!shifts.length) { setError('Выберите хотя бы одну рабочую дату.'); return; }
      const invalid = shifts.find(row => !row.room_id || !row.start_time || !row.end_time || row.start_time >= row.end_time);
      if (invalid) { setError(invalid.date + ': укажите кабинет и время, окончание должно быть позже начала.'); return; }
    }
    setSaving(true);
    setError('');
    try {
      const response = await fetch(endpoint, {
        method: 'PUT', headers: headers(), body: JSON.stringify({ month, revision, shifts }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(scheduleErrorMessage(body.detail) || 'Не удалось сохранить график месяца.');
      onSaved(restoreWeekly ? 'Недельный график возвращён для выбранного месяца.' : 'График на месяц сохранён.');
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };
  const roomOptions = <><option value="">Выберите кабинет</option>{rooms.filter(room => room.is_active !== false)
    .map(room => <option key={room.id} value={room.id}>{room.name}</option>)}</>;
  return <Modal show onClose={saving ? () => {} : onClose} title="График на месяц" size="max-w-3xl">
    <div className="space-y-4">
      <p className="text-sm text-curai-muted">В этом месяце действуют только выбранные даты. В остальные месяцы недельный график не меняется.</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="text-sm">Врач<select aria-label='Врач' className={selectClasses} value={doctor} disabled={saving} onChange={event => changeScope(setDoctor, event.target.value)}>
          <option value="">Выберите врача</option>{doctors.filter(row => row.is_active).map(row => <option key={row.id} value={row.id}>{row.full_name}</option>)}
        </select></label>
        <label className="text-sm">Месяц<input className={inputClasses} type="month" value={month} min="2000-01" max="2099-12" disabled={saving} onChange={event => changeScope(setMonth, event.target.value)} /></label>
      </div>
      {loading && <p role="status" className="text-sm">Загружается график месяца…</p>}
      {doctor && revision !== null && <fieldset className="space-y-3" disabled={!ready}>
        <legend className="text-sm font-medium">Кабинет и часы для новых дат</legend>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <label className="text-sm">Кабинет<select aria-label='Кабинет' className={selectClasses} value={template.room_id}
            onChange={e => setTemplate({ ...template, room_id: e.target.value })}>{roomOptions}</select></label>
          <label className="text-sm">С<input aria-label='С' type="time" className={inputClasses} value={template.start_time}
            onChange={e => setTemplate({ ...template, start_time: e.target.value })} /></label>
          <label className="text-sm">До<input aria-label='До' type="time" className={inputClasses} value={template.end_time}
            onChange={e => setTemplate({ ...template, end_time: e.target.value })} /></label>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={buttonSecondaryClasses} onClick={() => chooseDates(true)}>Добавить Пн–Пт</button>
          <button type="button" className={buttonSecondaryClasses} onClick={() => chooseDates(false)}>Добавить все даты</button>
          <button type="button" className={buttonSecondaryClasses} onClick={() => setDraft({})}>Снять выбор</button>
        </div>
        <div className="grid grid-cols-7 gap-1 text-center">
          {weekdays.map(day => <span className="text-xs text-curai-muted" key={day}>{day}</span>)}
          {Array.from({ length: days[0]?.weekday || 0 }, (_, i) => <span aria-hidden="true" key={'empty-' + i} />)}
          {days.map(day => <button type="button" key={day.date} aria-label={day.date} aria-pressed={Boolean(draft[day.date])}
            className={'rounded-md border px-1 py-2 text-sm ' + (draft[day.date]
              ? 'border-curai-blue bg-curai-blue text-white' : 'border-curai-control hover:border-curai-blue')}
            onClick={() => flipDate(day)}>{day.number}</button>)}
        </div>
        {selected.length > 0 && <details>
          <summary className="cursor-pointer text-sm font-medium">Кабинет и время по датам ({selected.length})</summary>
          <div className="mt-2 space-y-2">
            {selected.map(day => <div key={day.date} className="grid grid-cols-2 items-center gap-2 sm:grid-cols-4">
              <strong className="text-sm">{day.date.slice(8)}.{day.date.slice(5, 7)} · {weekdays[day.weekday]}</strong>
              <select aria-label={'Кабинет ' + day.date} className={selectClasses} value={draft[day.date].room_id} onChange={e => changeRow(day.date, 'room_id', e.target.value)}>{roomOptions}</select>
              <input type="time" aria-label={'Начало ' + day.date} className={inputClasses} value={draft[day.date].start_time} onChange={e => changeRow(day.date, 'start_time', e.target.value)} />
              <input type="time" aria-label={'Окончание ' + day.date} className={inputClasses} value={draft[day.date].end_time} onChange={e => changeRow(day.date, 'end_time', e.target.value)} />
            </div>)}
          </div>
        </details>}
      </fieldset>}
      {error && <div role="alert" className="text-sm text-curai-negative">{error} {doctor && <button type="button" className="underline" disabled={saving} onClick={() => setReload(n => n + 1)}>Загрузить заново</button>}</div>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {saved && !recovery && <button type="button" className={buttonSecondaryClasses} disabled={!ready} onClick={() => setRecovery(true)}>Вернуть недельный</button>}
        {saved && recovery && <button type="button" className={buttonSecondaryClasses} disabled={!ready} onClick={() => save(true)}>Подтвердить возврат недельного графика</button>}
        <button type="button" className={buttonSecondaryClasses} disabled={saving} onClick={onClose}>Закрыть</button>
        <button type="button" className={buttonPrimaryClasses} disabled={!ready || selected.length === 0} onClick={() => save(false)}>
          {saving ? 'Сохранение…' : 'Сохранить (' + selected.length + ' дн.)'}
        </button>
      </div>
    </div>
  </Modal>;
}
