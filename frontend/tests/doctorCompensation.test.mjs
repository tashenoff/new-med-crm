import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import React, { act } from 'react';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const bootstrap = new JSDOM('<html><body></body></html>');
globalThis.window = bootstrap.window;
globalThis.document = bootstrap.window.document;
const { createRoot } = await import('react-dom/client');
delete globalThis.window;
delete globalThis.document;
bootstrap.window.close();

async function compile(path, page = false) {
  const compiled = await build({
    entryPoints: [fileURLToPath(new URL(path, import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'cjs',
    external: ['react', 'react-dom'], loader: { '.js': 'jsx' },
    define: { 'import.meta.env': '{}' },
    plugins: page ? [{ name: 'doctor-page-fixture', setup(builder) {
      builder.onResolve({ filter: /\/(useDoctors|useGlobalRefresh|ModalContext|DoctorsView|DoctorCashbackWidget)$/ }, args => ({ path: args.path, namespace: 'fixture' }));
      builder.onLoad({ filter: /.*/, namespace: 'fixture' }, args => ({ contents:
        args.path.endsWith('/useDoctors') ? 'export const useDoctors = () => globalThis.doctorFixture.hook;'
          : args.path.endsWith('/useGlobalRefresh') ? 'export const useGlobalRefresh = () => ({ refreshTriggers: {}, refreshDoctors() {} });'
          : args.path.endsWith('/ModalContext') ? 'export const useModal = () => globalThis.doctorFixture.modals;'
          : args.path.endsWith('/DoctorsView') ? 'export default props => { globalThis.doctorFixture.view = props; return null; };'
          : 'export default () => null;'
      }));
    } }] : []
  });
  const loaded = { exports: {} };
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), loaded, loaded.exports);
  return loaded.exports.default;
}

const DoctorModal = await compile('../src/components/modals/DoctorModal.js');
const DoctorsPage = await compile('../src/pages/DoctorsPage.jsx', true);
const SalariesView = await compile('../src/components/finance/salaries/SalariesView.js');

test('monthly type reuses the KZT input, has no example default, saves and reopens', async context => {
  const ui = await modal(context, null, { full_name: 'Synthetic monthly', consultation_compensation_mode: 'none' });
  const kind = ui.container.querySelector('[name="payment_type"]');
  assert.equal(kind.options.length, 4);
  await ui.change(kind, 'monthly');
  const amount = ui.container.querySelector('[name="payment_value"]');
  assert.equal(amount.value, '');
  assert.equal(amount.required, true);
  assert.equal(ui.container.querySelectorAll('[name="payment_value"]').length, 1);
  assert.equal(ui.container.querySelector('[name="consultation_payment_value"]'), null);
  await ui.submit();
  assert.equal(ui.saved.length, 0);
  await ui.change(amount, '120000');
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  const saved = ui.saved[0];
  assert.equal(saved.payment_type, 'monthly');
  assert.equal(saved.payment_value, 120000);
  assert.equal(saved.currency, 'KZT');
  assert.equal(saved.payment_mode, 'general');
  const reopened = await modal(context, { ...saved, id: 'synthetic-monthly' });
  assert.equal(reopened.container.querySelector('[name="payment_value"]').value, '120000');
  await reopened.change(reopened.container.querySelector('[name="payment_value"]'), '135000.5');
  await reopened.submit();
  assert.equal(reopened.saved[0].payment_value, 135000.5);
});

test('monthly salary UI shows the amount at zero patients and keeps existing columns', async context => {
  const ui = await mount(context, SalariesView, { user: { role: 'super_admin', permissions: [] } }, {
    salary_data: [{ doctor_id: 'monthly', doctor_name: 'Synthetic monthly', payment_type: 'monthly',
      payment_value: 120000, currency: 'KZT', total_appointments: 0, completed_appointments: 0,
      total_revenue: 0, calculated_salary: 120000, revenue_complete: true }],
    summary: { total_doctors: 1, total_revenue: 0, total_salary: 120000 }, compensation_complete: true
  });
  assert.match(ui.container.textContent, /Ежемесячная оплата/);
  assert.match(ui.container.textContent, /120\s*000 KZT в месяц/);
  assert.match(ui.container.textContent, /История изменения оклада не хранится/);
  assert.equal(ui.container.querySelectorAll('tbody tr').length, 1);
  assert.equal(ui.container.querySelectorAll('tbody td').length, 9);
});

test('cross-month report retains existing salary rows, monthly rate, and visibly qualified subtotal', async context => {
  const ui = await mount(context, SalariesView, {}, {
    salary_data: [
      { doctor_id: 'monthly', doctor_name: 'Synthetic monthly', payment_type: 'monthly', payment_value: 120000,
        currency: 'KZT', calculated_salary: null, monthly_salary: 120000 },
      { doctor_id: 'percentage', doctor_name: 'Existing percentage', payment_type: 'percentage', payment_value: 25,
        currency: 'KZT', calculated_salary: 3500 }
    ],
    summary: { total_doctors: 2, total_revenue: 14000, total_salary: 3500, salary_total_complete: false },
    compensation_complete: true, accounting_blockers: []
  });
  assert.equal(ui.container.querySelectorAll('tbody tr').length, 2);
  assert.match(ui.container.textContent, /120\s*000 KZT в месяц/);
  assert.match(ui.container.textContent, /За период не рассчитана/);
  assert.match(ui.container.textContent, /Зарплата по рассчитанным схемам/);
  assert.match(ui.container.textContent, /3\s*500 KZT/);
  assert.match(ui.container.textContent, /не включены в итог/);
  assert.match(ui.container.textContent, /изменение суммы меняет и отображение прошлых месяцев/);
  assert.equal(ui.container.querySelector('[role="alert"]'), null);
  const date = ui.container.querySelector('input[type="date"]');
  await ui.change(date, '2026-09-01');
  assert.equal(date.value, '2026-09-01');
  assert.equal(ui.container.querySelectorAll('tbody tr').length, 2);
});
const doctor = {
  id: 'a', full_name: 'Doctor A', specialty: 'Therapy', specialties: ['Therapy'],
  payment_mode: 'individual', payment_type: 'hybrid', payment_value: 2500,
  hybrid_fixed_amount: 2500, hybrid_percentage_value: 0, currency: 'KZT', consultation_compensation_mode: 'separate',
  consultation_payment_type: 'hybrid', consultation_payment_value: 1500,
  consultation_hybrid_fixed_amount: 1500, consultation_currency: 'KZT', consultation_hybrid_percentage_value: 0,
  services: [{ service_id: 'service', commission_type: 'fixed', commission_value: 800, commission_currency: 'KZT' }]
};
const cleanups = new WeakMap();

async function mount(context, Component, props = {}, response) {
  const dom = new JSDOM('<html><body><div id="root"></div></body></html>', { url: 'http://localhost' });
  const globals = {
    window: dom.window, document: dom.window.document, localStorage: dom.window.localStorage,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true,
    alert: () => {},
    fetch: async url => typeof response === 'function' ? response(url) : ({ ok: true, json: async () => response ?? (String(url).includes('specialties')
      ? [{ id: 'specialty', name: 'Therapy' }]
      : [{ id: 'service', name: 'Service', category: 'Therapy', price: 10000 }]) })
  };
  const descriptors = Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
  for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  const container = dom.window.document.getElementById('root');
  const root = createRoot(container);
  if (!cleanups.has(context)) {
    cleanups.set(context, []);
    context.after(async () => {
      for (const cleanup of cleanups.get(context).reverse()) await cleanup();
      delete globalThis.doctorFixture;
    });
  }
  cleanups.get(context).push(async () => {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [key, descriptor] of descriptors) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  });
  const render = async nextProps => { await act(async () => root.render(React.createElement(Component, nextProps))); };
  await render(props);
  const change = async (element, value) => {
    assert.ok(element, 'control exists');
    await act(async () => {
      const prototype = element.tagName === 'SELECT' ? dom.window.HTMLSelectElement.prototype : dom.window.HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, 'value').set.call(element, value);
      element.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      element.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    });
  };
  return { container: dom.window.document.body, render, change, submit: async () => {
    await act(async () => dom.window.document.querySelector('form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true })));
  } };
}

async function modal(context, editingItem = null, initial = {}, response) {
  const saved = [];
  function Harness({ editingItem }) {
    const [form, setForm] = React.useState(initial);
    return React.createElement(DoctorModal, {
      show: true, user: {permissions: ['payroll_view']}, editingItem, doctorForm: form,
      setDoctorForm: value => { assert.equal(typeof value, 'object', 'ModalContext requires plain objects'); setForm(value); },
      onClose() {}, onSave: (event, payload) => { event.preventDefault(); saved.push(payload); }
    });
  }
  return { ...await mount(context, Harness, { editingItem }, response), saved };
}

for (const editing of [false, true]) {
  test(`doctor phone ${editing ? 'edit' : 'create'} normalizes local input in the field and saved payload`, async context => {
    const ui = await modal(context, editing ? doctor : null, { consultation_compensation_mode: 'none' });
    const phone = ui.container.querySelector('input[type="tel"]');
    await ui.change(phone, '8 (701) 234-56-78');
    assert.equal(phone.value, '+77012345678');
    assert.equal([...ui.container.querySelectorAll('span')].some(span => span.textContent.trim() === '+7'), false, 'no separate country prefix');
    await ui.submit();
    assert.equal(ui.saved.length, 1);
    assert.equal(ui.saved[0].phone, '+77012345678');
    assert.deepEqual(ui.saved[0].editingItem, editing ? doctor : null);
  });
}

test('doctor phone loads legacy ten-digit numbers and saves them untouched with +7', async context => {
  for (const [phone, expected] of [
    ['7012345678', '+77012345678'],
    ['8012345678', '+78012345678'],
    ['(701) 234-56-78', '+77012345678']
  ]) {
    const original = { ...doctor, phone };
    const snapshot = structuredClone(original);
    const ui = await modal(context, original);
    assert.equal(ui.container.querySelector('input[type="tel"]').value, expected);
    assert.deepEqual(original, snapshot, 'opening the modal does not mutate the server record');
    assert.equal(ui.saved.length, 0, 'opening the modal does not save');
    await ui.submit();
    assert.equal(ui.saved.length, 1);
    assert.equal(ui.saved[0].phone, expected);
    assert.deepEqual(original, snapshot, 'saving does not mutate the source object');
  }
});

for (const editing of [false, true]) {
  test(`doctor phone ${editing ? 'edit' : 'create'} preserves an explicit international +8 input in full`, async context => {
    const ui = await modal(context, editing ? doctor : null, { consultation_compensation_mode: 'none' });
    const phone = ui.container.querySelector('input[type="tel"]');
    await ui.change(phone, '+86 (138) 0013-8000');
    assert.equal(phone.value, '+8613800138000');
    await ui.submit();
    assert.equal(ui.saved.length, 1);
    assert.equal(ui.saved[0].phone, '+8613800138000');
  });
}

test('doctor phone preserves a stored explicit international +8 number on untouched submit', async context => {
  const ui = await modal(context, { ...doctor, phone: '+86 (138) 0013-8000' });
  assert.equal(ui.container.querySelector('input[type="tel"]').value, '+8613800138000');
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  assert.equal(ui.saved[0].phone, '+8613800138000');
});

const salaryReport = {
  salary_data: [{ ...doctor, doctor_id: 'a', doctor_name: 'Current salary doctor', total_revenue: 987654, calculated_salary: 123456 }],
  summary: { total_doctors: 1, total_revenue: 987654, total_salary: 123456 },
  compensation_complete: true, accounting_blockers: []
};
const salaryBlockers = [
  { detail: 'Не настроена комиссия услуги', doctor_name: 'Заблокированный врач', doctor_id: 'doctor-blocked', source: 'treatment_plan', service_id: 'service-blocked', plan_id: 'plan-blocked', appointment_id: 'appointment-blocked' },
  { message: 'Не указана оплата консультации', context: { doctor_id: 'doctor-second', source_id: 'source-second' } }
];

async function salarySequence(context, responses) {
  const ui = await mount(context, SalariesView, {}, () => {
    assert.ok(responses.length, 'expected salary request');
    const response = responses.shift();
    if (response instanceof Error) throw response;
    return response;
  });
  return { ...ui, retry: async () => {
    const button = ui.container.querySelector('button');
    assert.equal(button.disabled, false);
    await act(async () => button.click());
  } };
}

const salaryResponse = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

function assertSalaryCleared(ui) {
  assert.doesNotMatch(ui.container.textContent, /Current salary doctor/);
  assert.equal(ui.container.querySelector('tbody'), null);
  assert.doesNotMatch(ui.container.textContent, /Всего врачей|Общая зарплата|123\s*456|987\s*654/);
  assert.ok(ui.container.querySelector('[role="alert"]'), 'visible Russian error');
  assert.match(ui.container.querySelector('[role="alert"]').textContent, /расч[её]т|отч[её]т|загруз/i);
}

test('salary report success then 409 clears stale rows/totals, shows every blocker and recovers on retry', async context => {
  const ui = await salarySequence(context, [salaryResponse(salaryReport), salaryResponse({ detail: { accounting_blockers: salaryBlockers }, compensation_complete: false }, 409), salaryResponse(salaryReport)]);
  assert.match(ui.container.textContent, /Current salary doctor/);
  await ui.retry();
  assertSalaryCleared(ui);
  for (const value of ['Не настроена комиссия услуги', 'Заблокированный врач', 'doctor-blocked', 'treatment_plan', 'service-blocked', 'plan-blocked', 'appointment-blocked', 'Не указана оплата консультации', 'doctor-second', 'source-second']) assert.ok(ui.container.textContent.includes(value), value);
  await ui.retry();
  assert.match(ui.container.textContent, /Current salary doctor/);
  assert.ok(ui.container.textContent.includes('123\u00a0456'));
  assert.equal(ui.container.querySelector('[role="alert"]'), null);
  assert.doesNotMatch(ui.container.textContent, /doctor-blocked/);
});

for (const [label, response, explanation] of [
  ['ordinary HTTP error', salaryResponse({ detail: 'Сервис временно недоступен' }, 503), /503.*Сервис временно недоступен/s],
  ['structured 422 validation', salaryResponse({ detail: [{ loc: ['query', 'date_from'], msg: 'Некорректная дата', type: 'date_parsing' }] }, 422), /422.*query.*date_from.*Некорректная дата/s],
  ['malformed JSON', { ok: true, status: 200, json: async () => { throw new SyntaxError('Unexpected token'); } }, /некорректн.*JSON/i],
  ['malformed 409 JSON', { ok: false, status: 409, json: async () => { throw new SyntaxError('Unexpected token'); } }, /409.*JSON/s],
  ['invalid response shape', salaryResponse({ salary_data: {}, summary: {} }), /некорректн/i],
  ['missing summary', salaryResponse({ salary_data: [] }), /некорректн/i],
  ['network error', new Error('Network unavailable'), /Не удалось загрузить/i]
]) {
  test(`salary report ${label} clears stale data with readable explanation and permits retry`, async context => {
    const ui = await salarySequence(context, [salaryResponse(salaryReport), response, salaryResponse(salaryReport)]);
    await ui.retry();
    assertSalaryCleared(ui);
    assert.match(ui.container.querySelector('[role="alert"]').textContent, explanation);
    assert.doesNotMatch(ui.container.textContent, /\[object Object\]/);
    await ui.retry();
    assert.match(ui.container.textContent, /Current salary doctor/);
    assert.equal(ui.container.querySelector('[role="alert"]'), null);
  });
}

test('salary report success displays additive incomplete compensation and accounting blockers', async context => {
  const ui = await salarySequence(context, [salaryResponse({ ...salaryReport, compensation_complete: false, accounting_blockers: salaryBlockers })]);
  assert.match(ui.container.textContent, /Current salary doctor/);
  assert.match(ui.container.querySelector('[role="alert"]')?.textContent ?? '', /неполн|не заверш/i);
  for (const blocker of salaryBlockers) assert.ok(ui.container.textContent.includes(blocker.detail ?? blocker.message));
});

test('new doctor requires an explicit consultation mode and offers none/inherit/separate', async context => {
  const ui = await modal(context);
  const select = ui.container.querySelector('[name="consultation_compensation_mode"]');
  assert.ok(select);
  assert.equal(select.required, true);
  assert.equal(select.value, '');
  assert.deepEqual([...select.options].filter(option => option.value).map(option => option.value), ['none', 'inherit', 'separate']);
  await ui.submit();
  assert.equal(ui.saved.length, 0);
  for (const mode of ['none', 'inherit', 'separate']) {
    await ui.change(select, mode);
    assert.equal(Boolean(ui.container.querySelector('[name="consultation_payment_type"]')), mode === 'separate');
    await ui.submit();
    assert.equal(ui.saved.at(-1).consultation_compensation_mode, mode);
  }
});

test('edit round-trips individual commissions and fixed-only main/consultation hybrid fields', async context => {
  const ui = await modal(context, doctor);
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  for (const field of ['payment_mode', 'payment_type', 'payment_value', 'hybrid_percentage_value', 'consultation_compensation_mode', 'consultation_payment_type', 'consultation_payment_value', 'consultation_hybrid_percentage_value', 'services']) {
    assert.deepEqual(ui.saved[0][field], doctor[field], field);
  }
  assert.ok(ui.container.querySelector('[name="payment_type"]'), 'main scheme remains editable in individual mode for consultation inheritance');
});

test('hybrid missing inactive state defaults to zero without blocking individual or general save', async context => {
  for (const payment_mode of ['general', 'individual']) {
    const ui = await modal(context, { ...doctor, payment_mode, hybrid_percentage_value: undefined, consultation_compensation_mode: 'none', services: [] });
    await ui.submit();
    assert.equal(ui.saved.length, 1);
    assert.equal(ui.saved[0].hybrid_percentage_value, 0);
  }
});

test('sequential edit A to empty B resets selected services, commissions and both modes', async context => {
  const ui = await modal(context, doctor);
  await ui.render({ editingItem: { id: 'b', full_name: 'Doctor B', services: [], payment_mode: 'general', payment_type: 'fixed', payment_value: 0, consultation_compensation_mode: 'none' } });
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  assert.deepEqual(ui.saved[0].services, []);
  assert.equal(ui.saved[0].payment_mode, 'general');
  assert.equal(ui.saved[0].consultation_compensation_mode, 'none');
  assert.equal(ui.container.querySelector('[name="consultation_payment_type"]'), null);
});

test('fixed controls are KZT only and describe per-completed-occurrence pay', async context => {
  const ui = await modal(context, doctor);
  assert.equal(ui.container.querySelectorAll('option[value="USD"], option[value="EUR"], option[value="RUB"]').length, 0);
  assert.match(ui.container.textContent, /KZT/);
  assert.match(ui.container.textContent, /заверш[её]н/);
  assert.doesNotMatch(ui.container.textContent, /за период работы/);
});

test('legacy foreign currency is not silently relabeled or submitted as KZT', async context => {
  const ui = await modal(context, { ...doctor, currency: 'USD' });
  assert.match(ui.container.textContent, /USD/);
  await ui.submit();
  assert.equal(ui.saved.length, 0);
  assert.match(ui.container.textContent, /KZT/);
});

for (const [field, value] of [['payment_value', -1], ['hybrid_percentage_value', 101], ['consultation_payment_value', -1], ['consultation_hybrid_percentage_value', 101]]) {
  test(`rejects invalid ${field} bounds`, async context => {
    const ui = await modal(context, { ...doctor, payment_mode: 'general', [field]: value });
    await ui.submit();
    assert.equal(ui.saved.length, 0);
    assert.ok(ui.container.querySelector('[role="alert"]'));
  });
}

test('rejects main, consultation and individual percentages over 100', async context => {
  for (const record of [
    { ...doctor, payment_mode: 'general', payment_type: 'percentage', payment_value: 101 },
    { ...doctor, consultation_payment_type: 'percentage', consultation_payment_value: 101 },
    { ...doctor, services: [{ service_id: 'service', commission_type: 'percentage', commission_value: 101 }] },
    { ...doctor, services: [{ service_id: 'service', commission_type: 'fixed', commission_value: -1 }] }
  ]) {
    const ui = await modal(context, record);
    await ui.submit();
    assert.equal(ui.saved.length, 0);
  }
});

for (const editing of [false, true]) {
  test(`DoctorsPage ${editing ? 'edit' : 'create'} path preserves the shared compensation payload`, async context => {
    const calls = [];
    globalThis.doctorFixture = {
      hook: { doctors: [], fetchDoctors: async () => {}, createDoctor: async data => { calls.push(data); return { success: true }; }, updateDoctor: async (id, data) => { calls.push({ id, ...data }); return { success: true }; } },
      modals: { openModal: (id, props) => { globalThis.doctorFixture.opened = props; }, closeModal() {}, updateModalProps() {}, getModalProps() {} }
    };
    await mount(context, DoctorsPage, { user: { role: 'admin', permissions: ['payroll_view'] } });
    await act(async () => editing ? globalThis.doctorFixture.view.onEditDoctor(doctor) : globalThis.doctorFixture.view.onAddDoctor());
    const opened = globalThis.doctorFixture.opened;
    if (editing) assert.equal(opened.doctorForm.consultation_payment_value, 1500);
    else assert.equal(opened.doctorForm.consultation_compensation_mode, '');
    await act(async () => opened.onSave({ preventDefault() {} }, { ...doctor, editingItem: editing ? doctor : null }));
    assert.equal(calls.length, 1);
    for (const field of ['payment_type', 'payment_mode', 'hybrid_percentage_value', 'consultation_compensation_mode', 'consultation_payment_type', 'consultation_payment_value', 'consultation_hybrid_percentage_value', 'services']) assert.deepEqual(calls[0][field], doctor[field], field);
    const { buildDoctorPayload } = await import('../src/utils/doctorCompensation.js');
    const expected = buildDoctorPayload(doctor);
    assert.deepEqual(calls[0], editing ? { id: doctor.id, ...expected } : expected);
    for (const field of ['hybrid_fixed_amount', 'consultation_hybrid_fixed_amount', 'consultation_currency']) {
      assert.equal(calls[0][field], doctor[field], field);
    }
    if (editing) assert.equal(calls[0].id, doctor.id);
  });
}

test('salary report labels hybrid as fixed KZT per occurrence plus percent, not percentage-only', async context => {
  const ui = await mount(context, SalariesView, {}, {
    salary_data: [{ ...doctor, doctor_id: 'a', doctor_name: 'Doctor A', total_revenue: 10000, calculated_salary: 4000 }], summary: {}
  });
  assert.match(ui.container.textContent, /Гибрид/);
  assert.match(ui.container.textContent, /2\s?500.*KZT.*0%/);
  assert.match(ui.container.textContent, /заверш[её]н/);
  assert.doesNotMatch(ui.container.textContent, /2500%/);
});


test('inactive general and separate schemes do not block individual commissions with consultation none', async context => {
  const ui = await modal(context, { ...doctor, consultation_compensation_mode: 'none', hybrid_percentage_value: 150, consultation_payment_value: -1 });
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  assert.equal(ui.saved[0].hybrid_percentage_value, 0);
  assert.equal(ui.saved[0].consultation_payment_value, 0);
});

test('create edits main and separate consultation hybrid controls into numeric payloads', async context => {
  const ui = await modal(context);
  await ui.change(ui.container.querySelector('[name="payment_type"]'), 'hybrid');
  await ui.change(ui.container.querySelector('[name="payment_value"]'), '2300.75');
  await ui.change(ui.container.querySelector('[name="hybrid_percentage_value"]'), '0');
  await ui.change(ui.container.querySelector('[name="consultation_compensation_mode"]'), 'separate');
  await ui.change(ui.container.querySelector('[name="consultation_payment_type"]'), 'hybrid');
  await ui.change(ui.container.querySelector('[name="consultation_payment_value"]'), '0');
  await ui.change(ui.container.querySelector('[name="consultation_hybrid_percentage_value"]'), '12.5');
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  assert.equal(ui.saved[0].payment_type, 'hybrid');
  assert.equal(ui.saved[0].payment_value, 2300.75);
  assert.equal(ui.saved[0].hybrid_percentage_value, 0);
  assert.equal(ui.saved[0].consultation_payment_type, 'hybrid');
  assert.equal(ui.saved[0].consultation_payment_value, 0);
  assert.equal(ui.saved[0].consultation_hybrid_percentage_value, 12.5);
});

test('consultation inheritance activates the main scheme in individual plan mode', async context => {
  const ui = await modal(context, { ...doctor, consultation_compensation_mode: 'none' });
  assert.equal(ui.container.querySelector('fieldset').disabled, true);
  await ui.change(ui.container.querySelector('[name="consultation_compensation_mode"]'), 'inherit');
  assert.equal(ui.container.querySelector('fieldset').disabled, false);
  await ui.change(ui.container.querySelector('[name="hybrid_percentage_value"]'), '101');
  await ui.submit();
  assert.equal(ui.saved.length, 0);
  await ui.change(ui.container.querySelector('[name="hybrid_percentage_value"]'), '100');
  await ui.submit();
  assert.equal(ui.saved[0].hybrid_percentage_value, 100);
  assert.deepEqual(ui.saved[0].services, doctor.services);
});

test('legacy foreign-currency individual commissions remain visible and block silent conversion', async context => {
  const ui = await modal(context, { ...doctor, services: [{ ...doctor.services[0], commission_currency: 'EUR' }] });
  assert.match(ui.container.textContent, /EUR/);
  await ui.submit();
  assert.equal(ui.saved.length, 0);
});

test('edit empty individual B preserves its explicit mode without commissions from A', async context => {
  const ui = await modal(context, doctor);
  await ui.render({ editingItem: { id: 'b', full_name: 'Doctor B', services: [], payment_mode: 'individual', consultation_compensation_mode: 'inherit', payment_type: 'percentage', payment_value: 15 } });
  await ui.submit();
  assert.equal(ui.saved[0].payment_mode, 'individual');
  assert.equal(ui.saved[0].consultation_compensation_mode, 'inherit');
  assert.deepEqual(ui.saved[0].services, []);
});

test('individual plan mode can inherit a zero-fixed hybrid main scheme for consultations', async context => {
  const ui = await modal(context, { ...doctor, payment_value: 0, hybrid_percentage_value: 12.5, consultation_compensation_mode: 'inherit' });
  await ui.submit();
  assert.equal(ui.saved.length, 1);
  assert.equal(ui.saved[0].payment_value, 0);
  assert.equal(ui.saved[0].hybrid_percentage_value, 12.5);
  assert.equal(ui.saved[0].payment_mode, 'individual');
  assert.equal(ui.saved[0].consultation_compensation_mode, 'inherit');
});

test('general percentage and fixed schemes serialize zero and fractional values', async context => {
  for (const [payment_type, payment_value] of [['percentage', 0], ['percentage', 100], ['fixed', 0], ['fixed', 1250.5]]) {
    const ui = await modal(context, { ...doctor, payment_mode: 'general', payment_type, payment_value, services: [] });
    await ui.submit();
    assert.equal(ui.saved.length, 1);
    assert.equal(ui.saved[0].payment_type, payment_type);
    assert.equal(ui.saved[0].payment_value, payment_value);
    const input = ui.container.querySelector('[name="payment_value"]');
    assert.equal(input.min, '0');
    assert.equal(input.max, payment_type === 'percentage' ? '100' : '');
  }
});


test('modal and page payload retain all compensation fields on edit', async context => {
  const original = { ...doctor, hybrid_fixed_amount: 2500, consultation_hybrid_fixed_amount: 1500, consultation_currency: 'KZT' };
  const ui = await modal(context, original);
  await ui.submit();
  const { buildDoctorPayload } = await import('../src/utils/doctorCompensation.js');
  const submitted = buildDoctorPayload(ui.saved[0]);
  for (const field of ['hybrid_fixed_amount', 'consultation_hybrid_fixed_amount', 'consultation_currency']) {
    assert.equal(submitted[field], original[field], field);
  }
});


test('editing hybrid canonical amounts keeps persisted aliases consistent', async context => {
  const ui = await modal(context, { ...doctor, payment_mode: 'general', hybrid_fixed_amount: 2500, consultation_hybrid_fixed_amount: 1500 });
  await ui.change(ui.container.querySelector('[name="payment_value"]'), '2700');
  await ui.change(ui.container.querySelector('[name="consultation_payment_value"]'), '1700');
  await ui.submit();
  assert.equal(ui.saved[0].hybrid_fixed_amount, 2700);
  assert.equal(ui.saved[0].consultation_hybrid_fixed_amount, 1700);
});

test('consultation currency cannot be silently replaced on edit', async context => {
  const ui = await modal(context, { ...doctor, consultation_currency: 'USD' });
  await ui.submit();
  assert.equal(ui.saved.length, 0);
  assert.ok(ui.container.querySelector('[role="alert"]'));
});


const mixedServices = [
  { id: 'therapy-inherit', service_name: 'Therapy inherit', category: 'Therapy', price: 3000 },
  { id: 'therapy-fixed', service_name: 'Therapy fixed', category: 'Therapy', price: 3000 },
  { id: 'surgery-percent', service_name: 'Surgery percent', category: 'Surgery', price: 3000 },
  { id: 'surgery-zero', service_name: 'Surgery zero', category: 'Surgery', price: 3000 }
];
const catalogResponse = url => ({ ok: true, json: async () => String(url).includes('specialties')
  ? [{ id: 'therapy', name: 'Therapy' }, { id: 'surgery', name: 'Surgery' }] : mixedServices });
const click = async element => { assert.ok(element); await act(async () => element.click()); };
const serviceType = (ui, name) => ui.container.querySelector(`[aria-label="Комиссия ${name}"]`);
const serviceValue = (ui, name) => ui.container.querySelector(`[aria-label="Значение комиссии ${name}"]`);
const selectAll = ui => [...ui.container.querySelectorAll('label')].find(label => label.textContent.includes('Выбрать все')).querySelector('input');

test('individual services enable the main scheme only while an override is unset with consultation none', async context => {
  const ui = await modal(context, { ...doctor, consultation_compensation_mode: 'none', services: [
    { ...doctor.services[0], service_id: 'therapy-fixed', commission_value: 0 }, 'therapy-inherit'
  ] }, {}, catalogResponse);
  const mainScheme = () => ui.container.querySelector('fieldset');
  assert.equal(mainScheme().disabled, false, 'one unset service enables the main scheme alongside an explicit zero');
  await ui.change(serviceType(ui, 'Therapy inherit'), 'fixed');
  await ui.change(serviceValue(ui, 'Therapy inherit'), '0');
  assert.equal(mainScheme().disabled, true, 'all selected services now have explicit overrides, including zero');
  await ui.change(serviceValue(ui, 'Therapy inherit'), '');
  assert.equal(mainScheme().disabled, false, 'clearing an override restores inheritance');
  await click(selectAll(ui));
  assert.equal(mainScheme().disabled, true, 'no selected services need the main scheme');
  await ui.change(ui.container.querySelector('[aria-label="Режим настройки комиссий"]'), 'general');
  assert.equal(mainScheme().disabled, false, 'general mode enables the main scheme');
});

for (const editing of [false, true]) {
  test(`individual ${editing ? 'edit' : 'create'} selection inherits, overrides, clears, resets and reopens across specialties`, async context => {
    const original = { full_name: 'Mixed', specialties: ['Therapy', 'Surgery'], services: [],
      payment_mode: 'general', payment_type: 'hybrid', payment_value: 1000,
      hybrid_percentage_value: 10, consultation_compensation_mode: 'none' };
    const ui = await modal(context, editing ? { ...original, id: 'a' } : null, original, catalogResponse);
    await click(selectAll(ui));
    await ui.change(ui.container.querySelector('[aria-label="Режим настройки комиссий"]'), 'individual');
    for (const service of mixedServices) {
      assert.equal(serviceType(ui, service.service_name).value, 'inherit');
      assert.equal(serviceValue(ui, service.service_name).value, '');
    }
    assert.equal(ui.container.querySelector('[name="payment_value"]').disabled, false);
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, mixedServices.map(service => service.id));
    const inherited = ui.saved.at(-1);
    await ui.render({ editingItem: { ...inherited, id: 'reopened' } });
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, inherited.services);
    for (const [name, kind, value] of [
      ['Therapy fixed', 'fixed', '500'], ['Surgery percent', 'percentage', '20'], ['Surgery zero', 'percentage', '0']
    ]) {
      await ui.change(serviceType(ui, name), kind);
      await ui.change(serviceValue(ui, name), value);
    }
    await ui.submit();
    const mixed = ui.saved.at(-1);
    assert.deepEqual(mixed.services, ['therapy-inherit',
      { service_id: 'therapy-fixed', commission_type: 'fixed', commission_value: 500, commission_currency: 'KZT' },
      { service_id: 'surgery-percent', commission_type: 'percentage', commission_value: 20, commission_currency: 'KZT' },
      { service_id: 'surgery-zero', commission_type: 'percentage', commission_value: 0, commission_currency: 'KZT' }]);
    await ui.change(ui.container.querySelector('[aria-label="Режим настройки комиссий"]'), 'general');
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, mixedServices.map(service => service.id));
    await ui.change(ui.container.querySelector('[aria-label="Режим настройки комиссий"]'), 'individual');
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, mixed.services, 'temporary mode switch preserves explicit overrides including zero');
    await ui.render({ editingItem: { ...mixed, id: 'reopened-mixed' } });
    assert.equal(serviceValue(ui, 'Surgery zero').value, '0');
    await ui.change(serviceValue(ui, 'Surgery zero'), '');
    await ui.change(serviceType(ui, 'Therapy fixed'), 'inherit');
    await ui.submit();
    assert.equal(ui.saved.at(-1).services[1], 'therapy-fixed');
    assert.equal(ui.saved.at(-1).services[3], 'surgery-zero');
    await click(selectAll(ui));
    await click(selectAll(ui));
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, mixedServices.map(service => service.id));
    // Individual selection after switching must also inherit, with no stale commission.
    await click(selectAll(ui));
    await click([...ui.container.querySelectorAll('label')].find(label => label.textContent.includes('Therapy fixed')).querySelector('input'));
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, ['therapy-fixed']);
    await ui.render({ editingItem: { ...original, id: 'doctor-b', payment_mode: 'individual', services: ['surgery-zero'], payment_value: 700 } });
    await ui.submit();
    assert.deepEqual(ui.saved.at(-1).services, ['surgery-zero']);
    assert.equal(ui.saved.at(-1).payment_value, 700);
  });
}

