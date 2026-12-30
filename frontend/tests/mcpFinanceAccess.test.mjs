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

async function compile(path) {
  const compiled = await build({
    entryPoints: [fileURLToPath(new URL(path, import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'cjs',
    external: ['react','react-dom'], loader: {'.js':'jsx','.css':'empty'},
    define: {'import.meta.env':'{}'},
    plugins: [{name:'synthetic-api',setup(builder){
      builder.onResolve({filter:/\/api\/config$/},args=>({path:args.path,namespace:'fixture'}));
      builder.onResolve({filter:/ServicePaymentOperations$/},args=>({path:args.path,namespace:'unused-tab'}));
      builder.onLoad({filter:/.*/,namespace:'unused-tab'},()=>({contents:'export default ()=>null;'}));
      builder.onLoad({filter:/.*/,namespace:'fixture'},()=>({contents:
        "export const API_BASE_URL='http://synthetic.invalid/api'; export const apiClient=globalThis.mcpFixtureClient; export const handleApiError=e=>String(e);"}));
    }}]
  });
  const loaded={exports:{}};
  new Function('require','module','exports',compiled.outputFiles[0].text)(createRequire(import.meta.url),loaded,loaded.exports);
  return loaded.exports.default;
}

async function mount(context,component,props,fetcher){
  const dom=new JSDOM('<html><body><div id="root"></div></body></html>',{url:'http://localhost'});
  const globals={window:dom.window,document:dom.window.document,localStorage:dom.window.localStorage,
    HTMLElement:dom.window.HTMLElement,IS_REACT_ACT_ENVIRONMENT:true,fetch:fetcher};
  const descriptors=Object.keys(globals).map(key=>[key,Object.getOwnPropertyDescriptor(globalThis,key)]);
  for(const [key,value] of Object.entries(globals)) Object.defineProperty(globalThis,key,{configurable:true,writable:true,value});
  const root=createRoot(document.getElementById('root'));
  context.after(async()=>{await act(async()=>root.unmount());dom.window.close();
    for(const [key,descriptor] of descriptors){if(descriptor)Object.defineProperty(globalThis,key,descriptor);else delete globalThis[key];}});
  await act(async()=>root.render(React.createElement(component,props)));
  return {body:document.body,click:async node=>{assert.ok(node);await act(async()=>node.click());},
    change:async (node,value)=>{await act(async()=>{Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set.call(node,value);node.dispatchEvent(new dom.window.Event('input',{bubbles:true}));node.dispatchEvent(new dom.window.Event('change',{bubbles:true}));});}};
}
const byText=(root,selector,text)=>[...root.querySelectorAll(selector)].find(node=>node.textContent.includes(text));

test('marketplace clinic cash is separately selected and explicitly confirmed',async context=>{
 const section=key=>({key,group:'Finance',allowed:true,available:true,action:false,title:key});
 const saved=[];
 globalThis.mcpFixtureClient={get:async()=>({data:{sections:[section('finance'),section('finance_cash')],connections:[],url:'https://synthetic.invalid/mcp'}}),
 post:async(path,body)=>{saved.push(body);return {data:{token:'synthetic-key',url:'https://synthetic.invalid/mcp',connection:{id:'fixture'}}};}};
 context.after(()=>delete globalThis.mcpFixtureClient);
 const Card=await compile('../src/components/marketplace/McpMarketplaceCard.jsx');
 const ui=await mount(context,Card,{},async()=>{throw Error('Network forbidden');});
 await ui.click(byText(ui.body,'button','Настроить MCP'));
 const inputs=[...ui.body.querySelectorAll('input[type=checkbox]')];
 assert.equal(inputs.length,3);
 assert.ok(inputs.every(input=>!input.checked));
 await ui.change(ui.body.querySelector('input[placeholder]'),'Synthetic finance');
 await ui.click(byText(ui.body,'label','Общая касса клиники').querySelector('input'));
 assert.equal(inputs[0].checked,false);
 assert.equal(inputs[1].checked,true);
 const submit=byText(ui.body,'button','Создать ключ');
 assert.ok(submit.disabled);
 assert.match(ui.body.textContent,/Разрешаю читать платёжные операции всей клиники/);
 await ui.click(inputs[2]);
 assert.equal(submit.disabled,false);
 await ui.click(submit);
 assert.deepEqual(saved,[{name:'Synthetic finance',sections:['finance_cash'],confirmed:true}]);
});


test('service summary keeps actual debt even when other receipts create an overpayment',async context=>{
 globalThis.mcpFixtureClient={};
 context.after(()=>delete globalThis.mcpFixtureClient);
 const Report=await compile('../src/components/reports/ServicesReport.jsx');
 const data={items:[
   {service_name:'Synthetic service with debt',price:100,category:'Fixture',quantity_total:2,total_expected:100,total_paid:120,total_outstanding:30},
   {service_name:'Fully paid fixture',price:10,category:'Fixture',quantity_total:1,total_expected:10,total_paid:10,total_outstanding:0}
 ],totals:{total_expected:110,total_paid:130,total_outstanding:30,services_count:2}};
 const ui=await mount(context,Report,{user:{id:'fixture',role:'super_admin'}},async url=>{
   assert.match(String(url),/^http:\/\/synthetic.invalid\/api\/reports\/services-report/);
   return {ok:true,json:async()=>String(url).includes('/filters')?{categories:[],doctors:[]}:data};
 });
 await ui.click(byText(ui.body,'button','Сводка по услугам'));
 const debtRow=()=>byText(ui.body,'tbody tr','Synthetic service with debt');
 assert.match(debtRow().textContent,/30\s*₸/);
 await ui.click(byText(ui.body,'label','Только с задолженностью').querySelector('input'));
 assert.ok(debtRow());
 assert.equal(byText(ui.body,'tbody tr','Fully paid fixture'),undefined);
 assert.match(ui.body.textContent,/30\s*₸/);
});

test('warehouse and marketplace writes stay opt-in and dependent on their read permissions',async context=>{
 const section=(key,group,action=false,available=true,action_kind='read')=>({key,group,allowed:true,available,action,action_kind,title:key});
 const sections=[section('marketplace','Marketplace'),section('marketplace_transition','Marketplace',true,true,'transition'),section('warehouse','Warehouse',false,false),section('warehouse_operations','Warehouse',true,false,'inventory')];
 const saved=[];
 globalThis.mcpFixtureClient={get:async()=>({data:{sections,connections:[],url:'https://synthetic.invalid/mcp'}}),post:async(path,body)=>{saved.push(body);return {data:{token:'synthetic-key',url:'https://synthetic.invalid/mcp',connection:{id:'fixture'}}};}};
 context.after(()=>delete globalThis.mcpFixtureClient);
 const Card=await compile('../src/components/marketplace/McpMarketplaceCard.jsx');
 const ui=await mount(context,Card,{},async()=>{throw Error('Network forbidden');});
 await ui.click(byText(ui.body,'button','Настроить MCP'));
 const get=text=>byText(ui.body,'label',text).querySelector('input');
 await ui.click(byText(ui.body,'button','Выбрать все для чтения'));
 assert.equal(get('Просмотр состояния маркетплейса').checked,true);
 assert.equal(get('Склад, остатки, партии').checked,true);
 assert.equal(get('Подключать, активировать').checked,false);
 assert.equal(get('Проводить приход').checked,false);
 await ui.click(get('Склад, остатки, партии'));
 await ui.click(get('Проводить приход'));
 assert.equal(get('Склад, остатки, партии').checked,true);
 await ui.click(get('Склад, остатки, партии'));
 assert.equal(get('Проводить приход').checked,false);
 await ui.click(get('Просмотр состояния маркетплейса'));
 await ui.click(get('Подключать, активировать'));
 assert.equal(get('Просмотр состояния маркетплейса').checked,true);
 await ui.click(get('Проводить приход'));
 assert.equal(get('Склад, остатки, партии').checked,true);
 assert.match(ui.body.textContent,/реальные операции склада/);
 await ui.change(ui.body.querySelector('input[placeholder]'),'Synthetic warehouse');
 const submit=byText(ui.body,'button','Создать ключ');
 assert.ok(submit.disabled);
 await ui.click(get('Я разрешаю этому подключению'));
 assert.equal(submit.disabled,false);
 await ui.click(submit);
 assert.deepEqual(new Set(saved[0].sections),new Set(['marketplace','marketplace_transition','warehouse','warehouse_operations']));
});
