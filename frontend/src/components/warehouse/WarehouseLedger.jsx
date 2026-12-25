import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, handleApiError } from '../../api/config';
import { canAction } from '../../utils/permissions';
import PagePanel from '../common/PagePanel';
import PanelHeader from '../common/PanelHeader';
import Modal from '../modals/Modal';
import { inputClasses, selectClasses, labelClasses, buttonPrimaryClasses, buttonSecondaryClasses, tableClasses, tableCellClasses, tableHeaderClasses } from '../modals/modalUtils';

const titles = {stock:'Остатки', receipt:'Поступление', writeoff:'Списание', transfer:'Перемещение', inventory:'Инвентаризация', attention:'Требует внимания', history:'История операций', reports:'Отчёты', settings:'Склады и поставщики'};
const operationNames = {receipt:'Поступление', opening:'Начальный остаток', writeoff:'Списание', transfer:'Перемещение', inventory:'Инвентаризация', consumption:'Расход на пациента', reverse:'Возврат'};
const localDate = () => new Date(Date.now()+5*3600000).toISOString().slice(0,10);
const format = value => Number(value || 0).toLocaleString('ru-RU',{maximumFractionDigits:9});
const money = value => Number(value || 0).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₸';
const clinicalLabel=c=>[c.patient_name,c.appointment_date&&[c.appointment_date,c.appointment_time].filter(Boolean).join(' '),c.doctor_name||c.doctor_id,c.service_name].filter(Boolean).join(' · ');
const Btn = ({children,...props}) => <button type="button" className={buttonSecondaryClasses} {...props}>{children}</button>;
const Field = ({label,children}) => <label className="block min-w-0"><span className={labelClasses}>{label}</span>{React.cloneElement(children,{"aria-label":label})}</label>;
const Select = ({children,...props}) => <select className={selectClasses} {...props}>{children}</select>;
const Input = props => <input className={inputClasses} {...props}/>;
const Table = ({heads,children}) => <div className="overflow-x-auto"><table className={tableClasses}><thead className={tableHeaderClasses}><tr>{heads.map(h=><th key={h} className={tableCellClasses}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;
const Cell = ({children}) => <td className={tableCellClasses}>{children}</td>;
const statusText={ok:'В наличии',low:'Мало',none:'Нет доступных'};
const blankLine=()=>({material_id:'',quantity:'',pack_size:'1',purchase_unit:'',purchase_price:'',batch:'',expiry:'',lot_id:'',expected_quantity:'0'});
const blankForm=(kind,location)=>({kind,location_id:location||'',target_location_id:'',supplier_id:'',date:localDate(),reason:'',comment:'',employee:'',lines:[blankLine()]});

function OperationForm({kind,data,submit,busy,location,close}) {
  const [form,setForm]=useState(()=>blankForm(kind,location));
  const [materialQuery,setMaterialQuery]=useState("");
  const set=(key,value)=>setForm(old=>({...old,[key]:value}));
  const update=(i,key,value)=>setForm(old=>({...old,lines:old.lines.map((l,index)=>{
    if(index!==i)return l;
    if(key==='material_id'){
      const material=data.materials.find(m=>m.id===value);
      return {...blankLine(),material_id:value,purchase_unit:material?.unit||'',expected_quantity:rowAt(value,old.location_id)?.quantity||'0'};
    }
    return {...l,[key]:value};
  })}));
  const rowAt=(mid,loc)=>data.rows.find(r=>r.material_id===mid&&r.location_id===loc);
  const changeLocation=loc=>setForm(old=>({...old,location_id:loc,lines:old.lines.map(l=>({...l,lot_id:'',expected_quantity:rowAt(l.material_id,loc)?.quantity||'0'}))}));
  const isReceipt=['receipt','opening'].includes(kind);
  const send=e=>{
    e.preventDefault();
    const command={kind,location_id:form.location_id,comment:form.comment,lines:form.lines.map(l=>{
      const line={material_id:l.material_id,quantity:l.quantity};
      if(isReceipt)Object.assign(line,{pack_size:l.pack_size,purchase_unit:l.purchase_unit,purchase_price:l.purchase_price,batch:l.batch,expiry:l.expiry||null});
      if(kind==='inventory')Object.assign(line,{expected_quantity:l.expected_quantity,...(Number(l.quantity)>Number(l.expected_quantity)?{purchase_price:l.purchase_price,batch:l.batch,expiry:l.expiry||null}:{})});
      if(kind==='writeoff'&&l.lot_id)line.lot_id=l.lot_id;
      return line;
    })};
    if(kind==='receipt')Object.assign(command,{supplier_id:form.supplier_id,date:form.date});
    if(kind==='transfer')command.target_location_id=form.target_location_id;
    if(kind==='writeoff')Object.assign(command,{reason:form.reason,employee:form.employee});
    submit(command);
  };
  return <form onSubmit={send} className="space-y-4">
    <div className="grid gap-3 md:grid-cols-3">
      <Field label="Склад"><Select required value={form.location_id} onChange={e=>changeLocation(e.target.value)}><option value="">Выберите склад</option>{data.locations.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
      {kind==='receipt'&&<><Field label="Поставщик"><Select required value={form.supplier_id} onChange={e=>set('supplier_id',e.target.value)}><option value="">Выберите</option>{data.suppliers.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field><Field label="Дата поступления"><Input required type="date" max={localDate()} value={form.date} onChange={e=>set('date',e.target.value)}/></Field></>}
      {kind==='transfer'&&<Field label="Куда"><Select required value={form.target_location_id} onChange={e=>set('target_location_id',e.target.value)}><option value="">Выберите</option>{data.locations.filter(l=>l.id!==form.location_id).map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>}
      {kind==='writeoff'&&<><Field label="Причина"><Select required value={form.reason} onChange={e=>set('reason',e.target.value)}><option value="">Выберите</option>{data.reasons.filter(r=>r!=='Использовано на пациента').map(r=><option key={r}>{r}</option>)}</Select></Field><Field label="Сотрудник (необязательно)"><Input value={form.employee} onChange={e=>set('employee',e.target.value)}/></Field></>}
    </div>
    {kind==='opening'&&<p className="text-sm text-curai-muted">Только подтверждённые количества и закупочные цены. Старые цифры не переносятся автоматически.</p>}
    {kind==='inventory'&&<p className="text-sm text-curai-muted">Введите фактическое количество. Система запишет разницу в журнал. Если остаток изменился во время пересчёта, потребуется обновить форму.</p>}
    <Field label="Найти материал"><Input placeholder="Поиск по названию" value={materialQuery} onChange={e=>setMaterialQuery(e.target.value)}/></Field>
    {form.lines.map((line,i)=>{
      const m=data.materials.find(m=>m.id===line.material_id), row=rowAt(line.material_id,form.location_id);
      const surplus=kind==='inventory'&&Number(line.quantity)>Number(line.expected_quantity);
      return <div key={i} className="rounded-md border border-curai-border p-3 space-y-3 bg-curai-surface">
        <div className="grid gap-3 md:grid-cols-4 items-end">
          <Field label="Материал"><Select required value={line.material_id} onChange={e=>update(i,'material_id',e.target.value)}><option value="">Выберите</option>{data.materials.filter(m=>(m.is_active||!isReceipt)&&(m.id===line.material_id||m.name.toLowerCase().includes(materialQuery.toLowerCase()))).map(m=><option key={m.id} value={m.id}>{m.name} · {m.unit}</option>)}</Select></Field>
          {kind==='inventory'&&<Field label="По системе"><Input readOnly value={format(line.expected_quantity)+' '+(m?.unit||'')}/></Field>}
          <Field label={isReceipt?'Количество упаковок':kind==='inventory'?'Фактически':'Количество ('+(m?.unit||'ед.')+')'}><Input required type="number" min={['inventory','opening'].includes(kind)?'0':'0.000000001'} step="any" value={line.quantity} onChange={e=>update(i,'quantity',e.target.value)}/></Field>
          {isReceipt&&<><Field label="Единица закупки"><Select required value={line.purchase_unit} onChange={e=>update(i,'purchase_unit',e.target.value)}><option value="">Выберите</option>{[...new Set([...data.units,m?.unit,line.purchase_unit].filter(Boolean))].map(u=><option key={u}>{u}</option>)}</Select></Field><Field label={'В упаковке ('+(m?.unit||'ед.')+')'}><Input required type="number" min="0.000000001" step="any" value={line.pack_size} onChange={e=>update(i,'pack_size',e.target.value)}/></Field></>}
          {(isReceipt||surplus)&&<Field label={surplus?'Цена единицы, ₸':'Цена упаковки, ₸'}><Input required={kind!=='opening'||Number(line.quantity)>0} type="number" min="0" step="any" value={line.purchase_price} onChange={e=>update(i,'purchase_price',e.target.value)}/></Field>}
          {(isReceipt||surplus)&&<><Field label="Партия (необязательно)"><Input value={line.batch} onChange={e=>update(i,'batch',e.target.value)}/></Field><Field label="Годен до"><Input type="date" value={line.expiry} onChange={e=>update(i,'expiry',e.target.value)}/></Field></>}
          {kind==='writeoff'&&<Field label="Партия (если нужна)"><Select value={line.lot_id} onChange={e=>update(i,'lot_id',e.target.value)}><option value="">Автоматически</option>{row?.lots.map(l=><option key={l.id} value={l.id}>{l.batch||l.received_date} · {format(l.quantity)} {m?.unit}{l.expired?' · просрочено':''}</option>)}</Select></Field>}
          {kind==='inventory'&&<span className="text-sm">Разница: {line.quantity===''?'—':format(Number(line.quantity)-Number(line.expected_quantity))}</span>}
          {kind==='writeoff'||kind==='transfer'?<span className="text-sm">Остаток: {format(row?.quantity)} {m?.unit}</span>:null}
          {isReceipt&&<span className="text-sm">Поступит: {format(Number(line.quantity)*Number(line.pack_size))} {m?.unit}<br/>Сумма: {money(Number(line.quantity)*Number(line.purchase_price))}</span>}
          {form.lines.length>1&&<Btn disabled={busy} onClick={()=>setForm(old=>({...old,lines:old.lines.filter((_,index)=>index!==i)}))}>Убрать строку</Btn>}
        </div>
      </div>;
    })}
    <Btn disabled={busy||form.lines.length>=200} onClick={()=>setForm(old=>({...old,lines:[...old.lines,blankLine()]}))}>+ Материал</Btn>
    <Field label="Комментарий"><Input required={kind==='opening'} value={form.comment} onChange={e=>set('comment',e.target.value)}/></Field>
    <div className="flex gap-2"><button className={buttonPrimaryClasses} disabled={busy} type="submit">{busy?'Проводим…':'Подтвердить операцию'}</button>{close&&<Btn onClick={close}>Отмена</Btn>}</div>
  </form>;
}

function Setup({data,submit,busy,user}) {
  const [kind,setKind]=useState('supplier'),[name,setName]=useState(''),[room,setRoom]=useState(''),[contact,setContact]=useState('');
  const settings=canAction(user,'system_settings');
  return <div className="space-y-5">
    {data.can_manage&&canAction(user,'warehouse_edit')&&<form className="grid md:grid-cols-4 gap-3 items-end" onSubmit={async e=>{e.preventDefault();if(await submit({kind,name,...(kind==='location'?{room_id:room||null}:kind==='supplier'?{contact}:{})})){setName('');setRoom('');setContact('');}}}>
      <Field label="Создать"><Select value={kind} onChange={e=>setKind(e.target.value)}><option value="supplier">Поставщик</option>{settings&&<><option value="location">Склад</option><option value="unit">Единица измерения</option></>}</Select></Field>
      <Field label="Название"><Input value={name} required onChange={e=>setName(e.target.value)}/></Field>
      {kind==='location'&&<Field label="Кабинет"><Select value={room} onChange={e=>setRoom(e.target.value)}><option value="">Общий склад</option>{data.rooms.filter(r=>!data.locations.some(l=>l.room_id===r.id)).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>}
      {kind==='supplier'&&<Field label="Контакт"><Input value={contact} onChange={e=>setContact(e.target.value)}/></Field>}
      <button type="submit" disabled={busy} className={buttonPrimaryClasses}>Добавить</button>
    </form>}
    <h3 className="font-semibold">Склады</h3><Table heads={['Название','Кабинет']}>{data.locations.map(l=><tr key={l.id}><Cell>{l.name}</Cell><Cell>{data.rooms.find(r=>r.id===l.room_id)?.name||(l.room_id?'Кабинет':'Общий склад')}</Cell></tr>)}</Table>
    <h3 className="font-semibold">Поставщики</h3><Table heads={['Название','Контакт']}>{data.suppliers.map(l=><tr key={l.id}><Cell>{l.name}</Cell><Cell>{l.contact||'—'}</Cell></tr>)}</Table>
    <h3 className="font-semibold">Единицы измерения</h3><div className="flex flex-wrap gap-2">{data.units.map(u=><span key={u} className="border border-curai-border rounded px-2 py-1">{u}</span>)}</div>
  </div>;
}

export default function WarehouseLedger({view,user,onNavigate}) {
  const [data,setData]=useState(null),[error,setError]=useState(''),[success,setSuccess]=useState(''),[busy,setBusy]=useState(false),[query,setQuery]=useState(''),[location,setLocation]=useState(''),[category,setCategory]=useState(''),[from,setFrom]=useState(''),[to,setTo]=useState(''),[type,setType]=useState(''),[supplier,setSupplier]=useState(''),[doctor,setDoctor]=useState(''),[report,setReport]=useState('material'),[selected,setSelected]=useState(null),[opening,setOpening]=useState(false),[reverse,setReverse]=useState(null),[detail,setDetail]=useState(null),[comment,setComment]=useState(''),[version,setVersion]=useState(0);
  const retry=useRef(new Map());
  const refresh=async()=>{try{const r=await apiClient.get('/warehouse/state');setData(r.data);return true;}catch(e){setError(handleApiError(e));return false;}};
  useEffect(()=>{refresh();},[]);
  useEffect(()=>{setSelected(null);setOpening(false);setReverse(null);setDetail(null);setError('');setSuccess('');},[view]);
  const submit=async command=>{
    if(busy)return false;
    const key=JSON.stringify(command);
    const operation_id=retry.current.get(key)||crypto.randomUUID();
    retry.current.set(key,operation_id);setBusy(true);setError('');setSuccess('');
    try{
      await apiClient.post('/warehouse/commands',{...command,operation_id});
      retry.current.delete(key);setVersion(v=>v+1);setOpening(false);setReverse(null);
      setSuccess('Операция подтверждена и записана в историю.');await refresh();return true;
    }catch(e){setError(handleApiError(e));return false;}finally{setBusy(false);}
  };
  const rows=(data?.rows||[]).filter(r=>(!location||r.location_id===location)&&(!category||r.category===category)&&r.name.toLowerCase().includes(query.toLowerCase()));
  const history=(data?.history||[]).filter(e=>(!location||e.location_id===location||e.target_location_id===location)&&(!from||e.date>=from)&&(!to||e.date<=to)&&(!type||e.kind===type)&&(!supplier||e.supplier_id===supplier)&&(!doctor||e.clinical?.doctor_id===doctor)&&(!query||e.changes.some(c=>c.material_name.toLowerCase().includes(query.toLowerCase()))));
  const totals=useMemo(()=>{
    const map=new Map();
    for(const e of history){
      const consumption=['consumption','writeoff','reverse'].includes(e.kind);
      if(!consumption&&report!=='movement')continue;
      if(['doctor','service','visit','procedure'].includes(report)&&!e.clinical)continue;
      if(['visit','procedure'].includes(report)&&!e.clinical?.appointment_id)continue;
      for(const c of e.changes){
        if(location&&c.location_id!==location)continue;
        if(query&&!c.material_name.toLowerCase().includes(query.toLowerCase()))continue;
        if(category&&data?.materials.find(m=>m.id===c.material_id)?.category!==category)continue;
        const detailReport=['visit','procedure'].includes(report);
        const label=report==='doctor'?(e.clinical.doctor_name||e.clinical.doctor_id):report==='service'?(e.clinical.service_name||e.clinical.service_id):detailReport?(clinicalLabel(e.clinical)+(report==='procedure'&&e.clinical.occurrence_id?' · '+String(e.clinical.occurrence_id).slice(0,8):'')):c.material_name;
        const group=report==='visit'?e.clinical.appointment_id:report==='procedure'?(e.clinical.key||e.clinical.event_id||e.clinical.appointment_id+':'+e.clinical.service_id):label;
        const key=JSON.stringify([group,detailReport?e.clinical.service_id:null,c.material_id,c.unit]);
        const r=map.get(key)||{label,group,clinical:detailReport?e.clinical:null,material:c.material_name,unit:c.unit,quantity:0,cost:0,incoming:0,outgoing:0};
        r.quantity-=Number(c.quantity);r.cost-=Number(c.cost||0);if(Number(c.quantity)>0)r.incoming+=Number(c.quantity);else r.outgoing-=Number(c.quantity);map.set(key,r);
      }
    }
    return [...map.values()];
  },[history,report,location,query,category,data]);
  const detailTotals=useMemo(()=>{const grouped=new Map();for(const row of totals){if(!row.clinical)continue;const c=row.clinical;const prior=grouped.get(row.group)||{label:report==='visit'?clinicalLabel({...c,service_name:null}):row.label,cost:0};prior.cost+=row.cost;grouped.set(row.group,prior);}return [...grouped.values()];},[totals,report]);
  if(!data)return <PagePanel><div className="p-5">{error||'Загрузка склада…'} {error&&<Btn onClick={refresh}>Повторить</Btn>}</div></PagePanel>;
  const canEdit=canAction(user,'warehouse_view','warehouse_edit'),isOperation=['receipt','writeoff','transfer','inventory'].includes(view);
  const canOperate=data.mode==='active'&&canEdit&&(data.can_manage||view==='writeoff');
  const name=id=>data.locations.find(l=>l.id===id)?.name||id;
  const shownRows=view==='attention'?rows.filter(r=>Number(r.shortage)>0||r.lots.some(l=>l.expired||l.expiring)):rows;
  return <PagePanel>
    <PanelHeader title={titles[view]||titles.stock} subtitle="Партионный учёт · каждое изменение сохраняется в журнале" onAction={refresh} actionLabel="Обновить"/>
    <div className="p-5 space-y-4">
      {error&&<div role="alert" className="bg-curai-negativeBg text-curai-negative rounded p-3">{error}</div>}{success&&<div role="status" className="bg-curai-positiveBg text-curai-positive rounded p-3">{success}</div>}
      {view==='stock'&&data.legacy.length>0&&<div className="bg-curai-warningBg border border-curai-warning p-3 rounded text-sm"><strong>Требуется сверка начальных остатков.</strong> Старые недостоверные цифры не считаются партиями. {data.legacy.length} карточек: {data.legacy.map(m=>m.name+' ('+format(m.balance)+' '+m.unit+')').join(', ')}. {canEdit&&data.can_manage&&<Btn onClick={()=>setOpening(true)}>Ввести подтверждённый остаток</Btn>}</div>}
      {view==='stock'&&canEdit&&<div className="flex flex-wrap gap-2">
        {data.mode==='active'&&data.can_manage&&<button type="button" className={buttonPrimaryClasses} onClick={()=>onNavigate?.('warehouse-receipt')}>+ Поступление</button>}
        {data.mode==='active'&&<Btn onClick={()=>onNavigate?.('warehouse-writeoff')}>− Списание</Btn>}
        {data.can_manage&&<>{data.mode==='active'&&<><Btn onClick={()=>onNavigate?.('warehouse-transfer')}>Переместить</Btn><Btn onClick={()=>onNavigate?.('warehouse-inventory')}>Инвентаризация</Btn></>}<Btn onClick={()=>setOpening(true)}>Начальный остаток</Btn></>}
      </div>}
      {view==='settings'?<Setup data={data} submit={submit} busy={busy} user={user}/>:isOperation?(canOperate?<OperationForm key={view+version} kind={view} data={data} submit={submit} busy={busy} location={location}/>:<p>Недостаточно прав для проведения операции.</p>):
      <>
        <div className="flex flex-wrap gap-2 items-end">
          <Field label="Поиск"><Input value={query} placeholder="Название материала" onChange={e=>setQuery(e.target.value)}/></Field>
          <Field label="Склад"><Select value={location} onChange={e=>setLocation(e.target.value)}><option value="">Все доступные</option>{data.locations.map(l=><option value={l.id} key={l.id}>{l.name}</option>)}</Select></Field>
          {['stock','attention','reports'].includes(view)&&<Field label="Категория"><Select value={category} onChange={e=>setCategory(e.target.value)}><option value="">Все</option>{[...new Set(data.materials.map(r=>r.category).filter(Boolean))].map(c=><option key={c}>{c}</option>)}</Select></Field>}
          {['history','reports'].includes(view)&&<><Field label="С"><Input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></Field><Field label="По"><Input type="date" value={to} onChange={e=>setTo(e.target.value)}/></Field><Field label="Операция"><Select value={type} onChange={e=>setType(e.target.value)}><option value="">Все</option>{Object.entries(operationNames).map(([k,v])=><option key={k} value={k}>{v}</option>)}</Select></Field><Field label="Поставщик"><Select value={supplier} onChange={e=>setSupplier(e.target.value)}><option value="">Все</option>{data.suppliers.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field><Field label="Врач"><Select value={doctor} onChange={e=>setDoctor(e.target.value)}><option value="">Все</option>{[...new Map(data.history.filter(e=>e.clinical).map(e=>[e.clinical.doctor_id,e.clinical.doctor_name||e.clinical.doctor_id]))].map(([id,n])=><option key={id} value={id}>{n}</option>)}</Select></Field></>}
        </div>
        {['stock','attention'].includes(view)&&<>
          {data.can_cost&&<div className="text-lg font-semibold">Стоимость отображаемых остатков: {money(shownRows.reduce((a,r)=>a+Number(r.value||0),0))}</div>}
          <Table heads={['Материал','Склад','Остаток','Ед.','Минимум','Статус','Подробнее']}>{shownRows.map(r=><tr key={r.location_id+':'+r.material_id}><Cell>{r.name}</Cell><Cell>{r.location_name}</Cell><Cell>{format(r.quantity)}{r.quantity!==r.available&&<small className="block text-curai-muted">Доступно {format(r.available)}</small>}</Cell><Cell>{r.unit}</Cell><Cell>{format(r.minimum)}</Cell><Cell><span className={r.status==='ok'?'text-curai-positive':'text-curai-negative'}>{statusText[r.status]}</span>{view==='attention'&&Number(r.shortage)>0&&<small className="block">Нужно заказать: {format(r.shortage)} {r.unit}</small>}{r.lots.some(l=>l.expiring||l.expired)&&<small className="block text-curai-negative">Проверить срок годности</small>}</Cell><Cell><Btn onClick={()=>setSelected(r)}>Партии и история</Btn></Cell></tr>)}</Table>
          {!shownRows.length&&<p className="text-curai-muted">Нет материалов по выбранным фильтрам.</p>}
        </>}
        {view==='history'&&<Table heads={['Дата','Операция','Склад','Сотрудник','Материалы','Действие']}>{history.map(e=><tr key={e._id}><Cell>{e.date}<small className="block">{new Date(e.recorded_at).toLocaleTimeString('ru-RU')}</small></Cell><Cell>{operationNames[e.kind]} #{e._id}{e.reason&&<small className="block">{e.reason}</small>}</Cell><Cell>{name(e.location_id)}{e.target_location_id&&' → '+name(e.target_location_id)}</Cell><Cell>{e.actor_name}</Cell><Cell>{e.changes.map((c,i)=><div key={i}>{c.material_name}: {Number(c.quantity)>0?'+':''}{format(c.quantity)} {c.unit}{c.balance_after!=null&&<small className="block text-curai-muted">Остаток после: {format(c.balance_after)} {c.unit}</small>}</div>)}{e.comment&&<small>{e.comment}</small>}{e.clinical&&<small className="block">{e.clinical.service_name}</small>}</Cell><Cell><div className="flex flex-wrap gap-2"><Btn onClick={()=>setDetail(e)}>Подробнее</Btn>{canEdit&&data.can_manage&&canAction(user,'warehouse_delete')&&['writeoff','consumption'].includes(e.kind)&&!data.history.some(x=>x.original_id===e._id)&&<Btn onClick={()=>{setReverse(e);setComment('');}}>Отменить списание</Btn>}</div></Cell></tr>)}</Table>}
        {view==='reports'&&<><Field label="Группировка расхода"><Select value={report} onChange={e=>setReport(e.target.value)}><option value="material">Материалы</option><option value="movement">Движение материалов</option><option value="doctor">Врачи</option><option value="service">Услуги</option>{data.can_patient_details&&<><option value="visit">Конкретные приёмы</option><option value="procedure">Выполненные процедуры</option></>}</Select></Field>{data.can_cost&&detailTotals.length>0&&<div className="space-y-2"><h3 className="font-semibold">Итого по {report==="visit"?"приёмам":"процедурам"}</h3><Table heads={["Пациент · приём · врач","Себестоимость материалов"]}>{detailTotals.map((r,i)=><tr key={i}><Cell>{r.label}</Cell><Cell>{money(r.cost)}</Cell></tr>)}</Table><h3 className="font-semibold">Детализация по материалам</h3></div>}<Table heads={[report==='doctor'?'Врач':report==='service'?'Услуга':['visit','procedure'].includes(report)?'Пациент · приём · услуга':'Материал','Материал / ед.',...(report==='movement'?['Приход','Расход','Изменение']:['Расход с учётом возвратов']),...(data.can_cost?[report==='movement'?'Изменение стоимости':'Себестоимость']:[])]}>{totals.map((r,i)=><tr key={i}><Cell>{r.label}</Cell><Cell>{r.material} · {r.unit}</Cell>{report==="movement"?<><Cell>{format(r.incoming)}</Cell><Cell>{format(r.outgoing)}</Cell><Cell>{format(-r.quantity)}</Cell></>:<Cell>{format(r.quantity)}</Cell>}{data.can_cost&&<Cell>{money(report==="movement"?-r.cost:r.cost)}</Cell>}</tr>)}</Table>{data.can_cost&&<p className="font-semibold">{report==="movement"?"Изменение стоимости":"Итого расход"}: {money(totals.reduce((s,r)=>s+(report==="movement"?-r.cost:r.cost),0))}</p>}<p className="text-sm text-curai-muted">Отчёт показывает материальные затраты, не полную прибыль услуги. Остатки на сегодня и просроченные партии — в соответствующих разделах.</p></>}
      </>}
    </div>
    {selected&&<Modal show={true} onClose={()=>setSelected(null)} title={selected.name+' · '+selected.location_name}><div className="space-y-4 p-3"><p>Остаток {format(selected.quantity)} {selected.unit}</p><Table heads={['Партия','Поступила','Годен до','Остаток',...(data.can_cost?['Цена за ед.','Стоимость']:[])]}>{selected.lots.map(l=><tr key={l.id}><Cell>{l.batch||'—'}</Cell><Cell>{l.received_date}</Cell><Cell>{l.expiry||'—'} {l.expired?'Просрочено':l.expiring?'Срок истекает':''}</Cell><Cell>{format(l.quantity)}</Cell>{data.can_cost&&<><Cell>{money(l.unit_cost)}</Cell><Cell>{money(l.value)}</Cell></>}</tr>)}</Table><h4 className="font-semibold">История</h4>{data.history.filter(e=>e.changes.some(c=>c.material_id===selected.material_id&&c.location_id===selected.location_id)).map(e=><p key={e._id}>{e.date} · {operationNames[e.kind]} #{e._id} · {e.actor_name} · {format(e.changes.filter(c=>c.material_id===selected.material_id&&c.location_id===selected.location_id).reduce((s,c)=>s+Number(c.quantity),0))} {selected.unit} · остаток после: {format(e.changes.filter(c=>c.material_id===selected.material_id&&c.location_id===selected.location_id).at(-1)?.balance_after)} {selected.unit}</p>)}</div></Modal>}
    {detail&&<Modal show={true} onClose={()=>setDetail(null)} title={operationNames[detail.kind]+' №'+detail._id}><div className="space-y-3">
      <p>Дата: {detail.date} · Ответственный: {detail.actor_name}</p><p>Склад: {name(detail.location_id)}{detail.target_location_id&&' → '+name(detail.target_location_id)}</p>
      {detail.supplier_id&&<p>Поставщик: {data.suppliers.find(s=>s.id===detail.supplier_id)?.name||detail.supplier_id}</p>}
      {detail.clinical&&<p>Услуга: {detail.clinical.service_name} · Врач: {detail.clinical.doctor_name||detail.clinical.doctor_id}{detail.clinical.patient_name&&' · Пациент: '+detail.clinical.patient_name}{detail.clinical.appointment_id&&<small className="block text-curai-muted">Приём: {detail.clinical.appointment_id}</small>}</p>}
      {detail.comment&&<p>Комментарий: {detail.comment}</p>}
      <Table heads={['Материал','Партия','Склад','Количество','Остаток после',...(data.can_cost?['Цена за ед.','Стоимость движения']:[])]}>{detail.changes.map((c,i)=>{const lot=data.history.flatMap(e=>e.lots||[]).find(l=>l.id===c.lot_id);return <tr key={i}><Cell>{c.material_name}</Cell><Cell>{lot?.batch||lot?.received_date||c.lot_id}</Cell><Cell>{name(c.location_id)}</Cell><Cell>{format(c.quantity)} {c.unit}</Cell><Cell>{c.balance_after==null?"—":format(c.balance_after)+" "+c.unit}</Cell>{data.can_cost&&<><Cell>{money(c.unit_cost)}</Cell><Cell>{money(c.cost)}</Cell></>}</tr>;})}</Table>
      {detail.counts&&<Table heads={['Материал','По системе','Фактически','Разница']}>{detail.counts.map((c,i)=><tr key={i}><Cell>{data.materials.find(m=>m.id===c.material_id)?.name||c.material_id}</Cell><Cell>{format(c.expected)}</Cell><Cell>{format(c.actual)}</Cell><Cell>{format(c.difference)}</Cell></tr>)}</Table>}
    </div></Modal>}
    {opening&&<Modal show={true} onClose={()=>setOpening(false)} title="Начальный остаток"><OperationForm kind="opening" data={data} submit={submit} busy={busy} location={location} close={()=>setOpening(false)}/>{error&&<p className="text-curai-negative">{error}</p>}</Modal>}
    {reverse&&<Modal show={true} onClose={()=>setReverse(null)} title={'Отмена списания #'+reverse._id}><form onSubmit={e=>{e.preventDefault();submit({kind:'reverse',location_id:reverse.location_id,original_id:reverse._id,comment});}} className="space-y-3"><p>Возврат в исходные партии. Первоначальная запись останется в журнале.</p><Field label="Причина"><Input required value={comment} onChange={e=>setComment(e.target.value)}/></Field><button type="submit" className={buttonPrimaryClasses} disabled={busy}>Подтвердить возврат</button>{error&&<p className="text-curai-negative">{error}</p>}</form></Modal>}
  </PagePanel>;
}
