import assert from 'node:assert/strict';
import test from 'node:test';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import React,{act,useState} from 'react';
import {build} from 'esbuild';
import {JSDOM} from 'jsdom';
import {filterCalendar} from '../src/components/calendar/utils/calendarFilters.js';

const bootstrap=new JSDOM('<html><body></body></html>');
globalThis.window=bootstrap.window;globalThis.document=bootstrap.window.document;
const {createRoot}=await import('react-dom/client');
delete globalThis.window;delete globalThis.document;bootstrap.window.close();
const compiled=await build({entryPoints:[fileURLToPath(new URL('../src/components/calendar/ux/CalendarFilters.jsx',import.meta.url))],bundle:true,write:false,platform:'node',format:'cjs',external:['react','react-dom'],loader:{'.css':'empty'}});
const module={exports:{}};new Function('require','module','exports',compiled.outputFiles[0].text)(createRequire(import.meta.url),module,module.exports);
const CalendarFilters=module.exports.default;

test('calendar specialty dropdown combines checked specialties, doctor filter and reset',async t=>{
 const dom=new JSDOM('<div id="root"></div>',{url:'https://fixture.invalid'}),previous=new Map();
 for(const[k,v]of Object.entries({window:dom.window,document:dom.window.document,IS_REACT_ACT_ENVIRONMENT:true})){previous.set(k,Object.getOwnPropertyDescriptor(globalThis,k));Object.defineProperty(globalThis,k,{configurable:true,writable:true,value:v});}
 const doctors=[{id:'a',full_name:'Alice',specialty:'Терапевт'},{id:'b',full_name:'Boris',specialties:['Хирург','УЗИ']},{id:'c',full_name:'Clara',specialty:'УЗИ'},{id:'d',full_name:'Diana',specialty:'Стоматолог'}];
 let state;
 function Calendar(){
  const [selectedSpecialties,setSelectedSpecialties]=useState([]);
  const [selectedDoctorIds,setSelectedDoctorIds]=useState(null);
  state={selectedSpecialties,selectedDoctorIds,ids:[...filterCalendar({rooms:[],appointments:[],dates:[],doctors,selectedSpecialties,selectedDoctorIds}).ids]};
  return React.createElement(CalendarFilters,{doctors,selectedSpecialties,onSpecialtiesChange:setSelectedSpecialties,selectedDoctorIds,onDoctorsChange:setSelectedDoctorIds});
 }
 const root=createRoot(document.getElementById('root'));await act(async()=>root.render(React.createElement(Calendar)));
 t.after(async()=>{await act(async()=>root.unmount());dom.window.close();for(const[k,d]of previous){if(d)Object.defineProperty(globalThis,k,d);else delete globalThis[k];}});
 const trigger=document.querySelector('button[aria-label="Специальность"]');
 const click=async el=>{assert.ok(el);await act(async()=>el.click());};
 const dialog=()=>document.querySelector('[role=dialog]');
 const check=name=>[...dialog().querySelectorAll('label')].find(el=>el.textContent.trim()===name)?.querySelector('input');
 assert.deepEqual(state.ids,['a','b','c','d']);
 await click(trigger);
 await click(check('Терапевт'));await click(check('УЗИ'));
 assert.deepEqual(state.ids,['a','b','c']);
 assert.equal(dialog().querySelectorAll('input:checked').length,2);
 assert.match(trigger.textContent,/2/);
 await click([...document.querySelectorAll('button')].find(el=>el.textContent.startsWith('Врачи:')));
 assert.equal(dialog().getAttribute('aria-label'),'Фильтр по врачам');
 assert.deepEqual([...dialog().querySelectorAll('label span')].map(el=>el.firstChild.textContent),['Alice','Boris','Clara']);
 await click([...dialog().querySelectorAll('label')].find(el=>el.textContent.includes('Boris')).querySelector('input'));
 assert.deepEqual(state.ids,['a','c']);
 await click(trigger);await click(check('Терапевт'));
 assert.deepEqual(state.ids,['c']);
 await click([...dialog().querySelectorAll('button')].find(el=>el.textContent==='Все специальности'));
 assert.deepEqual(state.ids,['a','c','d']);
 await click([...document.querySelectorAll('button')].find(el=>el.textContent.startsWith('Врачи:')));
 await click([...dialog().querySelectorAll('button')].find(el=>el.textContent==='Сбросить'));
 assert.deepEqual(state.ids,['a','b','c','d']);
 assert.deepEqual(state.selectedSpecialties,[]);
 assert.equal(state.selectedDoctorIds,null);
});
