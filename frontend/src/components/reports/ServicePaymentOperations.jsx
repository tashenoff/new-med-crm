import React, { useEffect, useId, useState } from 'react';
import { API_BASE_URL } from '../../api/config';

const clinicTZ = 'Asia/Almaty';
const dateLabel = new Intl.DateTimeFormat('ru-KZ', { dateStyle: 'short', timeZone: clinicTZ });
const timeLabel = new Intl.DateTimeFormat('ru-KZ', { timeStyle: 'short', timeZone: clinicTZ });
const money = new Intl.NumberFormat('ru-KZ', { style: 'currency', currency: 'KZT' });
const months = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
  'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];
const paymentKinds = {
  service_receipt: 'Оплата услуги',
  session_receipt: 'Оплата сеанса',
  component_receipt: 'Оплата части услуги',
  plan_advance: 'Аванс по плану',
  appointment_deposit: 'Депозит при записи',
  historical_deposit: 'Депозит из старого журнала',
  deposit_correction: 'Корректировка депозита',
  appointment_deposit_refund: 'Возврат предоплаты',
};
const control = 'block w-full rounded-md border border-curai-control bg-curai-surface p-2 text-sm text-curai-ink focus:ring-2 focus:ring-curai-focus';
const cell = 'px-2 py-3 sm:px-4';
const pageSize = 50;

const dayFormatter = new Intl.DateTimeFormat('en', {
  year: 'numeric', month: '2-digit', day: '2-digit', timeZone: clinicTZ,
});

function DailyTotals({ totals }) {
  return (
    <section className="space-y-1.5 text-sm" aria-label="Итоги поступлений">
      <p className="font-medium">
        Платежей: {totals.count}. Принято за день: {money.format(totals.received_minor / 100)}
      </p>
      {totals.methods.length > 0 && (
        <ul className="flex flex-wrap gap-x-5 gap-y-1" aria-label="По способам оплаты">
          {totals.methods.map(method => (
            <li key={method.id}>{method.name}: <strong>{money.format(method.received_minor / 100)}</strong></li>
          ))}
        </ul>
      )}
      {typeof totals.clinic_received_minor === 'number' && (
        <p>По всей клинике: <strong>{money.format(totals.clinic_received_minor / 100)}</strong></p>
      )}
      {totals.refunded_minor > 0 && (
        <div className="space-y-1">
          <p>Возвращено за день: <strong>{money.format(totals.refunded_minor / 100)}</strong></p>
          <ul className="flex flex-wrap gap-x-5">{totals.refund_methods?.map(method => <li key={method.id}>{method.name}: {money.format(method.refunded_minor / 100)}</li>)}</ul>
        </div>
      )}
      {totals.excluded.length > 0 && (
        <p className="text-xs text-curai-muted">
          Корректировки депозита и старые зачёты без даты приёма денег в поступления не входят.
        </p>
      )}
    </section>
  );
}

