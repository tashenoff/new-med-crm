import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React, { act } from 'react';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const initial = new JSDOM('<html><body></body></html>');
globalThis.window=initial.window; globalThis.document=initial.window.document;
const { createRoot }=await import('react-dom/client');
delete globalThis.window; delete globalThis.document; initial.window.close();
const compiled=await build({
  stdin:{contents:"export {default as BookingDepositRefund} from './src/components/modals/appointment/BookingDepositRefund.jsx';",
    resolveDir:fileURLToPath(new URL('..',import.meta.url)), loader:'jsx'},
  bundle:true,write:false,platform:'node',format:'cjs',
  external:['react','react-dom','react-dom/client'],loader:{'.js':'jsx','.css':'empty'},
  define:{'import.meta.env':'{"VITE_BACKEND_URL":"https://crm.test"}'},
});
const m={exports:{}};
new Function('require','module','exports',compiled.outputFiles[0].text)(createRequire(import.meta.url),m,m.exports);
const { BookingDepositRefund }=m.exports;

async function mount(t, status='cancelled', role='administrator', confirm=true) {
  const dom=new JSDOM('<div id="root"></div>',{url:'https://crm.test'});
  const prior={}; const writes=[]; const reads=[];
  const appointment={id:'booking-fixture',status,deposit:1500,payment_type_id:'card'};
  const globals={window:dom.window,document:dom.window.document,localStorage:dom.window.localStorage,
    IS_REACT_ACT_ENVIRONMENT:true,
    fetch:async (url,options={}) => {
      const path=new URL(url).pathname;
      if (path==='/api/payment-types') { reads.push(path); return {ok:true,json:async()=>[{id:'card',name:'Card',is_active:true}]}; }
      assert.equal(path,'/api/appointments/booking-fixture/deposit-refund');
      if(options.method==='POST') { writes.push(JSON.parse(options.body)); return {ok:true,json:async()=>({received_kzt:1500,refundable_kzt:0,refunded_kzt:1500,refund:{payment_method_name:'Card'}})}; }
      reads.push(path); return {ok:true,json:async()=>({received_kzt:1500,refundable_kzt:1500,assigned_kzt:0,refunded_kzt:0,payment_type_id:'card'})};
    }};
  for(const [key,value] of Object.entries(globals)){prior[key]=globalThis[key];globalThis[key]=value;}
  dom.window.confirm=()=>confirm;
  const root=createRoot(dom.window.document.querySelector('#root'));
  t.after(async()=>{await act(async()=>root.unmount());dom.window.close();for(const[key,value]of Object.entries(prior)){if(value===undefined)delete globalThis[key];else globalThis[key]=value;}});
  await act(async()=>root.render(React.createElement(BookingDepositRefund,{appointment,user:{role,permissions:['calendar_view','calendar_edit','patients_view']}})));
  return {dom,writes,reads,button:()=>dom.window.document.querySelector('button')};
}
test('cancelled booking displays available sum, sends exact method on confirm, removes refund action afterward',async t=>{
  const x=await mount(t);
  assert.equal(x.reads.length,2);
  assert.ok(x.button());
  await act(async()=>x.button().click());
  assert.deepEqual(x.writes,[{amount_kzt:1500,payment_type_id:'card'}]);
  assert.equal(x.button(),null);
  assert.match(x.dom.window.document.querySelector('[role=status]').textContent,/1500|1.?500/);
});
test('declined confirmation records nothing',async t=>{
  const x=await mount(t,'cancelled','administrator',false);
  await act(async()=>x.button().click());
  assert.deepEqual(x.writes,[]);
});
test('active booking and doctor have no refund button and no financial fetch',async t=>{
  const x=await mount(t,'confirmed','administrator');
  assert.equal(x.button(),null); assert.deepEqual(x.reads,[]);
});
test('doctor cannot use return panel even with calendar permissions',async t=>{
  const x=await mount(t,'cancelled','doctor');
  assert.equal(x.button(),null); assert.deepEqual(x.reads,[]);
});
