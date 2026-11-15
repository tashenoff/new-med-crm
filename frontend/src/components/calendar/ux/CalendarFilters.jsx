import React, { useEffect, useRef, useState } from 'react';
import { doctorId, doctorSpecialties } from '../utils/calendarFilters';
import './CalendarFilters.css';

export default function CalendarFilters({doctors, specialty, onSpecialtyChange, selectedDoctorIds, onDoctorsChange}) {
  const [open,setOpen] = useState(false);
  const [query,setQuery] = useState('');
  const host = useRef(null), trigger = useRef(null), search = useRef(null);
  const specialties = [...new Set(doctors.flatMap(doctorSpecialties))].sort((a,b) => a.localeCompare(b,'ru'));
  const eligible = doctors.filter(d => !specialty || doctorSpecialties(d).includes(specialty));
  const selected = selectedDoctorIds === null ? doctors.map(doctorId) : selectedDoctorIds;
  const visible = eligible.filter(d => `${d.full_name || d.name || ''} ${doctorSpecialties(d).join(' ')}`.toLocaleLowerCase('ru').includes(query.trim().toLocaleLowerCase('ru')));
  useEffect(() => {
    if (!open) return;
    search.current?.focus();
    const outside = event => { if (!host.current?.contains(event.target)) setOpen(false); };
    const key = event => { if (event.key === 'Escape') {setOpen(false); trigger.current?.focus();} };
    document.addEventListener('pointerdown',outside); document.addEventListener('keydown',key);
    return () => {document.removeEventListener('pointerdown',outside); document.removeEventListener('keydown',key);};
  },[open]);
  return <div className="calendar-filters">
    <label>Специальность<select aria-label="Специальность" value={specialty} onChange={e => onSpecialtyChange(e.target.value)}><option value="">Все специальности</option>{specialties.map(s => <option key={s}>{s}</option>)}</select></label>
    <div className="calendar-doctor-filter" ref={host}>
      <button type="button" ref={trigger} aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(!open)}>Врачи: {eligible.filter(d => selected.includes(doctorId(d))).length} из {eligible.length} ▾</button>
      {open && <div role="dialog" aria-label="Фильтр по врачу" className="calendar-doctor-popover">
        <input ref={search} aria-label="Поиск врача" placeholder="Поиск врача" value={query} onChange={e => setQuery(e.target.value)} />
        <div className="calendar-filter-actions"><button type="button" onClick={() => {onDoctorsChange(null); onSpecialtyChange(''); setQuery('');}}>Сбросить</button><button type="button" onClick={() => onDoctorsChange([...new Set([...selected,...visible.map(doctorId)])])}>Выбрать всё</button><button type="button" onClick={() => onDoctorsChange([])}>Снять всё</button></div>
        <div className="calendar-doctor-options">{visible.map(d => <label key={doctorId(d)}><input type="checkbox" checked={selected.includes(doctorId(d))} onChange={e => onDoctorsChange(e.target.checked ? [...selected,doctorId(d)] : selected.filter(id => id !== doctorId(d)))} /><span>{d.full_name || d.name}<small>{doctorSpecialties(d).join(', ')}</small></span></label>)}{!visible.length && <p>Врачи не найдены</p>}</div>
      </div>}
    </div>
  </div>;
}
