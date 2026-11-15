import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React, { act } from 'react';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const bootstrapDom = new JSDOM('<!doctype html><html><body></body></html>');
globalThis.window = bootstrapDom.window;
globalThis.document = bootstrapDom.window.document;
const { createRoot } = await import('react-dom/client');
delete globalThis.window;
delete globalThis.document;
bootstrapDom.window.close();

// Render the real forms and shared hook, with unrelated workspaces and network mocked.
const compiled = await build({
  stdin: {
    contents: `import React from 'react';
      import PatientModal from './src/components/modals/PatientModal.js';
      import AppointmentModal from './src/components/modals/AppointmentModal.js';
      const empty = { full_name: 'Synthetic Patient', phone: '', iin: '', birth_date: '' };
      const patients = [], doctors = [];
      const user = { role: 'super_admin', permissions: ['calendar_view', 'calendar_edit', 'patients_view', 'patients_edit', 'crm_view'] };
      const appointment = { source: 'other', source_id: 'synthetic-source' };
      export function Harness({ kind, initialForm = {}, editingItem = null }) {
        const [form, setForm] = React.useState({ ...empty, ...initialForm });
        const [show, setShow] = React.useState(true);
        const save = (e, payload) => { e.preventDefault(); globalThis.iinFixture.saved.push(payload); };
        return <>
          <button onClick={() => setShow(false)}>Close fixture</button>
          <button onClick={() => { setForm({ ...empty, ...initialForm }); setShow(true); }}>Reopen fixture</button>
          {kind === 'patient'
            ? <PatientModal user={user} show={show} onClose={() => setShow(false)} patientForm={form} setPatientForm={setForm} editingItem={editingItem} onSave={save} />
            : <AppointmentModal user={user} show={show} onClose={() => setShow(false)} appointmentForm={appointment}
                patients={patients} doctors={doctors} onCreatePatient={async payload => {
                  globalThis.iinFixture.saved.push(payload);
                  return { success: true, data: { ...payload, id: 'synthetic-created' } };
                }} />}
        </>;
      }`,
    resolveDir: fileURLToPath(new URL('..', import.meta.url)), loader: 'jsx'
  },
  bundle: true, write: false, platform: 'node', format: 'cjs',
  external: ['react', 'react-dom', 'react-dom/client'], loader: { '.js': 'jsx' },
  define: { 'import.meta.env': '{"VITE_BACKEND_URL":"https://crm.test"}' },
  plugins: [{ name: 'iin-unit-boundaries', setup(builder) {
    builder.onResolve({ filter: /\/(useGlobalRefresh|ServiceSelector|ConsultationSheetForm|TreatmentPlanView|ServicePaymentList|PatientPaymentWorkspace|PatientTreatmentWorkspace|PatientPlanWorkspace|AppointmentsSchedule|LabAnalysisPicker|WhatsAppSidebar|AppointmentTimeFields)$/ }, args => ({ path: args.path, namespace: 'iin-boundaries' }));
    builder.onLoad({ filter: /.*/, namespace: 'iin-boundaries' }, args => ({
      contents: args.path.endsWith('/useGlobalRefresh')
        ? 'export const useGlobalRefresh = () => ({ refreshTreatmentPlans() {} });'
        : 'export const PlanEmptyState = () => null; export default () => null;'
    }));
  } }]
});
const componentModule = { exports: {} };
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), componentModule, componentModule.exports);
const { Harness } = componentModule.exports;
const FIRST_IIN = '000229500018', SECOND_IIN = '040229600011';

