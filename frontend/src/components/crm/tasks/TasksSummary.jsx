import React, {useEffect,useState} from 'react';

const pageSize=10;
const fields=[['total','Всего задач'],['in_progress','В работе'],['completed','Отработано'],['not_completed','Не отработано'],['overdue','Просрочено'],['cancelled','Отменено']];
const numberTone={completed:'text-curai-positive',not_completed:'text-curai-blue',overdue:'text-curai-negative'};
const formatDay=date=>date.toISOString().slice(0,10);
function recent(days){
  const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Almaty',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  const first=new Date(today+'T00:00:00Z');
  first.setUTCDate(first.getUTCDate()-days+1);
  return {from:formatDay(first),to:today};
}

export default function TasksSummary({data,loading,error,period,onPeriodChange,selectedPatient,onPatientChange,control}){
  const [page,setPage]=useState(0);
  const rows=data?.patients||[];
  const pages=Math.max(1,Math.ceil(rows.length/pageSize));
  useEffect(()=>{setPage(0)},[period.from,period.to,data]);
  const currentPage=Math.min(page,pages-1);
  const visible=rows.slice(currentPage*pageSize,(currentPage+1)*pageSize);
  const counts=row=>fields.map(([key])=><td key={key} className={'px-3 py-2 text-right tabular-nums '+(numberTone[key]||'')}>{row[key]??0}</td>);
  return <section aria-label="Сводка задач" className="space-y-3">
    <div className="flex flex-wrap items-end gap-2">
      <label className="text-xs text-curai-muted">Дата создания с<input aria-label="Задачи с" type="date" className={control} value={period.from} onChange={e=>onPeriodChange({...period,from:e.target.value})}/></label>
      <label className="text-xs text-curai-muted">По<input aria-label="Задачи по" type="date" className={control} value={period.to} onChange={e=>onPeriodChange({...period,to:e.target.value})}/></label>
      <div className="flex gap-2 flex-wrap">{[[1,'Сегодня'],[7,'7 дней'],[30,'30 дней']].map(([days,label])=><button key={days} type="button" className={control+' !w-auto'} onClick={()=>onPeriodChange(recent(days))}>{label}</button>)}
        <button type="button" className={control+' !w-auto'} onClick={()=>onPeriodChange({from:'',to:''})}>Весь период</button></div>
    </div>
    {error&&<p role="alert" className="text-sm text-curai-negative">{error}</p>}
    <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-2">
      {fields.map(([key,label])=><div key={key} className="border border-curai-border rounded-md bg-curai-surface px-3 py-2">
        <p className="text-xs text-curai-muted">{label}</p>
        <strong data-task-count={key} className={'text-xl tabular-nums '+(numberTone[key]||'text-curai-ink')}>{loading||!data?'—':data.totals[key]??0}</strong>
      </div>)}
    </div>
    <p className="text-xs text-curai-muted">Текущий статус задач, созданных за выбранный период. Не отработано — все незакрытые задачи; в работе и просроченные входят в это число. Отменённые вынесены отдельно, заметки и комментарии исключены.</p>
    {!loading&&data&&<div className="rounded-md border border-curai-border overflow-hidden">
      <div className="flex flex-wrap justify-between items-center px-3 py-2 bg-curai-subtle gap-2">
        <h3 className="font-medium text-sm">Задачи по пациентам <span className="text-curai-muted">({rows.length})</span></h3>
        {selectedPatient&&<button type="button" className="text-curai-blue text-sm" onClick={()=>onPatientChange(null)}>Показать все задачи</button>}
      </div>
      <div className="overflow-x-auto"><table aria-label="Задачи по пациентам" className="w-full min-w-[680px] text-sm">
        <thead className="text-xs text-curai-muted"><tr><th className="px-3 py-2 text-left">Пациент</th>{fields.map(([key,label])=><th key={key} className="px-3 py-2 text-right">{label}</th>)}</tr></thead>
        <tbody>{visible.map(row=><tr key={row.patient_id} className={'border-t border-curai-border '+(selectedPatient?.id===row.patient_id?'bg-curai-selected':'')}>
          <td className="px-3 py-2"><button type="button" aria-pressed={selectedPatient?.id===row.patient_id} className="text-curai-blue text-left hover:underline" onClick={()=>onPatientChange({id:row.patient_id,name:row.name||'Пациент без имени'})}>{row.name||'Пациент без имени'}</button></td>{counts(row)}</tr>)}
        {!rows.length&&<tr><td colSpan={7} className="px-3 py-3 text-curai-muted">Нет задач, привязанных к пациентам.</td></tr>}
        {data.unlinked?.total>0&&<tr className="border-t border-curai-border text-curai-muted"><td className="px-3 py-2">Без привязки к пациенту</td>{counts(data.unlinked)}</tr>}</tbody>
      </table></div>
      {pages>1&&<div className="flex items-center justify-end gap-2 px-3 py-2 text-xs text-curai-muted"><span>{currentPage+1} / {pages}</span><button className="text-curai-blue disabled:opacity-40" disabled={currentPage===0} onClick={()=>setPage(n=>n-1)}>Предыдущие пациенты</button><button className="text-curai-blue disabled:opacity-40" disabled={currentPage+1>=pages} onClick={()=>setPage(n=>n+1)}>Следующие пациенты</button></div>}
    </div>}
  </section>;
}
