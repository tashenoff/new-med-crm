import React, {useState,useRef} from 'react';
import Modal from '../../modals/Modal';
import { inputClasses, selectClasses, buttonPrimaryClasses, buttonSecondaryClasses } from '../../modals/modalUtils';

export default function ClinicalConsumption({planId,options,onClose}) {
  const [items,setItems]=useState(options);
  const [eventId,setEventId]=useState(options[0]?.event_id||'');
  const [appointment,setAppointment]=useState(options[0]?.visits?.length===1?options[0].visits[0].id:'');
  const [quantities,setQuantities]=useState(()=>Object.fromEntries((options[0]?.norms||[]).map(n=>[n.material_id,n.quantity])));
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  const retry=useRef(new Map());
  const selected=items.find(o=>o.event_id===eventId);
  const visit=selected?.visits.find(v=>v.id===appointment);
  function select(id, collection=items){
    const item=collection.find(o=>o.event_id===id);
    setEventId(id);setAppointment(item?.visits?.length===1?item.visits[0].id:'');
    setQuantities(Object.fromEntries((item?.norms||[]).map(n=>[n.material_id,n.quantity])));
    setError('');
  }
  async function save(e){
    e.preventDefault();if(!selected||!visit||busy)return;
    const body={event_id:eventId,appointment_id:appointment,lines:selected.norms.map(n=>({material_id:n.material_id,quantity:quantities[n.material_id]}))};
    const key=JSON.stringify(body), operation_id=retry.current.get(key)||crypto.randomUUID();retry.current.set(key,operation_id);
    setBusy(true);setError('');setSuccess('');
    try{
      const {apiClient}=await import('../../../api/config');
      await apiClient.post('/warehouse/clinical/'+encodeURIComponent(planId)+'/consume',{...body,operation_id});
      const remaining=items.filter(i=>i.event_id!==eventId);
      setItems(remaining);select(remaining[0]?.event_id||'',remaining);setSuccess('Фактический расход подтверждён. Остатки обновлены.');
    }catch(e){setError(typeof e.response?.data?.detail==='string'?e.response.data.detail:e.message);}finally{setBusy(false);}
  }
  return <Modal show={true} title="Расход материалов на пациента" onClose={()=>!busy&&onClose()} onKeyDown={e=>{if(e.key==="Escape"){e.stopPropagation();if(!busy)onClose();}}} size="max-w-2xl">
    <div className="space-y-4">
      <p className="text-sm text-curai-muted">Укажите действительно использованные материалы. Оплата или предварительный расчёт не списывают материалы автоматически.</p>
      {success&&<p role="status" className="text-curai-positive">{success}</p>}
      {error&&<p role="alert" className="text-curai-negative">{error}</p>}
      {!items.length?<p>Нет выполненных процедур с неподтверждённым нормативом расхода.</p>:<form className="space-y-3" onSubmit={save}>
        <label className="block text-sm">Выполненная процедура<select className={selectClasses} aria-label="Выполненная процедура" value={eventId} onChange={e=>select(e.target.value)}>{items.map((o,i)=><option key={o.event_id} value={o.event_id}>{o.service_name} · {o.occurred_at?String(o.occurred_at).slice(0,10)+" · ":""}#{i+1}</option>)}</select></label>
        <label className="block text-sm">Фактический приём и склад кабинета<select className={selectClasses} aria-label="Фактический приём и склад кабинета" required value={appointment} onChange={e=>setAppointment(e.target.value)}><option value="">Выберите приём</option>{selected?.visits.map(a=><option key={a.id} value={a.id}>{a.date} {a.time} · {a.location_name}{a.linked?' · связан с планом':''}</option>)}</select></label>
        {!selected?.visits.length&&<p className="bg-curai-warningBg p-2 rounded text-sm">Не найден фактический приём этого врача с настроенным складом кабинета. Настройте склад и вернитесь к расходу из плана лечения.</p>}
        <div className="border border-curai-border rounded-md divide-y divide-curai-border">{selected?.norms.map(n=><div key={n.material_id} className="p-3 grid grid-cols-2 gap-2 items-center"><div className="text-sm font-medium">{n.name}<small className="block text-curai-muted">Норматив: {n.quantity} {n.unit}{visit&&' · Доступно: '+(visit.available[n.material_id]||0)+' '+n.unit}</small></div><label className="text-sm">Фактически ({n.unit})<input className={inputClasses} aria-label={n.name+" — фактический расход"} required type="number" min="0" step="any" value={quantities[n.material_id]??''} onChange={e=>setQuantities(old=>({...old,[n.material_id]:e.target.value}))}/></label></div>)}</div>
        <button type="submit" className={buttonPrimaryClasses} disabled={!visit||busy}>{busy?'Списываем…':'Подтвердить фактический расход'}</button>
      </form>}
      <button type="button" className={buttonSecondaryClasses} disabled={busy} onClick={onClose}>Закрыть</button>
    </div>
  </Modal>;
}
