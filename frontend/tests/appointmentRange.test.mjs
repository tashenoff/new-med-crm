import test from 'node:test';
import assert from 'node:assert/strict';
import React, { act } from 'react';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
const dom = new JSDOM('<div id="root"></div>', {url:'https://local.test'});
globalThis.window=dom.window; globalThis.document=dom.window.document; globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const {createRoot}=await import('react-dom/client');
const calls=[];
const axios={get:(...args)=>new Promise((resolve,reject)=>calls.push({args,resolve,reject}))};
axios.interceptors={request:{use(){}},response:{use(){}}};
axios.create=()=>({interceptors:{request:{use(){}},response:{use(){}}}});
const req=createRequire(import.meta.url);
const compiled=await build({stdin:{contents:"export { useAppointments } from './src/hooks/useAppointments.js'",resolveDir:fileURLToPath(new URL('..',import.meta.url))},bundle:true,write:false,platform:'node',format:'cjs',external:['react','axios'],define:{'import.meta.env.VITE_BACKEND_URL':'"https://local.test"'}});
const m={exports:{}};new Function('require','module','exports',compiled.outputFiles[0].text)(name=>name==='axios'?axios:req(name),m,m.exports);
let current;
function Probe({range}){current=m.exports.useAppointments(range);return null;}
const range=(from,to=from)=>({date_from:from,date_to:to});
async function mount(t,r){ calls.length=0;const root=createRoot(document.getElementById('root'));await act(()=>root.render(React.createElement(Probe,{range:r})));t.after(async()=>{await act(()=>root.unmount())});return async next=>act(()=>root.render(React.createElement(Probe,{range:next})));}
async function fetch(){let promise;await act(()=>{promise=current.fetchAppointments()});return {promise,call:calls.at(-1)};}
async function resolve(request,data){await act(async()=>{request.call.resolve({data});await request.promise;});}

test('optional range leaves legacy consumers unchanged',async t=>{
 await mount(t);const request=await fetch();assert.deepEqual(request.call.args,['https://local.test/api/appointments']);await resolve(request,[{id:'legacy'}]);assert.equal(current.appointments[0].id,'legacy');
});
test('range params include all doctors and every refresh uses latest range even from old callback',async t=>{
 const render=await mount(t,range('2026-11-15'));const oldRefresh=current.fetchAppointments;
 let request=await fetch();assert.deepEqual(request.call.args[1],{params:range('2026-11-15')});await resolve(request,[{id:'a',doctor_id:'hidden'}]);
 await render(range('2026-11-16','2026-11-22'));assert.equal(current.fetchAppointments,oldRefresh);
 for(let i=0;i<3;i++){let promise;await act(()=>{promise=oldRefresh()});request={promise,call:calls.at(-1)};assert.deepEqual(request.call.args[1],{params:range('2026-11-16','2026-11-22')});await resolve(request,[{id:'all',doctor_id:'unselected'},{id:'visible',doctor_id:'selected'}]);assert.equal(current.appointments.length,2);}
});
test('late range response cannot overwrite new range or clear its loading',async t=>{
 const render=await mount(t,range('2026-11-15'));const old=await fetch();await render(range('2026-11-16'));const fresh=await fetch();await resolve(old,[{id:'old'}]);assert.equal(current.loading,true);assert.deepEqual(current.appointments,[]);await resolve(fresh,[{id:'new'}]);assert.equal(current.appointments[0].id,'new');assert.equal(current.loading,false);
});
test('same-range refresh latest wins even if earlier resolves last',async t=>{
 await mount(t,range('2026-11-15'));const first=await fetch();const second=await fetch();await resolve(second,[{id:'latest'}]);await resolve(first,[{id:'earlier'}]);assert.equal(current.appointments[0].id,'latest');
});
test('stale errors do not surface over a successful new range',async t=>{
 const render=await mount(t,range('2026-11-15'));const old=await fetch();await render(range('2026-11-16'));const fresh=await fetch();await resolve(fresh,[{id:'new'}]);await act(async()=>{old.call.reject(new Error('old network'));await old.promise;});assert.equal(current.appointments[0].id,'new');assert.equal(current.loading,false);
});
