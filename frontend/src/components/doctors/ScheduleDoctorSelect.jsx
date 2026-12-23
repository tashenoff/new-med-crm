import React, {useEffect, useId, useRef, useState} from 'react';
import {inputClasses,selectClasses} from '../modals/modalUtils';

const normalize=value=>String(value||'').toLocaleLowerCase('ru-RU').replace(/ё/g,'е').trim();

export default function ScheduleDoctorSelect({doctors,value,onChange,disabled}){
  const id=useId();
  const root=useRef(null);
  const trigger=useRef(null);
  const [open,setOpen]=useState(false);
  const [query,setQuery]=useState('');
  const [active,setActive]=useState(-1);
  const options=doctors.filter(d=>d.is_active!==false);
  const selected=options.find(d=>String(d.id)===String(value));
  const terms=normalize(query).split(/\s+/).filter(Boolean);
  const filtered=options.filter(d=>terms.every(term=>normalize(d.full_name).includes(term)));
  const close=()=>{setOpen(false);setQuery('');setActive(-1);};
  useEffect(()=>{
    if(!open)return;
    const outside=e=>{if(!root.current?.contains(e.target))close();};
    document.addEventListener('mousedown',outside);
    return()=>document.removeEventListener('mousedown',outside);
  },[open]);
  useEffect(()=>{
    if(open&&active>=0)document.getElementById(id+'-option-'+active)?.scrollIntoView?.({block:'nearest'});
  },[active,id,open]);
  const choose=d=>{
    if(String(d.id)!==String(value))onChange(d.id);
    close();trigger.current?.focus();
  };
  return <div className="relative min-w-0 text-sm" ref={root}
      onBlur={e=>{if(e.relatedTarget&&!e.currentTarget.contains(e.relatedTarget))close();}}>
    <label id={id+'-label'} htmlFor={id+'-trigger'}>Врач</label>
    <button ref={trigger} id={id+'-trigger'} aria-label="Врач" aria-haspopup="listbox" aria-expanded={open}
      type="button" disabled={disabled} className={selectClasses+' flex items-center justify-between gap-2 text-left'}
      onClick={()=>{if(open)close();else{setQuery('');setActive(-1);setOpen(true);}}}
      onKeyDown={e=>{if(e.key==='ArrowDown'){e.preventDefault();setOpen(true);}}}>
      <span className="min-w-0 truncate">{selected?.full_name||'Выберите врача'}</span>
      <svg aria-hidden="true" className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="none"><path d="m5 7 5 5 5-5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
    </button>
    {open&&!disabled&&<div className="absolute left-0 right-0 z-50 mt-1 rounded-md border border-curai-control bg-curai-surface shadow-lg">
      <div className="p-2">
        <input autoFocus role="combobox" aria-label="Поиск врача" aria-autocomplete="list" aria-expanded="true"
          aria-controls={id+'-list'} aria-activedescendant={active>=0&&filtered[active]?id+'-option-'+active:undefined}
          autoComplete="off" placeholder="Поиск по ФИО" value={query} className={inputClasses+' min-w-0'}
          onChange={e=>{setQuery(e.target.value);setActive(-1);}}
          onKeyDown={e=>{
            if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();trigger.current?.focus();}
            if(e.key==='ArrowDown'||e.key==='ArrowUp'){
              e.preventDefault();
              setActive(n=>!filtered.length?-1:n<0?(e.key==='ArrowDown'?0:filtered.length-1):(n+(e.key==='ArrowDown'?1:-1)+filtered.length)%filtered.length);
            }
            if(e.key==='Enter'){e.preventDefault();if(filtered[active])choose(filtered[active]);}
          }}/>
      </div>
      <ul id={id+'-list'} role="listbox" aria-label="Врачи" className="max-h-56 overflow-y-auto py-1">
        {filtered.map((d,i)=><li key={d.id} id={id+'-option-'+i} role="option" aria-selected={String(d.id)===String(value)}
          onMouseDown={e=>e.preventDefault()} onMouseEnter={()=>setActive(i)} onClick={()=>choose(d)}
          className={'cursor-pointer px-3 py-2 break-words '+(i===active||String(d.id)===String(value)?'bg-curai-subtle':'hover:bg-curai-subtle')}>{d.full_name}</li>)}
      </ul>
      {!filtered.length&&<p role="status" className="px-3 pb-3 text-curai-muted">Врачи не найдены</p>}
    </div>}
  </div>;
}