async function mount(t, props) {
  const dom = new JSDOM('<div id="root"></div>', { url: 'https://crm.test' });
  const globals = {
    window: dom.window, document: dom.window.document, localStorage: dom.window.localStorage,
    IS_REACT_ACT_ENVIRONMENT: true, iinFixture: { saved: [] },
    fetch: async () => ({ ok: true, json: async () => [] })
  };
  const previous = new Map();
  for (const [key, value] of Object.entries(globals)) {
    previous.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  }
  const root = createRoot(document.getElementById('root'));
  await act(async () => root.render(React.createElement(Harness, props)));
  t.after(async () => {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key];
    }
  });
  const input = placeholder => document.querySelector(`input[placeholder="${placeholder}"]`);
  const change = async (placeholder, value) => {
    const node = input(placeholder);
    assert.ok(node, placeholder);
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value').set.call(node, value);
      node.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    });
  };
  const click = async text => {
    const node = [...document.querySelectorAll('button')].find(button => button.textContent.trim() === text);
    assert.ok(node, text);
    await act(async () => node.click());
  };
  if (props.kind === 'appointment') await click('+ Новый');
  return { input, change, click, saved: globalThis.iinFixture.saved,
    save: async () => {
      if (props.kind === 'appointment') await click('Создать пациента');
      else await act(async () => document.querySelector('form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true })));
    }
  };
}

for (const kind of ['patient', 'appointment']) {
  test(`${kind}: autofill follows valid IIN changes and clears only stale automatic dates`, async t => {
    const h = await mount(t, { kind });
    await h.change('ИИН', FIRST_IIN.slice(0, 11));
    assert.equal(h.input('Дата рождения').value, '');
    await h.change('ИИН', FIRST_IIN);
    assert.equal(h.input('Дата рождения').value, '2000-02-29');
    await h.change('ИИН', SECOND_IIN);
    assert.equal(h.input('Дата рождения').value, '2004-02-29');
    for (const invalid of [SECOND_IIN.slice(0, 11), '000229500019', '000229300015', '991231600012', '']) {
      await h.change('ИИН', FIRST_IIN);
      await h.change('ИИН', invalid);
      assert.equal(h.input('Дата рождения').value, '', invalid);
    }
    await h.change('ИИН', SECOND_IIN);
    await h.save();
    assert.equal(h.saved[0].iin, SECOND_IIN);
    assert.equal(h.saved[0].birth_date, '2004-02-29');
  });

  test(`${kind}: manual dates before and after autofill survive edits and are submitted unchanged`, async t => {
    const h = await mount(t, { kind });
    await h.change('Дата рождения', '1987-08-09');
    await h.change('ИИН', FIRST_IIN);
    assert.equal(h.input('Дата рождения').value, '1987-08-09');
    await h.change('ИИН', 'bad-iin');
    assert.equal(h.input('Дата рождения').value, '1987-08-09');
    await h.change('ИИН', SECOND_IIN);
    await h.save();
    assert.equal(h.saved[0].birth_date, '1987-08-09');
    assert.equal(h.saved[0].iin, SECOND_IIN);
  });

  test(`${kind}: overriding an automatic date, including manually clearing it, disables replacement`, async t => {
    const h = await mount(t, { kind });
    await h.change('ИИН', FIRST_IIN);
    await h.change('Дата рождения', '1991-03-04');
    await h.change('ИИН', SECOND_IIN);
    assert.equal(h.input('Дата рождения').value, '1991-03-04');
    await h.change('ИИН', '');
    assert.equal(h.input('Дата рождения').value, '1991-03-04');
    await h.change('Дата рождения', '');
    await h.change('ИИН', FIRST_IIN);
    assert.equal(h.input('Дата рождения').value, '');
  });

  test(`${kind}: an undecodable IIN never blocks saving a manually entered date`, async t => {
    const h = await mount(t, { kind });
    await h.change('Дата рождения', '1987-08-09');
    await h.change('ИИН', 'not-a-date');
    await h.save();
    assert.equal(h.saved[0].iin, 'not-a-date');
    assert.equal(h.saved[0].birth_date, '1987-08-09');
  });

  test(`${kind}: closing and reopening resets the manual override and autofill ownership`, async t => {
    const h = await mount(t, { kind });
    await h.change('ИИН', FIRST_IIN);
    await h.change('Дата рождения', '1987-08-09');
    await h.click('Close fixture');
    await h.click('Reopen fixture');
    if (kind === 'appointment') await h.click('+ Новый');
    await h.change('ИИН', SECOND_IIN);
    assert.equal(h.input('Дата рождения').value, '2004-02-29');
  });
}

for (const birth_date of ['', '1987-08-09']) {
  test(`patient edit: opening and changing IIN preserves existing date '${birth_date}'`, async t => {
    const h = await mount(t, { kind: 'patient', editingItem: { id: 'synthetic-existing' },
      initialForm: { id: 'synthetic-existing', iin: FIRST_IIN, birth_date } });
    assert.equal(h.input('Дата рождения').value, birth_date);
    await h.change('ИИН', SECOND_IIN);
    assert.equal(h.input('Дата рождения').value, birth_date);
    await h.change('Дата рождения', '1991-03-04');
    await h.save();
    assert.equal(h.saved[0].birth_date, '1991-03-04');
    assert.equal(h.saved[0].id, 'synthetic-existing');
  });
}

test('a prefilled date in a create form is never treated as an automatic value', async t => {
  const h = await mount(t, { kind: 'patient', initialForm: { birth_date: '2000-02-29' } });
  await h.change('ИИН', SECOND_IIN);
  assert.equal(h.input('Дата рождения').value, '2000-02-29');
});
