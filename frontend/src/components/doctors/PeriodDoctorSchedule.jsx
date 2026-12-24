import React, {useEffect, useMemo, useRef, useState} from 'react';
import Modal from '../modals/Modal';
import ScheduleDoctorSelect from './ScheduleDoctorSelect';
import {inputClasses,selectClasses,buttonPrimaryClasses,buttonSecondaryClasses} from '../modals/modalUtils';
import {scheduleErrorMessage} from './scheduleValidation';

const weekdayNames=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
const dayMs=86400000;
const dateKey=date=>date.toISOString().slice(0,10);
export const monthStart=month=>month+'-01';
export const monthEnd=month=>dateKey(new Date(Date.UTC(Number(month.slice(0,4)),Number(month.slice(5,7)),0)));
export function rangeDates(from,to){
  if(!/^20[0-9]{2}-[0-9]{2}-[0-9]{2}$/.test(from)||!/^20[0-9]{2}-[0-9]{2}-[0-9]{2}$/.test(to))return[];
  const start=new Date(from+'T00:00:00Z'),end=new Date(to+'T00:00:00Z');
  if(!Number.isFinite(+start)||!Number.isFinite(+end)||dateKey(start)!==from||dateKey(end)!==to||end<start||(end-start)/dayMs>=1830)return[];
  return Array.from({length:(end-start)/dayMs+1},(_,i)=>dateKey(new Date(+start+i*dayMs)));
}
const weekday=key=>(new Date(key+'T00:00:00Z').getUTCDay()+6)%7;
function endAfterMonths(from,n){
  const d=new Date(from+'T00:00:00Z');
  const m=d.getUTCMonth()+n,day=d.getUTCDate();
  const max=new Date(Date.UTC(d.getUTCFullYear(),m+1,0)).getUTCDate();
  return dateKey(new Date(Date.UTC(d.getUTCFullYear(),m,Math.min(day,max))-dayMs));
}
const auth=()=>({Authorization:'Bearer '+localStorage.getItem('token'),'Content-Type':'application/json'});
const blank={room_id:'',start_time:'09:00',end_time:'18:00'};