test('individual partial and invalid tariffs never serialize into a zero override', async context => {
  const { buildDoctorPayload, initializeDoctorServices, serializeDoctorServices } = await import('../src/utils/doctorCompensation.js');
  const base = { ...doctor, consultation_compensation_mode: 'none' };
  for (const partial of [
    { commission_type: 'fixed' }, { commission_value: 0 }, { commission_currency: 'KZT' },
    ...['', ' ', null, NaN, Infinity, true, -1, 'abc', '1e'].map(commission_value => ({ commission_type: 'fixed', commission_value })),
    { commission_type: 'percentage', commission_value: 101 }, { commission_type: 'hybrid', commission_value: 20 }
  ]) {
    const form = { ...base, services: [{ service_id: 'service', ...partial }] };
    assert.throws(() => buildDoctorPayload(form));
    const { selected, commissions } = initializeDoctorServices(form);
    assert.throws(() => buildDoctorPayload({ ...form, services: serializeDoctorServices(selected, commissions, 'individual') }));
  }
  const ui = await modal(context, { ...base, services: ['service'] });
  await ui.change(serviceType(ui, 'service'), 'fixed');
  await ui.submit();
  assert.equal(ui.saved.length, 0, 'choosing an override requires a value');
  await ui.change(serviceValue(ui, 'service'), '0');
  await ui.submit();
  assert.equal(ui.saved[0].services[0].commission_value, 0);
  await ui.change(serviceValue(ui, 'service'), '');
  await ui.submit();
  assert.deepEqual(ui.saved[1].services, ['service']);
});

