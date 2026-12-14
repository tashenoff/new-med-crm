import assert from 'node:assert/strict';
import test from 'node:test';
import { schedulesForDate } from '../src/components/calendar/utils/monthlySchedules.js';
import { filterCalendar } from '../src/components/calendar/utils/calendarFilters.js';

const oldRoom={id:'old',schedule:[{doctor_id:'doctor',day_of_week:1,start_time:'09:00',end_time:'12:00'}],
 calendar_overrides:[{month:'2028-02',doctor_ids:['doctor']}]};
const newRoom={id:'new',schedule:[],calendar_shifts:[{doctor_id:'doctor',date:'2028-02-29',start_time:'10:00',end_time:'14:00'},
 {doctor_id:'other',date:'2028-02-29',start_time:'14:00',end_time:'17:00'}]};

test('leap day month shift, off-day and next-month weekly fallback',()=>{
 assert.equal(schedulesForDate(newRoom,'2028-02-29').length,2);
 assert.deepEqual(schedulesForDate(oldRoom,'2028-02-29'),[]);
 assert.deepEqual(schedulesForDate(newRoom,'2028-02-22'),[]);
 assert.deepEqual(schedulesForDate(oldRoom,'2028-02-22'),[]);
 assert.equal(schedulesForDate(oldRoom,'2028-03-07').length,1);
});
test('filter shows the dated cabinet, not the old weekday cabinet or other doctor',()=>{
 const r=filterCalendar({rooms:[oldRoom,newRoom],appointments:[],doctors:[{id:'doctor'},{id:'other'}],
  dates:[new Date(2028,1,29)],selectedDoctorIds:['doctor']});
 assert.deepEqual(r.rooms.map(x=>x.id),['new']);
 assert.deepEqual(r.rooms[0].calendar_shifts.map(x=>x.doctor_id),['doctor']);
});
