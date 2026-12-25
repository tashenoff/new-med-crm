import React, {useState,useRef} from 'react';
import Modal from '../../modals/Modal';
import { inputClasses, selectClasses, buttonPrimaryClasses, buttonSecondaryClasses } from '../../modals/modalUtils';

const keyOf=o=>o.source==='appointment'?'visit:'+o.service_id:(o.plan_id||'')+':'+o.event_id;
const defaults=o=>Object.fromEntries((o?.norms||[]).map(n=>[n.material_id,n.quantity]));

export default function ClinicalConsumption({planId,options,onClose,blocked=null,requireSelection=false}) {
  const [items,setItems]=useState(options);
  const [selectedKey,setSelectedKey]=useState(!requireSelection&&options[0]?keyOf(options[0]):'');
  const [appointment,setAppointment]=useState(!requireSelection&&options[0]?.visits?.length===1?options[0].visits[0].id:'');
  const [quantities,setQuantities]=useState(()=>defaults(requireSelection?null:options[0]));
  const [extras,setExtras]=useState([]);
  const [performed,setPerformed]=useState(false);
  const [extraSearch,setExtraSearch]=useState(''),[serviceSearch,setServiceSearch]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  const retry=useRef(new Map());
  const selected=items.find(o=>keyOf(o)===selectedKey);
  const visit=selected?.visits.find(v=>v.id===appointment);
  const norms=selected?.norms||[];
  const rows=[...norms,...extras];
  const extraChoices=(selected?.materials||[]).filter(m=>!rows.some(r=>r.material_id===m.material_id)&&m.name.toLowerCase().includes(extraSearch.toLowerCase()));
  function select(id,collection=items){
    const item=collection.find(o=>keyOf(o)===id);
    setSelectedKey(id);setAppointment(item?.visits?.length===1?item.visits[0].id:'');
    setQuantities(defaults(item));setExtras([]);setPerformed(false);setError('');
  }
  function add(mid){
    const m=extraChoices.find(m=>m.material_id===mid);if(!m)return;
    setExtras(old=>[...old,{...m,extra:true}]);setQuantities(old=>({...old,[mid]:'1'}));setExtraSearch('');
  }
  function remove(mid){
    setExtras(old=>old.filter(m=>m.material_id!==mid));setQuantities(old=>{const next={...old};delete next[mid];return next;});
  }
  async function save(e){
    e.preventDefault();if(!selected||!visit||busy||!performed)return;
    const isVisit=selected.source==='appointment';
    const path=isVisit?'/warehouse/clinical/appointments/'+encodeURIComponent(visit.id)+'/consume':'/warehouse/clinical/'+encodeURIComponent(selected.plan_id||planId)+'/consume';
    const body={...(isVisit?{service_id:selected.service_id}:{event_id:selected.event_id,appointment_id:appointment}),
                performed:true,lines:rows.map(n=>({material_id:n.material_id,quantity:quantities[n.material_id]}))};
    const key=path+JSON.stringify(body),operation_id=retry.current.get(key)||crypto.randomUUID();retry.current.set(key,operation_id);
    setBusy(true);setError('');setSuccess('');
    try{
      const {apiClient}=await import('../../../api/config');
      const {data:receipt}=await apiClient.post(path,{...body,operation_id});
      const delta={};for(const c of receipt.changes||[])delta[c.material_id]=(delta[c.material_id]||0)+Number(c.quantity||0);
      const remaining=items.filter(i=>keyOf(i)!==selectedKey&&!(i.service_id===selected.service_id&&
        (i.source==='appointment'||isVisit)&&i.visits.some(v=>v.id===visit.id))).map(i=>({...i,visits:i.visits.map(v=>v.location_id!==visit.location_id?v:{...v,available:Object.fromEntries(Object.entries(v.available||{}).map(([k,q])=>[k,Math.max(0,Number(q)+(delta[k]||0))]))})}));
      setItems(remaining);select(!requireSelection&&remaining[0]?keyOf(remaining[0]):'',remaining);
      setSuccess(rows.some(n=>Number(quantities[n.material_id])>0)?'Фактический расход подтверждён. Остатки обновлены.':'Фактический расход: материалов не использовано.');
    }catch(e){setError(typeof e.response?.data?.detail==='string'?e.response.data.detail:e.message);}finally{setBusy(false);}
  }
  return <Modal show={true} title="Расход материалов на пациента" onClose={()=>!busy&&onClose()} onKeyDown={e=>{if(e.key==="Escape"){e.stopPropagation();if(!busy)onClose();}}} size="max-w-3xl">
    <div className="space-y-4">
      <p className="text-sm text-curai-muted">Укажите действительно использованные материалы. Оплата сама по себе не списывает материалы. Можно добавить материалы сверх норматива или отметить отсутствие расхода.</p>
      {blocked&&<p role="alert" className="bg-curai-warningBg rounded p-3 text-sm">{blocked}</p>}
      {success&&<p role="status" className="text-curai-positive">{success}</p>}
      {error&&<p role="alert" className="text-curai-negative">{error}</p>}
      {!items.length?<p>{blocked?'Расход пока недоступен.':'Нет процедур с неподтверждённым расходом.'}</p>:<form className="space-y-3" onSubmit={save}>
        {items.length>5&&<label className="block text-sm">Найти услугу<input className={inputClasses} value={serviceSearch} onChange={e=>setServiceSearch(e.target.value)} placeholder="Название услуги"/></label>}
        <label className="block text-sm">Выполненная процедура<select className={selectClasses} aria-label="Выполненная процедура" value={selectedKey} onChange={e=>select(e.target.value)}>{requireSelection&&<option value="">Выберите фактически оказанную услугу</option>}{items.filter(o=>keyOf(o)===selectedKey||o.service_name.toLowerCase().includes(serviceSearch.toLowerCase())).map((o,i)=><option key={keyOf(o)} value={keyOf(o)}>{o.service_name}{o.source==='appointment'?' · расход по приёму':o.completion_source==='full_payment'?' · отметка по оплате':' · процедура плана'}{o.occurred_at?' · '+String(o.occurred_at).slice(0,10):''} #{i+1}</option>)}</select></label>
        {selected?.completion_source==='full_payment'&&<p className="text-sm bg-curai-warningBg rounded p-2">Процедура отмечена по полной оплате. Подтвердите расход только после действительного оказания.</p>}
        {selected?.source==='appointment'&&<p className="text-sm text-curai-muted">Расход по этой услуге учитывается суммарно за приём. Повторное списание из плана лечения будет заблокировано.</p>}
        <label className="block text-sm">Фактический приём и склад кабинета<select className={selectClasses} aria-label="Фактический приём и склад кабинета" required value={appointment} onChange={e=>{setAppointment(e.target.value);setPerformed(false);}}><option value="">Выберите приём</option>{selected?.visits.map(a=><option key={a.id} value={a.id}>{a.date} {a.time} · {a.location_name}{a.linked?' · связан с планом':''}</option>)}</select></label>
        {selected&&!selected.visits.length&&<p className="bg-curai-warningBg p-2 rounded text-sm">{selected?.already_recorded_visits?.length?'Расход по этому приёму уже проведён из календаря. Повторная запись не допускается.':'Не найден фактический приём этого врача с настроенным складом кабинета.'}</p>}
        {rows.length>0?<div className="border border-curai-border rounded-md divide-y divide-curai-border">{rows.map(n=><div key={n.material_id} className="p-3 grid md:grid-cols-2 gap-2 items-center"><div className="text-sm font-medium">{n.name}<small className="block text-curai-muted">{n.extra?'Дополнительный материал':'Норматив: '+n.quantity+' '+n.unit}{visit&&' · Доступно: '+(visit.available?.[n.material_id]||0)+' '+n.unit}</small></div><div className="flex gap-2 items-end"><label className="text-sm flex-1">Фактически ({n.unit})<input aria-label={n.name+" — фактический расход"} className={inputClasses} required type="number" min="0" step="any" value={quantities[n.material_id]??''} onChange={e=>setQuantities(old=>({...old,[n.material_id]:e.target.value}))}/></label>{n.extra&&<button className={buttonSecondaryClasses} type="button" onClick={()=>remove(n.material_id)}>Убрать</button>}</div></div>)}</div>:<p className="text-sm text-curai-muted">Норматив отсутствует. Добавьте использованные материалы либо подтвердите, что материалов не было.</p>}
        <div className="grid sm:grid-cols-2 gap-2 items-end"><label className="block text-sm">Поиск дополнительного материала<input className={inputClasses} value={extraSearch} onChange={e=>setExtraSearch(e.target.value)}/></label><label className="block text-sm">Добавить материал<select className={selectClasses} aria-label="Добавить материал" value="" onChange={e=>add(e.target.value)}><option value="">+ Выберите материал</option>{extraChoices.map(m=><option key={m.material_id} value={m.material_id}>{m.name} · {m.unit}{visit?' · доступно '+(visit.available?.[m.material_id]||0):''}</option>)}</select></label></div>
        <label className="flex gap-2 items-start text-sm"><input type="checkbox" checked={performed} onChange={e=>setPerformed(e.target.checked)}/> Подтверждаю, что процедура фактически оказана и расход указан верно.</label>
        <button type="submit" className={buttonPrimaryClasses} disabled={!visit||busy||!performed}>{busy?'Сохраняем…':'Подтвердить фактический расход'}</button>
      </form>}
      <button type="button" className={buttonSecondaryClasses} disabled={busy} onClick={onClose}>Закрыть</button>
    </div>
  </Modal>;
}
