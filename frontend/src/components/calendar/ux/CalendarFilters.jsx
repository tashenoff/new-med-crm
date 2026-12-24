import React, { useEffect, useRef, useState } from 'react';
import { doctorId, doctorSpecialties, matchesSpecialties } from '../utils/calendarFilters';
import './CalendarFilters.css';

export default function CalendarFilters({doctors, selectedSpecialties, onSpecialtiesChange, selectedDoctorIds, onDoctorsChange}) {
  const [open,setOpen] = useState(null);
  const [query,setQuery] = useState('');
  const host = useRef(null), doctorTrigger = useRef(null), specialtyTrigger = useRef(null), search = useRef(null);
  const specialties = [...new Set(doctors.flatMap(doctorSpecialties))].sort((a,b) => a.localeCompare(b,'ru'));
  const eligible = doctors.filter(d => matchesSpecialties(d,selectedSpecialties));
  const selected = selectedDoctorIds === null ? doctors.map(doctorId) : selectedDoctorIds;
  const visible = eligible.filter(d => `${d.full_name || d.name || ''} ${doctorSpecialties(d).join(' ')}`.toLocaleLowerCase('ru').includes(query.trim().toLocaleLowerCase('ru')));
  useEffect(() => {
    if (!open) return;
    if(open === 'doctors')search.current?.focus();
    const outside = event => { if (!host.current?.contains(event.target)) setOpen(null); };
    const key = event => { if(event.key === 'Escape'){setOpen(null);(open==='doctors'?doctorTrigger:specialtyTrigger).current?.focus();} };
    document.addEventListener('pointerdown',outside); document.addEventListener('keydown',key);
    return () => {document.removeEventListener('pointerdown',outside); document.removeEventListener('keydown',key);};
  },[open]);
  const toggle = name => setOpen(old=>old===name?null:name);
  return <div className="calendar-filters" ref={host}>
    <div className="calendar-specialty-filter calendar-doctor-filter">
      <label htmlFor="calendar-specialty-trigger">Специальность</label>
      <button id="calendar-specialty-trigger" type="button" ref={specialtyTrigger} aria-label="Специальность" aria-expanded={open==='specialties'} aria-haspopup="dialog"
        onClick={()=>toggle('specialties')}>{selectedSpecialties.length===0?'Все специальности':selectedSpecialties.length===1?selectedSpecialties[0]:`Специальности: ${selectedSpecialties.length}`} ▾</button>
      {open==='specialties'&&<div role="dialog" aria-label="Фильтр по специальностям" className="calendar-doctor-popover calendar-specialty-popover">
        <div className="calendar-filter-actions"><button type="button" onClick={()=>onSpecialtiesChange([])} aria-pressed={selectedSpecialties.length===0}>Все специальности</button></div>
        <div className="calendar-doctor-options">{specialties.map(s=><label key={s}>
          <input type="checkbox" checked={selectedSpecialties.includes(s)}
            onChange={e=>onSpecialtiesChange(e.target.checked?[...selectedSpecialties,s]:selectedSpecialties.filter(item=>item!==s))} />
          <span>{s}</span>
        </label>)}{!specialties.length&&<p>Нет специальностей</p>}</div>
      </div>}
    </div>
    <div className="calendar-doctor-filter">
      <button type="button" ref={doctorTrigger} aria-expanded={open==='doctors'} aria-haspopup="dialog" onClick={() => toggle('doctors')}>Врачи: {eligible.filter(d => selected.includes(doctorId(d))).length} из {eligible.length} ▾</button>
      {open==='doctors' && <div role="dialog" aria-label="Фильтр по врачам" className="calendar-doctor-popover">
        <input ref={search} aria-label="Поиск врача" placeholder="Поиск врача" value={query} onChange={e => setQuery(e.target.value)} />
        <div className="calendar-filter-actions"><button type="button" onClick={() => {onDoctorsChange(null); onSpecialtiesChange([]); setQuery('');}}>Сбросить</button><button type="button" onClick={() => onDoctorsChange([...new Set([...selected,...visible.map(doctorId)])])}>Выбрать всё</button><button type="button" onClick={() => onDoctorsChange([])}>Снять всё</button></div>
        <div className="calendar-doctor-options">{visible.map(d => <label key={doctorId(d)}><input type="checkbox" checked={selected.includes(doctorId(d))} onChange={e => onDoctorsChange(e.target.checked ? [...selected,doctorId(d)] : selected.filter(id => id !== doctorId(d)))} /><span>{d.full_name || d.name}<small>{doctorSpecialties(d).join(', ')}</small></span></label>)}{!visible.length && <p>Врачи не найдены</p>}</div>
      </div>}
    </div>
  </div>;
}