test('cross-stack modal payloads and API readback', async context => {
  const { readFile, writeFile } = await import('node:fs/promises');
  const { buildDoctorPayload } = await import('../src/utils/doctorCompensation.js');
  if (process.env.DOCTOR_CONTRACT_READBACK) {
    const documents = JSON.parse(await readFile(process.env.DOCTOR_CONTRACT_READBACK, 'utf8'));
    for (const { expected, actual } of documents) {
      const ui = await modal(context, actual);
      await ui.submit();
      const payload = buildDoctorPayload(ui.saved[0]);
      for (const [field, value] of Object.entries(expected)) assert.deepEqual(payload[field], value, field);
    }
    return;
  }
  const cases = [];
  for (const payment_mode of ['general', 'individual']) {
    for (const payment_type of ['fixed', 'percentage', 'hybrid']) {
      for (const consultation_compensation_mode of ['none', 'inherit', 'separate']) {
        for (const consultation_payment_type of ['fixed', 'percentage', 'hybrid']) {
          const original = { ...doctor, payment_mode, payment_type, payment_value: 17.5,
            hybrid_fixed_amount: payment_type === 'hybrid' ? 17.5 : 0, hybrid_percentage_value: 12.5,
            consultation_compensation_mode, consultation_payment_type, consultation_payment_value: 19.5,
            consultation_hybrid_fixed_amount: consultation_payment_type === 'hybrid' ? 19.5 : 0,
            consultation_hybrid_percentage_value: 14.5, consultation_currency: 'KZT',
            services: payment_mode === 'individual' ? doctor.services : ['service'] };
          const ui = await modal(context, null, original);
          await ui.submit();
          assert.equal(ui.saved.length, 1);
          const expectedCreated = buildDoctorPayload(original);
          assert.deepEqual(ui.saved[0], { ...expectedCreated, editingItem: null });
          const created = buildDoctorPayload(ui.saved[0]);
          assert.deepEqual(created, expectedCreated);
          const edit = await modal(context, { ...created, id: 'mock-doctor' });
          if (payment_mode === 'general' || consultation_compensation_mode === 'inherit') {
            await edit.change(edit.container.querySelector('[name="payment_value"]'), '23.75');
          }
          if (consultation_compensation_mode === 'separate') {
            await edit.change(edit.container.querySelector('[name="consultation_payment_value"]'), '31.25');
          }
          await edit.submit();
          assert.equal(edit.saved.length, 1);
          const expectedEdited = buildDoctorPayload({ ...created,
            payment_value: payment_mode === 'general' || consultation_compensation_mode === 'inherit' ? 23.75 : created.payment_value,
            consultation_payment_value: consultation_compensation_mode === 'separate' ? 31.25 : created.consultation_payment_value });
          assert.deepEqual(edit.saved[0], { ...expectedEdited, editingItem: { ...created, id: 'mock-doctor' } });
          assert.deepEqual(buildDoctorPayload(edit.saved[0]), expectedEdited);
          cases.push({ created, edited: expectedEdited });
        }
      }
    }
  }
  for (const payment_type of ['fixed', 'percentage', 'hybrid']) {
    const original = { ...doctor, payment_mode: 'individual', payment_type,
      payment_value: payment_type === 'percentage' ? 10 : 1000, hybrid_fixed_amount: 0,
      hybrid_percentage_value: 10, consultation_compensation_mode: 'none',
      specialties: ['Therapy', 'Surgery'], services: [
        'therapy-inherit', 'surgery-inherit',
        { service_id: 'service', commission_type: 'fixed', commission_value: 500, commission_currency: 'KZT' },
        { service_id: 'surgery-percent', commission_type: 'percentage', commission_value: 20, commission_currency: 'KZT' },
        { service_id: 'therapy-zero', commission_type: 'fixed', commission_value: 0, commission_currency: 'KZT' },
        { service_id: 'surgery-zero', commission_type: 'percentage', commission_value: 0, commission_currency: 'KZT' }
      ] };
    const ui = await modal(context, null, original);
    await ui.submit();
    const created = buildDoctorPayload(ui.saved[0]);
    assert.deepEqual(created, buildDoctorPayload(original));
    const edit = await modal(context, { ...created, id: 'mixed-doctor' });
    await edit.change(serviceValue(edit, 'service'), '');
    await edit.submit();
    const edited = buildDoctorPayload(edit.saved[0]);
    assert.deepEqual(edited.services, created.services.map(service => service.service_id === 'service' ? 'service' : service));
    cases.push({ created, edited });
  }
  const monthly = await modal(context, null, { full_name: 'Monthly contract', payment_type: 'monthly', payment_value: 120000, currency: 'KZT' });
  await monthly.submit();
  assert.equal(monthly.saved.length, 1);
  const monthlyCreated = buildDoctorPayload(monthly.saved[0]);
  const monthlyEdit = await modal(context, { ...monthlyCreated, id: 'monthly-contract' });
  await monthlyEdit.change(monthlyEdit.container.querySelector('[name="payment_value"]'), '135000');
  await monthlyEdit.submit();
  cases.push({ created: monthlyCreated, edited: buildDoctorPayload(monthlyEdit.saved[0]) });
  assert.equal(cases.length, 58);
  if (process.env.DOCTOR_CONTRACT_PAYLOADS) await writeFile(process.env.DOCTOR_CONTRACT_PAYLOADS, JSON.stringify(cases));
});

