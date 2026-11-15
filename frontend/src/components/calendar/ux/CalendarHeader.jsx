import React from 'react';
import CalendarDatePicker from './CalendarDatePicker';
import CuraiButton from '../../common/CuraiButton';
import CuraiIcon from '../../common/CuraiIcon';
import { SLOT_INTERVAL_MINUTES } from '../../../config/calendarConfig';

export default function CalendarHeader({ currentDate, onDateChange, onNewAppointment, onToggleFullscreen, fullscreen = false, period = 1, onPeriodChange }) {
  return <div className={`curai-calendar-header ${fullscreen ? 'curai-calendar-fullscreen-header' : 'calendar-schedule-header calendar-date-nav'}`}>
    <div><h2 className="calendar-date-title">Расписание врачей</h2><p className="calendar-date-subtitle">{currentDate.toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}{period > 1 && ` — ${new Date(currentDate.getFullYear(),currentDate.getMonth(),currentDate.getDate()+period-1).toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'})}`} · интервал {SLOT_INTERVAL_MINUTES} минут</p></div>
    <div className={fullscreen ? 'curai-calendar-actions' : 'calendar-header-controls'}>
      <div className="calendar-period-navigation">
        <button type="button" className="calendar-period" aria-label="Предыдущий период" onClick={() => onDateChange(new Date(currentDate.getFullYear(), currentDate.getMonth(), currentDate.getDate()-period))}>‹</button>
        <select className="calendar-period" aria-label="Период календаря" value={period} onChange={e => onPeriodChange?.(Number(e.target.value))}><option value={1}>День</option><option value={3}>3 дня</option><option value={7}>Неделя</option></select>
        <button type="button" className="calendar-period" aria-label="Следующий период" onClick={() => onDateChange(new Date(currentDate.getFullYear(), currentDate.getMonth(), currentDate.getDate()+period))}>›</button>
      </div>
      <CalendarDatePicker currentDate={currentDate} onDateChange={onDateChange} />
      {onNewAppointment && <CuraiButton variant="primary" className="calendar-new-appointment-btn" onClick={onNewAppointment} data-guide="add-appointment-btn"><CuraiIcon name="plus" /><span>Новая запись</span></CuraiButton>}
      {onToggleFullscreen && <CuraiButton iconOnly onClick={onToggleFullscreen} title={fullscreen ? 'Закрыть' : 'Полноэкранный режим'} aria-label={fullscreen ? 'Закрыть полноэкранный режим' : 'Полноэкранный режим'}><CuraiIcon name={fullscreen ? 'closeFullscreen' : 'fullscreen'} /></CuraiButton>}
    </div>
  </div>;
}
