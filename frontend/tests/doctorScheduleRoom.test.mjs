import assert from 'node:assert/strict';
import test from 'node:test';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import React,{act} from 'react';
import {build} from 'esbuild';
import {JSDOM} from 'jsdom';
import {scheduleErrorMessage} from '../src/components/doctors/scheduleValidation.js';
import {schedulesForDate} from '../src/components/calendar/utils/monthlySchedules.js';
const bootstrap=new JSDOM('<html><body></body></html>');globalThis.window=bootstrap.window;globalThis.document=bootstrap.window.document;
const {createRoot}=await import('react-dom/client');delete globalThis.window;delete globalThis.document;bootstrap.window.close();
const compiled=await build({entryPoints:[fileURLToPath(new URL('../src/components/doctors/DoctorSchedule.js',import.meta.url))],bundle:true,write:false,platform:'node',format:'cjs',external:['react','react-dom'],loader:{'.js':'jsx'},define:{'import.meta.env':'{"VITE_BACKEND_URL":"https://fixture.invalid"}'}});
const module={exports:{}};new Function('require','module','exports',compiled.outputFiles[0].text)(createRequire(import.meta.url),module,module.exports);
const days=(from,to)=>Array.from({length:(Date.parse(to)-Date.parse(from))/86400000+1},(_,i)=>new Date(Date.parse(from)+i*86400000).toISOString().slice(0,10));

async function mount(t,{canEdit=true,writeError=null,existingRoom=false}={}){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://fixture.invalid'}),previous=new Map(),writes=[],reads=[];
 let saved=null;
 const globals={window:dom.window,document:dom.window.document,Event:dom.window.Event,localStorage:dom.window.localStorage,IS_REACT_ACT_ENVIRONMENT:true,fetch:async(url,options={})=>{
   const u=new URL(String(url));
   if(u.pathname.endsWith('/schedule-period')){
     if(options.method==='PUT'){
       const data=JSON.parse(options.body);writes.push(data);
       if(writeError)return{ok:false,json:async()=>({detail:writeError})};
       saved={...data,revision:data.revision+1};
       return{ok:true,json:async()=>saved};
     }
     const from=u.searchParams.get('date_from'),to=u.searchParams.get('date_to');
     reads.push([u.pathname,from,to]);
     const byDate=Object.fromEntries((saved?.days||[]).map(day=>[day.date,day.shifts]));
     if(existingRoom&&!saved){const room=typeof existingRoom==='function'?existingRoom(from):u.pathname.includes('/other-doctor/')?'room-second':'room';if(room)byDate[from]=[{room_id:room,start_time:'09:00',end_time:'18:00'}];}
     return{ok:true,json:async()=>({revision:saved?.revision||0,days:days(from,to).map(date=>({date,shifts:byDate[date]||[]}))})};
   }
   assert.ok(u.pathname.endsWith('/rooms-with-schedule'),u.pathname);
   return{ok:true,json:async()=>[{id:'room',name:'Fixture room',schedule:[],calendar_shifts:[],calendar_overrides:[]},{id:'room-second',name:'Other room',schedule:[],calendar_shifts:[],calendar_overrides:[]}]};
 }};
 for(const[k,v]of Object.entries(globals)){previous.set(k,Object.getOwnPropertyDescriptor(globalThis,k));Object.defineProperty(globalThis,k,{configurable:true,writable:true,value:v});}
 const root=createRoot(document.getElementById('root'));await act(async()=>root.render(React.createElement(module.exports.default,{doctors:[{id:'doctor',is_active:true,full_name:'Fixture doctor'},{id:'other-doctor',is_active:true,full_name:'Иванова Алёна Сергеевна'},{id:'inactive-doctor',is_active:false,full_name:'Иванова Анна'}],canEdit,user:{permissions:['calendar_view','calendar_edit','calendar_delete']}})));
 t.after(async()=>{await act(async()=>root.unmount());dom.window.close();for(const[k,d]of previous){if(d)Object.defineProperty(globalThis,k,d);else delete globalThis[k];}});
 const button=label=>[...document.querySelectorAll('button')].find(e=>e.textContent.trim()===label);
 return {writes,reads,button,chooseDoctor:async(name)=>{
   const trigger=document.querySelector('button[aria-label="Врач"]');assert.ok(trigger);
   await act(async()=>trigger.click());
   const option=[...document.querySelectorAll('[role=option]')].find(el=>el.textContent===name);assert.ok(option,name);
   await act(async()=>option.click());
 },click:async(label)=>{const b=button(label);assert.ok(b,label);await act(async()=>b.click());},
   select:async(el,value)=>act(async()=>{Object.getOwnPropertyDescriptor(dom.window.HTMLSelectElement.prototype,'value').set.call(el,value);el.dispatchEvent(new dom.window.Event('change',{bubbles:true}));}),
   input:async(el,value)=>act(async()=>{Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set.call(el,value);el.dispatchEvent(new dom.window.Event('input',{bubbles:true}));el.dispatchEvent(new dom.window.Event('change',{bubbles:true}));})};
}