test('salary refresh signal reloads the mounted Finance view and exposes a new 409', async context => {
  const responses = [salaryResponse(salaryReport), salaryResponse({ detail: { message: 'New accounting conflict', accounting_blockers: salaryBlockers } }, 409)];
  const ui = await mount(context, SalariesView, { refreshVersion: 0 }, () => responses.shift());
  assert.match(ui.container.textContent, /Current salary doctor/);
  await ui.render({ refreshVersion: 1 });
  assert.equal(responses.length, 0);
  assert.doesNotMatch(ui.container.textContent, /Current salary doctor/);
  assert.match(ui.container.textContent, /409.*New accounting conflict/s);
});

test('an older salary response cannot overwrite Finance after a patient-save refresh', async context => {
  let resolveOld;
  let calls = 0;
  const ui = await mount(context, SalariesView, { refreshVersion: 0 }, () => {
    calls++;
    return calls === 1 ? new Promise(resolve => { resolveOld = resolve; }) : salaryResponse(salaryReport);
  });
  await ui.render({ refreshVersion: 1 });
  assert.match(ui.container.textContent, /Current salary doctor/);
  await act(async () => resolveOld(salaryResponse({ salary_data: [], summary: {}, compensation_complete: true })));
  assert.match(ui.container.textContent, /Current salary doctor/);
  assert.equal(calls, 2);
});

