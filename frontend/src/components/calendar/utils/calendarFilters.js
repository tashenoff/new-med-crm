export const doctorId = doctor => String(doctor.id ?? doctor._id ?? '');
export const doctorSpecialties = doctor => [...new Set([...(Array.isArray(doctor.specialties) ? doctor.specialties : []), doctor.specialty].filter(value => typeof value === 'string' && value.trim()).map(value => value.trim()))];
export const localDateKey = date => `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
export function periodDates(start, days) {
  return Array.from({length: [1,3,7].includes(Number(days)) ? Number(days) : 1}, (_, index) => new Date(start.getFullYear(), start.getMonth(), start.getDate()+index));
}
export function filterCalendar({rooms, appointments, doctors, dates, specialty = '', selectedDoctorIds = null}) {
  const active = specialty !== '' || selectedDoctorIds !== null;
  const ids = new Set(doctors.filter(d => (!specialty || doctorSpecialties(d).includes(specialty)) && (selectedDoctorIds === null || selectedDoctorIds.includes(doctorId(d)))).map(doctorId));
  const keys = new Set(dates.map(localDateKey));
  const weekdays = new Set(dates.map(d => (d.getDay()+6)%7));
  const visibleAppointments = active ? appointments.filter(a => ids.has(String(a.doctor_id))) : appointments;
  const visibleRooms = active ? rooms.filter(room =>
    (room.schedule || []).some(s => s.is_active !== false && weekdays.has(Number(s.day_of_week)) && ids.has(String(s.doctor_id))) ||
    visibleAppointments.some(a => keys.has(a.appointment_date) && String(a.room_id) === String(room.id))
  ).map(room => ({...room, schedule: (room.schedule || []).filter(s => ids.has(String(s.doctor_id)))})) : rooms;
  return {rooms: visibleRooms, appointments: visibleAppointments, ids, active};
}