export default function PeriodDoctorSchedule({api,doctors,rooms,initialDoctor='',initialMonth,onClose,onSaved}){
  const [doctor,setDoctor]=useState(initialDoctor);
  const [from,setFrom]=useState(monthStart(initialMonth));
  const [to,setTo]=useState(monthEnd(initialMonth));
  const [revision,setRevision]=useState(null);
  const [draft,setDraft]=useState({});
  const [weekdays,setWeekdays]=useState([0,1,2,3,4]);
  const [template,setTemplate]=useState(blank);
  const manualRoom=useRef(false);
  const [showMonth,setShowMonth]=useState(initialMonth);
  const [loading,setLoading]=useState(false);
  const [saving,setSaving]=useState(false);
  const [dirty,setDirty]=useState(false);
  const [error,setError]=useState('');
  const [reload,setReload]=useState(0);
  const days=useMemo(()=>rangeDates(from,to),[from,to]);
  const months=useMemo(()=>[...new Set(days.map(d=>d.slice(0,7)))],[days]);
  const endpoint=api+'/api/doctors/'+encodeURIComponent(doctor)+'/schedule-period';
  const activeMonth=months.includes(showMonth)?showMonth:months[0];
  const visibleDays=days.filter(day=>day.startsWith(activeMonth||'!'));
  const workingDays=days.filter(day=>(draft[day]||[]).length).length;
  const changeScope=(setter,value)=>{
    if(dirty&&!window.confirm('Несохранённые изменения будут потеряны. Продолжить?'))return;
    setDirty(false);setRevision(null);setDraft({});setError('');setter(value);
  };
  useEffect(()=>{
    setRevision(null);
    if(!doctor||!days.length){setLoading(false);return;}
    const request=new AbortController();
    setLoading(true);setError('');
    fetch(endpoint+'?'+new URLSearchParams({date_from:from,date_to:to}),{headers:auth(),signal:request.signal})
      .then(async r=>{const data=await r.json();if(!r.ok)throw Error(scheduleErrorMessage(data.detail)||'Не удалось загрузить график.');
        if(request.signal.aborted)return;
        const rows=data.days||[];
        setDraft(Object.fromEntries(rows.map(day=>[day.date,day.shifts])));
        // Use the doctor's most frequent room in the selected period, never overwrite a manual template choice.
        const counts=new Map();
        for(const day of rows)for(const shift of day.shifts||[])if(shift.room_id)counts.set(shift.room_id,(counts.get(shift.room_id)||0)+1);
        const defaultRoom=[...counts].sort((a,b)=>b[1]-a[1])[0]?.[0]||'';
        if(!manualRoom.current)setTemplate(old=>({...old,room_id:defaultRoom}));
        setRevision(data.revision);setDirty(false);setShowMonth(from.slice(0,7));})
      .catch(e=>{if(!request.signal.aborted)setError(e.message)})
      .finally(()=>{if(!request.signal.aborted)setLoading(false)});
    return()=>request.abort();
  },[doctor,from,to,endpoint,reload]);
  const ready=doctor&&revision!==null&&!loading&&!saving&&days.length>0;
  const update=(day,shifts)=>{setDraft(old=>({...old,[day]:shifts}));setDirty(true);};
  const patch=(day,index,field,value)=>update(day,draft[day].map((row,i)=>i===index?{...row,[field]:value}:row));
  const roomOptions=<><option value="">Выберите кабинет</option>{rooms.filter(r=>r.is_active!==false).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</>;
  const fill=()=>{
    if(!template.room_id||template.start_time>=template.end_time){setError('Выберите кабинет и корректное время.');return;}
    if(!weekdays.length){setError('Выберите рабочие дни недели.');return;}
    setDraft(Object.fromEntries(days.map(day=>[day,weekdays.includes(weekday(day))?[{...template}]:[]])));setError('');setDirty(true);
  };
  const save=async()=>{
    if(!ready||!dirty)return;
    const rows=days.map(date=>({date,shifts:draft[date]||[]}));
    for(const row of rows){
      const shifts=[...row.shifts].sort((a,b)=>a.start_time.localeCompare(b.start_time));
      if(shifts.some((s,i)=>!s.room_id||!s.start_time||!s.end_time||s.start_time>=s.end_time||(i>0&&shifts[i-1].end_time>s.start_time))){
        setError(row.date+': выберите кабинет и непересекающееся время смен.');setShowMonth(row.date.slice(0,7));return;
      }
    }
    if(!workingDays&&!window.confirm('Сделать весь выбранный период выходными?'))return;
    setSaving(true);setError('');
    try{
      const response=await fetch(endpoint,{method:'PUT',headers:auth(),body:JSON.stringify({date_from:from,date_to:to,revision,days:rows})});
      const body=await response.json();
      if(!response.ok)throw Error(scheduleErrorMessage(body.detail)||'Не удалось сохранить график.');
      setDirty(false);onSaved('График сохранён. Даты за пределами периода не изменены.',from.slice(0,7));
    }catch(e){setError(e.message)}finally{setSaving(false)}
  };
  const close=()=>{if(saving)return;if(!dirty||window.confirm('Закрыть без сохранения?'))onClose();};
  return <Modal show onClose={close} title="График врача" size="max-w-4xl">
    <div data-guide-form="doctor-schedule" className="space-y-4">
      <p className="text-sm text-curai-muted">Выберите врача и даты. Изменения затронут только этот период. Уже записанные приёмы не будут переноситься.</p>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <ScheduleDoctorSelect doctors={doctors} value={doctor} disabled={saving}
          onChange={id=>changeScope(value=>{setDoctor(value);manualRoom.current=false;setTemplate(blank);},id)} />
        <label className="text-sm">С даты<input aria-label="С даты" type="date" className={inputClasses} value={from} disabled={saving}
          onChange={e=>changeScope(setFrom,e.target.value)} /></label>
        <label className="text-sm">По дату<input aria-label="По дату" type="date" className={inputClasses} value={to} disabled={saving}
          onChange={e=>changeScope(setTo,e.target.value)} /></label>
      </div>
      <div className="flex flex-wrap gap-2">
        {[[1,'Месяц'],[3,'3 месяца'],[12,'Год']].map(([n,label])=><button type="button" key={n} className={buttonSecondaryClasses}
          disabled={saving||!rangeDates(from,from).length} onClick={()=>changeScope(setTo,endAfterMonths(from,n))}>{label}</button>)}
      </div>
      {!days.length && <p role="alert" className="text-curai-negative">Укажите корректный период до пяти лет.</p>}
      {loading && <p role="status">Загрузка текущего графика…</p>}
      {revision!==null&&days.length>0&&<fieldset disabled={!ready} className="space-y-3">
        <legend className="font-medium">Заполнить по шаблону</legend>
        <div className="flex flex-wrap gap-2">
          {weekdayNames.map((name,index)=><label key={name} className="flex items-center gap-1 rounded border border-curai-border px-2 py-1 text-sm">
            <input type="checkbox" checked={weekdays.includes(index)} onChange={()=>setWeekdays(old=>old.includes(index)?old.filter(n=>n!==index):[...old,index])}/>{name}</label>)}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="text-sm">Кабинет<select aria-label="Кабинет шаблона" className={selectClasses} value={template.room_id} onChange={e=>{manualRoom.current=true;setTemplate({...template,room_id:e.target.value});}}>{roomOptions}</select></label>
          <label className="text-sm">Начало<input aria-label="Начало шаблона" type="time" className={inputClasses} value={template.start_time} onChange={e=>setTemplate({...template,start_time:e.target.value})}/></label>
          <label className="text-sm">Конец<input aria-label="Конец шаблона" type="time" className={inputClasses} value={template.end_time} onChange={e=>setTemplate({...template,end_time:e.target.value})}/></label>
        </div>
        <button type="button" className={buttonSecondaryClasses} onClick={fill}>Заполнить период</button>
        <p className="text-xs text-curai-muted">Шаблон заменит график внутри выбранного диапазона; остальные дни недели будут выходными. После заполнения можно изменить любую дату вручную.</p>
        <div className="flex justify-between items-center gap-3">
          <strong>Предпросмотр: {workingDays} рабочих дней из {days.length}</strong>
          <select aria-label="Месяц предпросмотра" className={selectClasses} value={activeMonth||''} onChange={e=>setShowMonth(e.target.value)}>
            {months.map(month=><option key={month} value={month}>{month}</option>)}
          </select>
        </div>
        <div className="divide-y divide-curai-border max-h-80 overflow-y-auto">
          {visibleDays.map(day=><div key={day} className="py-2 space-y-2">
            <div className="flex justify-between items-center gap-2">
              <label className="flex gap-2 items-center text-sm"><input aria-label={day} type="checkbox" checked={Boolean(draft[day]?.length)}
                onChange={e=>update(day,e.target.checked?[{...template}]:[])}/><strong>{day} · {weekdayNames[weekday(day)]}</strong></label>
              {draft[day]?.length>0&&<button className="text-curai-blue text-xs" type="button" onClick={()=>update(day,[...draft[day],{...template}])}>+ смена</button>}
            </div>
            {(draft[day]||[]).map((shift,index)=><div key={index} className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <select aria-label={'Кабинет '+day+' '+(index+1)} className={selectClasses} value={shift.room_id||''} onChange={e=>patch(day,index,'room_id',e.target.value)}>{roomOptions}</select>
              <input aria-label={'Начало '+day+' '+(index+1)} className={inputClasses} type="time" value={shift.start_time} onChange={e=>patch(day,index,'start_time',e.target.value)}/>
              <input aria-label={'Конец '+day+' '+(index+1)} className={inputClasses} type="time" value={shift.end_time} onChange={e=>patch(day,index,'end_time',e.target.value)}/>
              <button type="button" className="text-curai-negative text-sm" onClick={()=>update(day,draft[day].filter((_,i)=>i!==index))}>Убрать смену</button>
            </div>)}
          </div>)}
        </div>
      </fieldset>}
      {error&&<div role="alert" className="text-curai-negative text-sm">{error} <button type="button" className="underline" onClick={()=>{if(!dirty||window.confirm('Загрузить график заново и сбросить черновик?'))setReload(n=>n+1)}}>Обновить</button></div>}
      <div className="flex justify-end gap-2">
        <button type="button" className={buttonSecondaryClasses} onClick={close} disabled={saving}>Закрыть</button>
        <button data-guide="save-doctor-schedule-btn" type="button" className={buttonPrimaryClasses} onClick={save} disabled={!ready||!dirty}>
          {saving?'Сохранение…':'Сохранить график'}
        </button>
      </div>
    </div>
  </Modal>;
}
