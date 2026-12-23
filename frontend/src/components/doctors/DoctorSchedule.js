import React, {useEffect,useMemo,useState} from 'react';
import PanelHeader from '../common/PanelHeader';
import PagePanel from '../common/PagePanel';
import {LoadingSpinner} from '../common/LoadingIndicator';
import {permissionProps, canAction} from '../../utils/permissions';
import {tableClasses,tableHeaderClasses,tableRowClasses,inputClasses,selectClasses,buttonPrimaryClasses} from '../modals/modalUtils';
import PeriodDoctorSchedule,{monthStart,monthEnd,rangeDates} from './PeriodDoctorSchedule';
import {schedulesForDate} from '../calendar/utils/monthlySchedules';

const currentMonth=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Almaty',year:'numeric',month:'2-digit'}).format(new Date());
const auth=()=>({Authorization:'Bearer '+localStorage.getItem('token')});
const DoctorSchedule=({doctors=[],user,canEdit,rooms=[]})=>{
  const api=import.meta.env.VITE_BACKEND_URL;
  const editable=canEdit&&canAction(user,'calendar_view','calendar_edit');
  const [month,setMonth]=useState(currentMonth);
  const [doctorFilter,setDoctorFilter]=useState('all');
  const [roomFilter,setRoomFilter]=useState('all');
  const [editor,setEditor]=useState(null);
  const [roomSchedule,setRoomSchedule]=useState([]);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const [success,setSuccess]=useState('');
  const [reload,setReload]=useState(0);
  const [page,setPage]=useState(1);
  const active=doctors.filter(d=>d.is_active!==false);
  useEffect(()=>{
    if(!/^20[0-9]{2}-(0[1-9]|1[0-2])$/.test(month))return;
    const request=new AbortController();setLoading(true);setError('');
    fetch(api+'/api/rooms-with-schedule?'+new URLSearchParams({date_from:monthStart(month),date_to:monthEnd(month)}),{headers:auth(),signal:request.signal})
      .then(async response=>{if(!response.ok)throw Error('Не удалось загрузить график.');const data=await response.json();if(!request.signal.aborted)setRoomSchedule(Array.isArray(data)?data:[]);})
      .catch(e=>{if(!request.signal.aborted){setError(e.message);setRoomSchedule([]);}})
      .finally(()=>{if(!request.signal.aborted)setLoading(false)});
    return()=>request.abort();
  },[api,month,reload]);
  const allRooms=roomSchedule.length?roomSchedule:rooms;
  const grouped=useMemo(()=>{
    const out=new Map();
    if(!/^20[0-9]{2}-(0[1-9]|1[0-2])$/.test(month))return out;
    for(const room of roomSchedule){
      for(const day of rangeDates(monthStart(month),monthEnd(month))){
        for(const row of schedulesForDate(room,day)){
          if(!out.has(String(row.doctor_id)))out.set(String(row.doctor_id),[]);
          out.get(String(row.doctor_id)).push({...row,date:day,room_id:room.id,room_name:room.name});
        }
      }
    }
    return out;
  },[roomSchedule,month]);
  const filtered=active.filter(d=>(doctorFilter==='all'||d.id===doctorFilter)
    &&(roomFilter==='all'||grouped.get(String(d.id))?.some(r=>r.room_id===roomFilter)));
  const startEditor=doctor=>{if(editable){setSuccess('');setEditor({doctor,month});}};
  const changeFilter=(set,value)=>{set(value);setPage(1);};
  const count=Math.ceil(filtered.length/10);
  const pageRows=filtered.slice((Math.min(page,count||1)-1)*10,Math.min(page,count||1)*10);
  return <div className="space-y-6"><PagePanel>
    <PanelHeader title="Расписание врачей" subtitle="График на выбранный период"
      actions={editable&&<button type="button" data-guide="add-doctor-schedule-btn" className={buttonPrimaryClasses}
        onClick={()=>startEditor('')} {...permissionProps(user,'calendar_view','calendar_edit')}>+ График врача</button>}/>
    <div className="curai-page-panel-body">
      <div className="curai-page-panel-filters flex flex-wrap gap-3">
        <label className="text-sm">Месяц<input aria-label="Месяц просмотра" type="month" className={inputClasses} value={month} onChange={e=>{if(e.target.value)changeFilter(setMonth,e.target.value)}}/></label>
        <label className="text-sm">Врач<select aria-label="Фильтр по врачу" className={selectClasses} value={doctorFilter} onChange={e=>changeFilter(setDoctorFilter,e.target.value)}><option value="all">Все врачи</option>{active.map(d=><option key={d.id} value={d.id}>{d.full_name}</option>)}</select></label>
        <label className="text-sm">Кабинет<select aria-label="Фильтр по кабинету" className={selectClasses} value={roomFilter} onChange={e=>changeFilter(setRoomFilter,e.target.value)}><option value="all">Все кабинеты</option>{allRooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
      </div>
      {success&&<div role="status" className="p-3 text-curai-positive">{success}</div>}
      {error&&<div role="alert" className="p-3 text-curai-negative">{error} <button type="button" onClick={()=>setReload(n=>n+1)}>Повторить</button></div>}
      <div className="curai-page-panel-table overflow-x-auto">
        {loading?<div className="p-8 text-center"><LoadingSpinner/></div>:<table className={tableClasses}>
          <thead><tr className={tableHeaderClasses}>{['Врач','Период','График','Кабинеты'].map(t=><th className="px-6 py-3 text-left" key={t}>{t}</th>)}</tr></thead>
          <tbody>{pageRows.map(doctor=>{
            const rows=grouped.get(String(doctor.id))||[];
            const times=[...new Set(rows.map(s=>s.start_time+'–'+s.end_time))];
            const roomNames=[...new Set(rows.map(s=>s.room_name))];
            return <tr key={doctor.id} className={tableRowClasses}>
              <td className="px-6 py-4">{editable?<button className="text-curai-blue font-medium hover:underline text-left" type="button" onClick={()=>startEditor(doctor.id)}>{doctor.full_name}</button>:<strong>{doctor.full_name}</strong>}<div className="text-sm text-curai-muted">{doctor.specialty}</div></td>
              <td className="px-6 py-4">{month}</td>
              <td className="px-6 py-4">{rows.length?<><strong>{new Set(rows.map(r=>r.date)).size} раб. дн.</strong><div className="text-sm text-curai-muted">{times.join(', ')}</div></>:<span className="text-curai-muted">Нет графика по кабинетам</span>}</td>
              <td className="px-6 py-4">{roomNames.join(', ')||'–'}</td>
            </tr>})}
            {!pageRows.length&&<tr><td colSpan="4" className="p-8 text-center text-curai-muted">Нет врачей по выбранным фильтрам</td></tr>}
          </tbody>
        </table>}
      </div>
      <div className="curai-page-panel-footer flex justify-between items-center"><span>Врачей: {filtered.length}</span><div className="flex gap-2">{Array.from({length:count},(_,i)=><button type="button" className={page===i+1?'font-bold':'text-curai-blue'} key={i} onClick={()=>setPage(i+1)}>{i+1}</button>)}</div></div>
    </div>
  </PagePanel>
  {editable&&editor&&<PeriodDoctorSchedule api={api} doctors={active} rooms={allRooms} initialDoctor={editor.doctor} initialMonth={editor.month}
    onClose={()=>setEditor(null)} onSaved={(message,savedMonth)=>{setEditor(null);setSuccess(message);if(savedMonth)setMonth(savedMonth);setReload(n=>n+1);window.dispatchEvent(new window.Event('crm-room-schedules-changed'));}}/>}
  </div>;
};
export default DoctorSchedule;
