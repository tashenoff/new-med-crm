import test from 'node:test';
import assert from 'node:assert/strict';
import {filterCalendar,periodDates,localDateKey,doctorSpecialties} from '../src/components/calendar/utils/calendarFilters.js';
const doctors=[{id:'a',specialties:['Терапевт']},{id:'b',specialty:'Хирург'}];
const rooms=[{id:'shared',schedule:[{doctor_id:'a',day_of_week:0,is_active:true},{doctor_id:'b',day_of_week:0,is_active:true}]},{id:'outside',schedule:[]}];
const appointments=[{doctor_id:'a',room_id:'outside',appointment_date:'2026-10-20'},{doctor_id:'b',room_id:'shared',appointment_date:'2026-10-19'}];
const dates=periodDates(new Date(2026,9,19),3);
test('local periods cross months and preserve requested start date',()=>{assert.deepEqual(periodDates(new Date(2026,0,30),3).map(localDateKey),['2026-01-30','2026-01-31','2026-02-01']);assert.equal(periodDates(new Date(),7).length,7);});
test('specialties support current multi-value and legacy field',()=>assert.deepEqual(doctorSpecialties({specialties:['Хирург'],specialty:'Хирург'}),['Хирург']));
test('filter strips other shifts/cards but keeps booked room outside schedule for whole period',()=>{const result=filterCalendar({rooms,appointments,doctors,dates,selectedDoctorIds:['a']});assert.deepEqual(result.rooms.map(r=>r.id),['shared','outside']);assert.deepEqual(result.rooms[0].schedule.map(s=>s.doctor_id),['a']);assert.equal(result.appointments.length,1);});
test('empty selection stays empty; null resets all; specialty intersects doctor selection',()=>{assert.equal(filterCalendar({rooms,appointments,doctors,dates,selectedDoctorIds:[]}).rooms.length,0);assert.equal(filterCalendar({rooms,appointments,doctors,dates}).rooms.length,2);assert.equal(filterCalendar({rooms,appointments,doctors,dates,selectedDoctorIds:['a'],selectedSpecialties:['Хирург']}).rooms.length,0);});

test('multi-specialty union includes multi-specialty doctors once; intersects explicit doctor selection',()=>{
 const doctorList=[...doctors,{id:'c',specialties:['Терапевт','Хирург']},{id:'d',specialty:'УЗИ'}];
 const allAppointments=[...appointments,{doctor_id:'c',room_id:'shared',appointment_date:'2026-10-19'},{doctor_id:'d',room_id:'other',appointment_date:'2026-10-19'}];
 const allRooms=[...rooms,{id:'other',schedule:[{doctor_id:'d',day_of_week:0,is_active:true}]}];
 const base={doctors:doctorList,appointments:allAppointments,rooms:allRooms,dates};
 const selected=filterCalendar({...base,selectedSpecialties:['Терапевт','Хирург']});
 assert.deepEqual([...selected.ids],['a','b','c']);
 assert.deepEqual(selected.appointments.map(row=>row.doctor_id),['a','b','c']);
 assert.deepEqual(selected.rooms.map(row=>row.id),['shared','outside']);
 const narrow=filterCalendar({...base,selectedSpecialties:['Хирург','УЗИ'],selectedDoctorIds:['a','c','d']});
 assert.deepEqual([...narrow.ids],['c','d']);
 assert.deepEqual(narrow.appointments.map(row=>row.doctor_id),['c','d']);
 assert.equal(filterCalendar({...base,selectedSpecialties:[]}).appointments.length,4);
});
