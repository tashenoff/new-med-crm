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

const compiled = await build({
  entryPoints: [fileURLToPath(new URL('../src/components/calendar/CalendarView.js', import.meta.url))],
  bundle: true, write: false, platform: 'node', format: 'cjs',
  external: ['react', 'react-dom'], loader: { '.js': 'jsx', '.css': 'empty' },
});
const module = { exports: {} };
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(
  createRequire(import.meta.url), module, module.exports);
const CalendarView = module.exports.default;

test('same patient can occupy two displayed rooms; the other room remains selectable before booking', async context => {
  const dom = new JSDOM('<div id="root"></div>', { url: 'https://crm.test' });
  dom.window.innerWidth = 1280;
  dom.window.scrollTo = () => {};
  const globals = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const saved = new Map(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  Object.assign(globalThis, globals);
  const root = createRoot(document.getElementById('root'));
  context.after(async () => {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key];
    }
  });
  const slots = [];
  const edits = [];
  const patient = { id: 'patient', full_name: 'Synthetic patient' };
  const schedule = doctor_id => [{ day_of_week: 0, is_active: true, start_time: '08:00', end_time: '20:00', doctor_id }];
  const rooms = [
    { id: 'room-a', name: 'Room A', schedule: schedule('doctor-a') },
    { id: 'room-b', name: 'Room B', schedule: schedule('doctor-b') },
  ];
  const doctors = [
    { id: 'doctor-a', full_name: 'Doctor A', calendar_color: '#3B82F6' },
    { id: 'doctor-b', full_name: 'Doctor B', calendar_color: '#F97316' },
  ];
  const first = {
    id: 'visit-a', patient_id: patient.id, doctor_id: 'doctor-a', room_id: 'room-a',
    appointment_date: '2026-10-19', appointment_time: '08:30', end_time: '09:00', status: 'confirmed',
  };
  const second = { ...first, id: 'visit-b', doctor_id: 'doctor-b', room_id: 'room-b' };
  const render = appointments => act(async () => root.render(React.createElement(CalendarView, {
    appointments, patients: [patient], doctors, rooms,
    currentDate: new Date(2026, 9, 19), onDateChange() {}, canEdit: true,
    onSlotClick: (...args) => slots.push(args), onEditAppointment: visit => edits.push(visit),
  })));
  const columns = () => [...document.querySelectorAll('.calendar-room-column')];
  const targetSlot = column => column.querySelectorAll('.calendar-timeslot')[1];
  await render([first]);
  assert.equal(columns().length, 2);
  await act(async () => targetSlot(columns()[0]).click());
  assert.equal(slots.length, 0, 'occupied doctor and room stay blocked');
  await act(async () => targetSlot(columns()[1]).click());
  assert.deepEqual(slots, [['2026-10-19', '08:30', 'room-b']]);
  await render([first, second]);
  for (const column of columns()) {
    assert.equal(column.querySelectorAll('.curai-appointment-card').length, 1);
    assert.match(column.querySelector('.curai-appointment-card').textContent, /Synthetic/);
    await act(async () => targetSlot(column).click());
    await act(async () => column.querySelector('.curai-appointment-card').click());
  }
  assert.equal(slots.length, 1, 'second booking now occupies its own distinct resources');
  assert.deepEqual(edits.map(visit => visit.id), ['visit-a', 'visit-b']);
});