test('one schedule button, doctor name opens the same editor already selected',async t=>{
 const ui=await mount(t);
 assert.ok(ui.button('+ График врача'));
 assert.equal(ui.button('На месяц'),undefined);
 assert.equal(ui.button('+ График на день'),undefined);
 await ui.click('Fixture doctor');
 const dialog=document.querySelector('[role=dialog]');
 assert.match(dialog.querySelector('button[aria-label="Врач"]').textContent,/Fixture doctor/);
 assert.ok(ui.reads[0][0].includes('/doctor/schedule-period'));
});

test('one form selects arbitrary cross-month dates and blocks missing room before applying template',async t=>{
 const ui=await mount(t);await ui.click('+ График врача');
 const dialog=document.querySelector('[role=dialog]');
 await ui.chooseDoctor('Fixture doctor');
 // Change end first so the intermediate range remains valid.
 await ui.input(dialog.querySelector('[aria-label="По дату"]'),'2027-02-10');
 await ui.input(dialog.querySelector('[aria-label="С даты"]'),'2027-01-20');
 await ui.click('Заполнить период');
 assert.match(dialog.querySelector('[role=alert]').textContent,/Выберите кабинет/);
 assert.equal(ui.writes.length,0);
 await ui.select(dialog.querySelector('[aria-label="Кабинет шаблона"]'),'room');
 await ui.click('Заполнить период');
 await ui.click('Сохранить график');
 assert.equal(ui.writes.length,1);
 const saved=ui.writes[0];
 assert.equal(saved.date_from,'2027-01-20');assert.equal(saved.date_to,'2027-02-10');
 assert.equal(saved.days.length,22);
 assert.equal(saved.days[0].date,'2027-01-20');
 assert.equal(saved.days.at(-1).date,'2027-02-10');
 for(const day of saved.days){
  const weekday=new Date(day.date+'T00:00:00Z').getUTCDay();
  assert.equal(day.shifts.length,weekday>=1&&weekday<=5?1:0);
  if(day.shifts.length)assert.equal(day.shifts[0].room_id,'room');
 }
});

test('year and three-month choices stay in same form, reload selected doctor on save',async t=>{
 const ui=await mount(t);await ui.click('Fixture doctor');
 const dialog=document.querySelector('[role=dialog]');
 const from=dialog.querySelector('[aria-label="С даты"]').value;
 await ui.click('3 месяца');
 const end3=dialog.querySelector('[aria-label="По дату"]').value;
 assert.ok(days(from,end3).length>=89&&days(from,end3).length<=92);
 await ui.click('Год');
 const endYear=dialog.querySelector('[aria-label="По дату"]').value;
 assert.ok([365,366].includes(days(from,endYear).length));
 await ui.select(dialog.querySelector('[aria-label="Кабинет шаблона"]'),'room');await ui.click('Заполнить период');
 await ui.click('Сохранить график');
 assert.equal(ui.writes[0].days.length,days(from,endYear).length);
 await ui.click('Fixture doctor');
 assert.match(document.querySelector('[role=dialog] button[aria-label="Врач"]').textContent,/Fixture doctor/);
});
test('server conflict keeps edited range, readable validation error and draft',async t=>{
 const ui=await mount(t,{writeError:[{loc:['body','days'],msg:'Кабинет уже занят'}]});await ui.click('Fixture doctor');
 const dialog=document.querySelector('[role=dialog]');
 await ui.select(dialog.querySelector('[aria-label="Кабинет шаблона"]'),'room');await ui.click('Заполнить период');
 await ui.click('Сохранить график');assert.match(dialog.querySelector('[role=alert]').textContent,/Кабинет уже занят/);
 assert.ok(dialog.querySelector('input[type=checkbox][checked]')||[...dialog.querySelectorAll('input[type=checkbox]')].some(el=>el.checked));
 assert.doesNotMatch(document.body.textContent,/\[object Object\]/);
});
test('users without edit rights have no creation or doctor edit action',async t=>{
 const ui=await mount(t,{canEdit:false});
 assert.equal(ui.button('+ График врача'),undefined);
 assert.equal(ui.button('Fixture doctor'),undefined);
});
test('error formatter supports FastAPI arrays and nested details',()=>{
 assert.equal(scheduleErrorMessage([{msg:'First'},{detail:{message:'Second'}}]),'First; Second');
 assert.equal(scheduleErrorMessage({unexpected:true}),'');
});
test('calendar partial date override removes weekly only for exact day and retains other Wednesdays',()=>{
 const weekly={doctor_id:'doctor',day_of_week:2,start_time:'09:00',end_time:'12:00'};
 const room={schedule:[weekly],calendar_overrides:[{month:'2027-01',date:'2027-01-20',doctor_ids:['doctor']}],calendar_shifts:[]};
 assert.deepEqual(schedulesForDate(room,'2027-01-13'),[weekly]);
 assert.deepEqual(schedulesForDate(room,'2027-01-20'),[]);
 assert.deepEqual(schedulesForDate(room,'2027-01-27'),[weekly]);
});