function DailyPricePositions({ positions }) {
  if (!positions) return null;
  return (
    <details className="rounded-md border border-curai-border bg-curai-surface p-3 text-sm" open>
      <summary className="cursor-pointer font-medium">По позициям прайса</summary>
      {positions.length ? (
        <table className="mt-2 w-full text-left">
          <thead className="bg-curai-subtle">
            <tr>
              <th scope="col" className={cell}>Позиция</th>
              <th scope="col" className={cell + ' text-right'}>Платежей</th>
              <th scope="col" className={cell + ' text-right'}>Принято</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-curai-border">
            {positions.map(position => (
              <tr key={position.id}>
                <td className={cell}>{position.name}</td>
                <td className={cell + ' text-right'}>{position.count}</td>
                <td className={cell + ' whitespace-nowrap text-right'}>{money.format(position.received_minor / 100)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="mt-2 text-curai-muted">Нет поступлений по выбранным фильтрам.</p>}
    </details>
  );
}

export default function ServicePaymentOperations({ scope }) {
  const current = Object.fromEntries(dayFormatter.formatToParts(new Date()).map(part => [part.type, part.value]));
  const today = [current.year, current.month, current.day].join('-');
  const dayId = useId();
  const [day, setDay] = useState('');
  const dailyMode = Boolean(day);
  const [year, setYear] = useState(current.year);
  const [month, setMonth] = useState(String(Number(current.month)));
  const [paymentMethod, setPaymentMethod] = useState('');
  const [employee, setEmployee] = useState('');
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [response, setResponse] = useState(null);
  const [lookups, setLookups] = useState({ methods: [], employees: [] });

  const params = new URLSearchParams({ page, page_size: pageSize });
  if (dailyMode) {
    if (day) params.set('day', day);
  } else {
    params.set('year', year);
    if (month) params.set('month', month);
  }
  if (paymentMethod) params.set('payment_method', paymentMethod);
  if (scope === 'all' && employee) params.set('employee_id', employee);
  const query = params.toString();
  const requestKey = query + '#' + reload;

  useEffect(() => {
    const abort = new AbortController();
    async function fetchOperations() {
      try {
        const result = await fetch(API_BASE_URL + '/reports/services-report/operations?' + query, {
          cache: 'no-store',
          headers: { Authorization: 'Bearer ' + localStorage.getItem('token') },
          signal: abort.signal,
        });
        const payload = await result.json();
        if (!result.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Не удалось загрузить оплаты');
        if (abort.signal.aborted) return;
        setLookups(previous => {
          const employees = payload.employees;
          // A former employee may only be in the directory for periods with recorded payments.
          const selected = employee && payload.scope === 'all' &&
            !employees.some(person => person.id === employee) &&
            previous.employees.find(person => person.id === employee);
          return { methods: payload.payment_methods, employees: selected ? [...employees, selected] : employees };
        });
        setResponse({ requestKey, data: payload });
      } catch (error) {
        if (!abort.signal.aborted) setResponse({ requestKey, error: error.message });
      }
    }
    fetchOperations();
    return () => abort.abort();
  }, [query, requestKey, employee]);

  const currentResponse = response?.requestKey === requestKey ? response : null;
  const data = currentResponse?.data;
  const all = data?.scope === 'all' && scope === 'all';
  const change = (setValue, resetOptions = false) => event => {
    setValue(event.target.value);
    setPage(1);
    if (resetOptions) {
      setDay('');
      setPaymentMethod('');
    }
  };

  const selectDay = value => {
    setDay(value);
    if (value) {
      setYear(value.slice(0, 4));
      setMonth(String(Number(value.slice(5, 7))));
    }
    setPage(1);
    setPaymentMethod('');
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 rounded-md border border-curai-border bg-curai-surface p-4">
        <label className="min-w-[100px] text-sm">Год
          <select className={control} value={year} onChange={change(setYear, true)}>
            {Array.from({ length: 6 }, (_, index) => Number(current.year) - index).map(value => (
              <option key={value} value={value}>{value}</option>
            ))}
          </select>
        </label>
        <label className="min-w-[130px] text-sm">Месяц
          <select className={control} value={month} onChange={change(setMonth, true)}>
            <option value="">Весь год</option>
            {months.map((value, index) => <option key={value} value={index + 1}>{value}</option>)}
          </select>
        </label>
        <div className="min-w-[165px] text-sm">
          <div className="flex items-baseline justify-between gap-2">
            <label htmlFor={dayId}>Дата</label>
            <button type="button" className="text-xs text-curai-blue hover:underline"
              onClick={() => selectDay(day ? '' : today)}>
              {day ? 'Убрать день' : 'Сегодня'}
            </button>
          </div>
          <input id={dayId} type="date" className={control} value={day} max={today} min="1970-01-01"
            onChange={event => selectDay(event.target.value)} />
        </div>
        <label className="min-w-[180px] text-sm">Способ оплаты
          <select className={control} value={paymentMethod} onChange={change(setPaymentMethod)}>
            <option value="">Все способы</option>
            {lookups.methods.map(method => <option key={method.id} value={method.id}>{method.name}</option>)}
          </select>
        </label>
        {scope === 'all' && (
          <label className="min-w-[165px] text-sm">Кто провёл оплату
            <select className={control} value={employee} onChange={change(setEmployee)}>
              <option value="">Все сотрудники</option>
              {lookups.employees.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}
            </select>
          </label>
        )}
        <button type="button" className="rounded-md bg-curai-blue px-4 py-2 text-sm font-medium text-white"
          onClick={() => setReload(value => value + 1)}>Обновить</button>
      </div>

      <p className="text-sm text-curai-muted">
        {scope === 'all' ? 'Операции клиники.' : 'Только операции, проведённые под вашим логином.'}{' '}
        Период по дате платежа. Зачёт уже внесённого депозита не считается повторной оплатой.
      </p>
      {!currentResponse && <p role="status" className="py-4">Загрузка операций…</p>}
      {currentResponse?.error && <p role="alert" className="text-curai-negative">{currentResponse.error}</p>}
      {data && (
        <>
          {dailyMode && data.daily ? <DailyTotals totals={data.daily} /> : (
            <p className="font-medium">
              Операций: {data.count}. Сумма за выбранный период: {money.format(data.total)}
            </p>
          )}
          {dailyMode && data.daily && <DailyPricePositions positions={data.daily.price_positions} />}
          <div className="overflow-x-auto rounded-md border border-curai-border bg-curai-surface">
            <table className="w-full text-left text-sm">
              <thead className="bg-curai-subtle">
                <tr>
                  <th scope="col" className={cell}>Дата</th>
                  <th scope="col" className={cell}>Операция</th>
                  {all && <th scope="col" className={cell + ' hidden sm:table-cell'}>Сотрудник</th>}
                  <th scope="col" className={cell}>Способ оплаты</th>
                  <th scope="col" className={cell + ' text-right'}>Сумма</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-curai-border">
                {data.items.length ? data.items.map((item, index) => (
                  <tr key={index}>
                    <td className={cell + ' whitespace-nowrap'}>
                      <span>{dateLabel.format(new Date(item.occurred_at))}</span>{' '}
                      <span className="block text-curai-muted sm:inline">{timeLabel.format(new Date(item.occurred_at))}</span>
                    </td>
                    <td className={cell}>
                      <div>{paymentKinds[item.kind] || 'Оплата'}</div>
                      {item.service_name && <div className="text-curai-muted">{item.service_name}</div>}
                      {all && <div className="mt-1 text-xs text-curai-muted sm:hidden">{item.employee}</div>}
                    </td>
                    {all && <td className={cell + ' hidden sm:table-cell'}>{item.employee}</td>}
                    <td className={cell}>{item.payment_method}</td>
                    <td className={cell + ' whitespace-nowrap text-right'}>{money.format(item.amount)}</td>
                  </tr>
                )) : <tr><td className={cell} colSpan={all ? 5 : 4}>Нет операций по выбранным фильтрам.</td></tr>}
              </tbody>
            </table>
          </div>
          {(page > 1 || data.count > pageSize) && (
            <nav aria-label="Страницы операций" className="flex flex-wrap items-center gap-3 text-sm">
              <button type="button" disabled={page === 1} onClick={() => setPage(p => p - 1)}>Назад</button>
              <span>Страница {page} из {Math.max(1, Math.ceil(data.count / pageSize))}</span>
              <button type="button" disabled={page * pageSize >= data.count} onClick={() => setPage(p => p + 1)}>Дальше</button>
            </nav>
          )}
          <p className="text-xs text-curai-muted">
            Старые суммы без записи о платеже в список не входят. Если способ не был сохранён, указан «Не указан».
          </p>
        </>
      )}
    </div>
  );
}