test('doctor search selects only found services and preserves selections and commissions outside search', async context => {
  const ui = await modal(context, doctor, {}, async url => ({ ok: true, json: async () => String(url).includes('specialties')
    ? [{id:'specialty',name:'Therapy'}]
    : [{id:'service',service_name:'Alpha service',category:'Therapy',price:10000}, {id:'second',service_name:'Beta service',category:'Therapy',price:5000}] }));
  await ui.change(ui.container.querySelector('[aria-label="Поиск услуг"]'), 'Beta');
  const selectAll = [...ui.container.querySelectorAll('label')].find(label => label.textContent.includes('Выбрать все найденные')).querySelector('input');
  await act(async () => selectAll.click());
  await ui.submit();
  assert.equal(ui.saved.length,1);
  assert.deepEqual(ui.saved[0].services.map(service => typeof service === 'string' ? service : service.service_id).sort(),['second','service']);
  const existing=ui.saved[0].services.find(service => service.service_id==='service');
  assert.equal(existing.commission_value,800,'search and bulk selection preserve an existing explicit commission');
});

test('doctor selected-only view and an empty search do not discard checked services', async context => {
  const ui = await modal(context, doctor);
  const selectedOnly=[...ui.container.querySelectorAll('button')].find(button => button.textContent.startsWith('Выбранные ('));
  await act(async () => selectedOnly.click());
  await ui.change(ui.container.querySelector('[aria-label="Поиск услуг"]'), 'No match');
  assert.match(ui.container.textContent,/Выбор вне поиска сохранён/);
  const selectAll=[...ui.container.querySelectorAll('label')].find(label=>label.textContent.includes('Выбрать все найденные')).querySelector('input');
  assert.equal(selectAll.disabled,true);
  await ui.submit();
  assert.deepEqual(ui.saved[0].services.map(service=>service.service_id),['service']);
  assert.equal(ui.saved[0].services[0].commission_value,800);
});

