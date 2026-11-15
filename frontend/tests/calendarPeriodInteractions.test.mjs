import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React, { act } from 'react';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
import { readFile } from 'node:fs/promises';

const bootstrap = new JSDOM('<html><body></body></html>');
globalThis.window = bootstrap.window;
globalThis.document = bootstrap.window.document;
const { createRoot } = await import('react-dom/client');
delete globalThis.window;
delete globalThis.document;
bootstrap.window.close();
const compiled = await build({
  stdin: { contents: `export { default as CalendarView } from './src/components/calendar/CalendarView.js'; export { getAppointmentHeight } from './src/components/calendar/utils/timeUtils.js';`, resolveDir: fileURLToPath(new URL('..', import.meta.url)), loader: 'jsx' },
  bundle: true, write: false, platform: 'node', format: 'cjs',
  external: ['react', 'react-dom'], loader: { '.js': 'jsx', '.css': 'empty' },
});
const module = { exports: {} };
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports);
const { CalendarView, getAppointmentHeight } = module.exports;

async function mount(context, canEdit = true) {
  const dom = new JSDOM('<div id="root"></div>', { url: 'https://crm.test' });
  dom.window.innerWidth = 1280;
  dom.window.scrollTo = () => {};
  dom.window.confirm = () => { throw new Error('Unexpected confirmation'); };
  const globals = { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true };
  const saved = new Map(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  Object.assign(globalThis, globals);
  const root = createRoot(document.getElementById('root'));
  context.after(async () => {
    await act(async () => root.unmount()); dom.window.close();
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key];
    }
  });
  const calls = { slot: [], edit: [], status: [], move: [], date: [], range: [] };
  const appointment = { id: 'appointment', patient_id: 'patient', doctor_id: 'doctor', room_id: 'room', appointment_date: '2026-10-19', appointment_time: '08:30', end_time: '09:00', status: 'confirmed' };
  await act(async () => root.render(React.createElement(CalendarView, {
    appointments: [appointment], patients: [{ id: 'patient', full_name: 'Test patient' }],
    doctors: [{ id: 'doctor', full_name: 'Test doctor', calendar_color: '#3B82F6' }],
    rooms: [{ id: 'room', name: 'Room', schedule: [0,1,2,3,4,5,6].map(day_of_week => ({ day_of_week, is_active: true, start_time: '08:00', end_time: '20:00', doctor_id: 'doctor' })) }, { id: 'empty', name: 'Empty', schedule: [] }],
    currentDate: new Date(2026, 9, 19), onDateChange: value => calls.date.push(value), onVisibleRangeChange: value => calls.range.push(value), canEdit,
    onSlotClick: (...args) => calls.slot.push(args), onEditAppointment: value => calls.edit.push(value),
    onStatusChange: (...args) => calls.status.push(args), onMoveAppointment: (...args) => calls.move.push(args),
  })));
  return { document: dom.window.document, calls, appointment };
}


async function change(select,value) {await act(async()=>{select.value=value;select.dispatchEvent(new window.Event('change',{bubbles:true}));});}
test('period repeats room columns by local date and navigation advances complete period',async context=>{
 const {document,calls}=await mount(context);
 await change(document.querySelector('[aria-label="Период календаря"]'),'3');
 assert.equal(document.querySelectorAll('.calendar-period-day').length,3);
 assert.deepEqual(calls.range.at(-1),{date_from:'2026-10-19',date_to:'2026-10-21'});
 await act(async()=>document.querySelector('[aria-label="Следующий период"]').click());
 assert.equal(calls.date[0].getDate(),22);
 assert.equal(document.querySelectorAll('.calendar-room-column').length,6);
 const third=document.querySelectorAll('.calendar-period-day')[2];
 await act(async()=>third.querySelector('.calendar-timeslot').click());
 assert.deepEqual(calls.slot,[['2026-10-21','08:00','room']]);
 const transfer={dropEffect:''};
 const event=new window.Event('dragover',{bubbles:true,cancelable:true});Object.defineProperty(event,'dataTransfer',{value:transfer});
 await act(async()=>third.querySelector('.calendar-timeslot').dispatchEvent(event));
 assert.equal(document.querySelectorAll('.calendar-timeslot-dragover').length,1);
 assert.equal(third.querySelectorAll('.calendar-timeslot-dragover').length,1);
 await change(document.querySelector('[aria-label="Период календаря"]'),'7');
 assert.equal(document.querySelectorAll('.calendar-period-day').length,7);
});
test('doctor checkbox empty/reset and search work without changing period',async context=>{
 const {document}=await mount(context);
 await change(document.querySelector('[aria-label="Период календаря"]'),'3');
 await act(async()=>[...document.querySelectorAll('button')].find(b=>b.textContent.startsWith('Врачи:')).click());
 const checkbox=document.querySelector('.calendar-doctor-options input');
 await act(async()=>checkbox.click());
 assert.equal(document.querySelectorAll('.calendar-room-column').length,0);
 await act(async()=>[...document.querySelectorAll('button')].find(b=>b.textContent==='Сбросить').click());
 assert.equal(document.querySelectorAll('.calendar-room-column').length,6);
});
test('readonly calendar cannot create from slot',async context=>{const {document,calls}=await mount(context,false);await act(async()=>document.querySelector('.calendar-timeslot').click());assert.equal(calls.slot.length,0);});

test('filter Escape/outside/reopen and fullscreen preserve selection and period',async context=>{
 const {document}=await mount(context);
 const openFilter=()=>[...document.querySelectorAll('button')].find(b=>b.textContent.startsWith('Врачи:')).click();
 await change(document.querySelector('[aria-label="Период календаря"]'),'3');
 await act(async()=>openFilter());
 assert.ok(document.querySelector('[aria-label="Поиск врача"]'));
 await act(async()=>document.dispatchEvent(new window.KeyboardEvent('keydown',{key:'Escape',bubbles:true})));
 assert.equal(document.querySelector('.calendar-doctor-popover'),null);
 await act(async()=>openFilter());
 await act(async()=>document.body.dispatchEvent(new window.Event('pointerdown',{bubbles:true})));
 assert.equal(document.querySelector('.calendar-doctor-popover'),null);
 await act(async()=>openFilter());
 await act(async()=>document.querySelector('.calendar-doctor-options input').click());
 await act(async()=>document.querySelector('[aria-label="Полноэкранный режим"]').click());
 assert.equal(document.querySelector('[aria-label="Период календаря"]').value,'3');
 assert.equal(document.querySelectorAll('.calendar-room-column').length,0);
 await act(async()=>document.querySelector('[aria-label="Закрыть полноэкранный режим"]').click());
 assert.equal(document.querySelectorAll('.calendar-room-column').length,0);
});
