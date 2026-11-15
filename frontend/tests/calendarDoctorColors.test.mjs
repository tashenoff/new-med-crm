import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
import { readFile } from 'node:fs/promises';
const compiled = await build({
  stdin: { contents: `export { default as TimeSlot } from './src/components/calendar/ux/TimeSlot.jsx'; export { default as AppointmentCard } from './src/components/calendar/ux/AppointmentCard.jsx'; export { APPOINTMENT_STATUSES } from './src/utils/appointmentStatus.js';`, resolveDir: fileURLToPath(new URL('..', import.meta.url)), loader: 'jsx' },
  bundle: true, write: false, platform: 'node', format: 'cjs', external: ['react', 'react-dom', 'react-dom/server'], loader: { '.js': 'jsx', '.css': 'empty' },
});
const module = { exports: {} };
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports);
const { TimeSlot, AppointmentCard, APPOINTMENT_STATUSES } = module.exports;
const node = (Component, props) => new JSDOM(renderToStaticMarkup(React.createElement(Component, props))).window.document.body.firstChild;

test('all working cells, occupied or free, retain their own scheduled doctor colour', () => {
  for (const color of ['#3B82F6', '#10B981', '#F59E0B', '#000000', '#FFFFFF']) {
    for (const occupied of [false, true]) {
      for (const drag of [false, true]) {
        const slot = node(TimeSlot, { availableDoctor: { calendar_color: color }, appointment: occupied, isOccupied: occupied, isDragOver: drag });
        assert.equal(slot.style.getPropertyValue('--doctor-color'), color);
        assert.ok(slot.classList.contains('calendar-timeslot-available'));
        assert.equal(slot.classList.contains('calendar-timeslot-dragover'), drag);
      }
    }
  }
});
test('outside working hours has no doctor tint; missing colours use a stable default', () => {
  const outside = node(TimeSlot, {});
  assert.equal(outside.style.getPropertyValue('--doctor-color'), '');
  assert.ok(outside.classList.contains('calendar-timeslot-empty'));
  assert.equal(node(TimeSlot, { availableDoctor: {} }).style.getPropertyValue('--doctor-color'), '#3B82F6');
});
test('every appointment status retains doctor tint, readable status text, marker and interaction permissions', () => {
  for (const status of APPOINTMENT_STATUSES) {
    const card = node(AppointmentCard, { appointment: { status: status.value, doctor_color: '#F59E0B', appointment_time: '09:00', end_time: '10:00' }, doctor: { calendar_color: '#10B981', full_name: 'Test doctor' }, patient: { full_name: 'Test patient' }, height: 96, canEdit: false });
    assert.equal(card.style.getPropertyValue('--doctor-color'), '#10B981');
    assert.equal(card.style.backgroundColor, '', 'CSS must not be hidden by an inline white background');
    assert.equal(card.getAttribute('draggable'), 'false');
    assert.ok(card.textContent.includes(status.label));
    assert.ok(card.querySelector('.' + status.color));
  }
  const fallback = node(AppointmentCard, { appointment: { doctor_color: '#F59E0B' }, height: 96 });
  assert.equal(fallback.style.getPropertyValue('--doctor-color'), '#F59E0B');
});
test('colour is a theme-surface mix, not opacity; focus/drop and neutral outside hours remain', async () => {
  const css = await readFile(new URL('../src/components/calendar/CalendarView.css', import.meta.url), 'utf8');
  assert.match(css, /calendar-timeslot-available[^}]+color-mix/);
  assert.match(css, /curai-appointment-card[^}]+color-mix/);
  assert.match(css, /calendar-timeslot-dragover[^}]+outline: 2px/);
  assert.match(css, /calendar-timeslot-empty[^}]+var\(--curai-color-subtle\)/);
});

test('malformed doctor colour falls back safely without hiding a cell or appointment', () => {
  for (const value of ['not-a-colour', '', 'red;opacity:0', '#12345', 'transparent', null]) {
    assert.equal(node(TimeSlot, { availableDoctor: { calendar_color: value } }).style.getPropertyValue('--doctor-color'), '#3B82F6');
    assert.equal(node(AppointmentCard, { appointment: { doctor_color: value }, height: 96 }).style.getPropertyValue('--doctor-color'), '#3B82F6');
  }
});