test('doctor dropdown searches Cyrillic names, ignores case and ё, excludes inactive doctors and preserves selection',async t=>{
 const ui=await mount(t);await ui.click('+ График врача');
 const trigger=document.querySelector('button[aria-label="Врач"]');
 await act(async()=>trigger.click());
 const field=document.querySelector('input[aria-label="Поиск врача"]');
 assert.ok(field);
 const options=()=>[...document.querySelectorAll('[role=option]')].map(el=>el.textContent);
 assert.deepEqual(options(),['Fixture doctor','Иванова Алёна Сергеевна']);
 await ui.input(field,'АЛЕНА иванова');
 assert.deepEqual(options(),['Иванова Алёна Сергеевна']);
 assert.equal(ui.reads.length,0);
 await act(async()=>document.querySelector('[role=option]').click());
 assert.match(trigger.textContent,/Иванова Алёна/);
 assert.ok(ui.reads[0][0].includes('/other-doctor/schedule-period'));
 await act(async()=>trigger.click());
 const search=document.querySelector('input[aria-label="Поиск врача"]');
 await ui.input(search,'нет такого врача');
 assert.equal(options().length,0);
 assert.match(document.querySelector('[role=dialog]').textContent,/Врачи не найдены/);
 await act(async()=>search.dispatchEvent(new window.KeyboardEvent('keydown',{key:'Escape',bubbles:true})));
 assert.ok(document.querySelector('[role=dialog]'));
 assert.equal(trigger.getAttribute('aria-expanded'),'false');
 assert.match(trigger.textContent,/Иванова Алёна/);
});

test('editing doctor auto-selects scheduled room and switching doctor selects own room',async t=>{
 const ui=await mount(t,{existingRoom:true});
 await ui.click('Fixture doctor');
 const dialog=document.querySelector('[role=dialog]');
 assert.equal(dialog.querySelector('[aria-label="Кабинет шаблона"]').value,'room');
 await ui.chooseDoctor('Иванова Алёна Сергеевна');
 assert.equal(dialog.querySelector('[aria-label="Кабинет шаблона"]').value,'room-second');
 await ui.select(dialog.querySelector('[aria-label="Кабинет шаблона"]'),'room');
 await ui.click('3 месяца');
 assert.equal(dialog.querySelector('[aria-label="Кабинет шаблона"]').value,'room');
});

test('automatic room follows effective date range, clears when there is no room, manual remains',async t=>{
 const ui=await mount(t,{existingRoom:from=>from.startsWith('2027-02')?'room-second':from.startsWith('2027-03')?null:'room'});
 await ui.click('Fixture doctor');
 const dialog=document.querySelector('[role=dialog]');
 const field=()=>dialog.querySelector('[aria-label="Кабинет шаблона"]');
 assert.equal(field().value,'room');
 await ui.input(dialog.querySelector('[aria-label="По дату"]'),'2027-02-28');
 await ui.input(dialog.querySelector('[aria-label="С даты"]'),'2027-02-01');
 assert.equal(field().value,'room-second');
 await ui.input(dialog.querySelector('[aria-label="По дату"]'),'2027-03-31');
 await ui.input(dialog.querySelector('[aria-label="С даты"]'),'2027-03-01');
 assert.equal(field().value,'');
 await ui.select(field(),'room-second');
 await ui.input(dialog.querySelector('[aria-label="По дату"]'),'2027-04-30');
 await ui.input(dialog.querySelector('[aria-label="С даты"]'),'2027-04-01');
 assert.equal(field().value,'room-second');
 assert.equal(ui.writes.length,0);
});
