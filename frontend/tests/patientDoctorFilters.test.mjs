import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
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

// Real patient page, usePatients request hook and list. External API and unrelated
// modal plumbing are fixtures only; this test never opens a production connection.
const compiled = await build({
  stdin: {
    contents: "export { default as Page } from './src/pages/PatientsPage.jsx';",
    resolveDir: fileURLToPath(new URL('..', import.meta.url)), loader: 'jsx',
  },
  bundle: true, write: false, platform: 'node', format: 'cjs',
  external: ['react', 'react-dom', 'react-dom/client'], loader: { '.js': 'jsx' },
  define: { 'import.meta.env': '{"VITE_BACKEND_URL":"https://crm.test"}' },
  plugins: [{ name: 'patient-boundaries', setup(builder) {
    builder.onResolve({ filter: /^axios$|\/(useGlobalRefresh|ModalContext|PatientBonusWidget)$/ }, args => ({
      path: args.path, namespace: 'patient-boundaries'
    }));
    builder.onLoad({ filter: /.*/, namespace: 'patient-boundaries' }, args => ({
      contents: args.path === 'axios'
        ? 'export default {get: (...args) => globalThis.filterFixture.get(...args), put: (...args) => globalThis.filterFixture.put(...args)};'
        : args.path.endsWith('/useGlobalRefresh')
          ? 'export const useGlobalRefresh = () => ({ refreshTriggers: {} });'
          : args.path.endsWith('/ModalContext')
            ? 'export const useModal = () => ({ openModal: (_, props) => { globalThis.filterFixture.modal = props; }, closeModal() {}, updateModalProps() {} });'
            : 'export default () => null;',
      loader: 'jsx'
    }));
  } }]
});
const loaded = { exports: {} };
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), loaded, loaded.exports);
const { Page } = loaded.exports;

test('patient filters narrow the doctor choices, send combined server request, survive date/save and reset', async t => {
  const dom = new JSDOM('<div id="root"></div>', { url: 'https://crm.test' });
  const queries = [], writes = [];
  const doctors = [
    { id: 'd1', full_name: 'Doctor One', specialties: ['Therapy', 'Dental'] },
    { id: 'd2', full_name: 'Doctor Two', specialty: 'Surgery' },
  ];
  const patients = [
    { id: 'p1', full_name: 'Patient One', phone: '+70000000101', source: 'other', doctor: 'd1' },
    { id: 'p2', full_name: 'Patient Two', phone: '+70000000102', source: 'other', doctor: 'd2' },
  ];
  const fixture = {
    async get(url) {
      const request = new URL(url);
      assert.equal(request.pathname, '/api/patients');
      const params = Object.fromEntries(request.searchParams);
      queries.push(params);
      return { data: patients.filter(patient =>
        (!params.doctor_id || patient.doctor === params.doctor_id) &&
        (!params.specialty || doctors.find(doctor => doctor.id === patient.doctor) &&
          [...(doctors.find(doctor => doctor.id === patient.doctor).specialties || []),
            doctors.find(doctor => doctor.id === patient.doctor).specialty].includes(params.specialty))) };
    },
    async put(url, value) { writes.push({ url, value }); return { data: { id: 'p1', ...value } }; }
  };
  const globals = {
    window: dom.window, document: dom.window.document,
    localStorage: dom.window.localStorage, filterFixture: fixture,
    IS_REACT_ACT_ENVIRONMENT: true,
    fetch: async (url, options) => {
      assert.equal(options?.method || 'GET', 'GET');
      return { ok: true, json: async () => url.endsWith('/lookups/doctors') ? doctors : [] };
    }
  };
  const previous = new Map();
  for (const [key, value] of Object.entries(globals)) {
    previous.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  }
  const root = createRoot(document.getElementById('root'));
  t.after(async () => {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key];
    }
  });
  await act(async () => root.render(React.createElement(Page, {
    user: { role: 'super_admin', permissions: ['patients_view', 'patients_edit'] }
  })));
  const selects = [...document.querySelectorAll('select')];
  const specialty = selects.find(select => [...select.options].some(option => option.value === 'Therapy'));
  const doctor = selects.find(select => [...select.options].some(option => option.value === 'd1'));
  assert.ok(specialty && doctor);
  assert.equal(document.querySelectorAll('tbody tr').length, 2);
  const change = async (input, value) => act(async () => {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value').set;
    setter.call(input, value);
    input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    input.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
  });
  await change(specialty, 'Therapy');
  assert.equal(queries.at(-1).specialty, 'Therapy');
  assert.deepEqual([...doctor.options].map(option => option.value), ['', 'd1']);
  assert.equal(document.querySelectorAll('tbody tr').length, 1);
  await change(doctor, 'd1');
  assert.equal(queries.at(-1).doctor_id, 'd1');
  assert.equal(queries.at(-1).specialty, 'Therapy');
  const date = document.querySelector('input[type="date"]');
  await change(date, '2026-01-01');
  assert.equal(queries.at(-1).date_from, '2026-01-01');
  assert.equal(queries.at(-1).doctor_id, 'd1');
  assert.equal(queries.at(-1).specialty, 'Therapy');
  await act(async () => document.querySelector('tbody tr').click());
  assert.ok(fixture.modal);
  await act(async () => fixture.modal.onSave({ preventDefault() {} }, fixture.modal.patientForm));
  assert.equal(writes.length, 1);
  assert.equal(queries.at(-1).doctor_id, 'd1');
  assert.equal(queries.at(-1).specialty, 'Therapy');
  await change(specialty, 'Surgery');
  assert.equal(doctor.value, '');
  assert.equal(queries.at(-1).doctor_id, undefined);
  assert.equal(queries.at(-1).specialty, 'Surgery');
  const clear = [...document.querySelectorAll('button')].find(button => button.textContent.trim() === '\u041e\u0447\u0438\u0441\u0442\u0438\u0442\u044c \u0444\u0438\u043b\u044c\u0442\u0440\u044b');
  assert.ok(clear);
  await act(async () => clear.click());
  assert.equal(doctor.value, '');
  assert.equal(specialty.value, '');
  assert.equal(queries.at(-1).doctor_id, undefined);
  assert.equal(queries.at(-1).specialty, undefined);
  assert.equal(document.querySelectorAll('tbody tr').length, 2);

  // A late response for the older specialty must never overwrite the current
  // physician filter results.
  const originalGet = fixture.get;
  let finishOld;
  fixture.get = async (url, options) => {
    const value = await originalGet(url, options);
    if (new URL(url).searchParams.get('specialty') === 'Therapy') {
      return new Promise(resolve => { finishOld = () => resolve(value); });
    }
    return value;
  };
  await change(specialty, 'Therapy');
  assert.ok(finishOld);
  await change(specialty, 'Surgery');
  assert.match(document.querySelector('tbody').textContent, /Patient Two/);
  await act(async () => finishOld());
  assert.match(document.querySelector('tbody').textContent, /Patient Two/);
  assert.doesNotMatch(document.querySelector('tbody').textContent, /Patient One/);
});