test('doctor HEX input validates a draft and saves the same valid calendar color', async context => {
  const ui = await modal(context, doctor);
  const hex=ui.container.querySelector('[aria-label="HEX цвета календаря"]');
  await ui.change(hex,'#BAD');
  assert.equal(hex.getAttribute('aria-invalid'),'true');
  assert.equal(hex.checkValidity(),false);
  assert.equal(ui.saved.length,0);
  await ui.change(hex,'#123456');
  assert.equal(hex.checkValidity(),true);
  await ui.submit();
  assert.equal(ui.saved[0].calendar_color,'#123456');
});

test('explicit incomplete preview displays only confirmed salary and labels blocked doctors', async context => {
  const blocked = { ...doctor, doctor_id: 'blocked', doctor_name: 'Blocked synthetic doctor',
    compensation_complete: false, calculated_salary: null, total_revenue: null,
    appointments_revenue: null, treatment_plans_revenue: null,
    accounting_blockers: [{ code: 'consultation_mode_unavailable' }] };
  const complete = { ...doctor, doctor_id: 'ok', doctor_name: 'Confirmed synthetic doctor',
    compensation_complete: true, calculated_salary: 123456, total_revenue: 987654 };
  const ui = await salarySequence(context, [salaryResponse({
    preview_only: true, compensation_complete: false, accounting_blockers: blocked.accounting_blockers,
    salary_data: [blocked, complete],
    summary: { total_doctors: 2, total_salary: null, total_revenue: null, confirmed_salary: 123456,
      salary_total_complete: false }
  })]);
  assert.match(ui.container.textContent, /Blocked synthetic doctor/);
  assert.match(ui.container.textContent, /Confirmed synthetic doctor/);
  assert.ok(ui.container.textContent.includes('123\u00a0456'));
  assert.ok(ui.container.querySelector('[role="alert"]'));
  assert.doesNotMatch(ui.container.textContent, /consultation_mode_unavailable/);
  const rows = [...ui.container.querySelectorAll('tbody tr')];
  assert.doesNotMatch(rows[0].lastElementChild.textContent, /0 KZT|123/);
  assert.match(rows[1].lastElementChild.textContent, /123/);
});
