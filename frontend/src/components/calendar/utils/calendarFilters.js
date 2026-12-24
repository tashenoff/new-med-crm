import { schedulesForDate } from './monthlySchedules.js';
export const doctorId = doctor => String(doctor.id ?? doctor._id ?? '');
export const doctorSpecialties = doctor => [...new Set([...(Array.isArray(doctor.specialties) ? doctor.specialties : []), doctor.specialty].filter(value => typeof value === 'string' && value.trim()).map(value => value.trim()))];
export const localDateKey = date => `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
export function periodDates(start, days) {
  return Array.from({length: [1,3,7].includes(Number(days)) ? Number(days) : 1}, (_, index) => new Date(start.getFullYear(), start.getMonth(), start.getDate()+index));
}
export const matchesSpecialties = (doctor, selectedSpecialties) => !selectedSpecialties.length || doctorSpecialties(doctor).some(s => selectedSpecialties.includes(s));
export function filterCalendar({rooms, appointments, doctors, dates, selectedSpecialties = [], selectedDoctorIds = null}) {
  const active = selectedSpecialties.length > 0 || selectedDoctorIds !== null;
  const ids = new Set(doctors.filter(d => matchesSpecialties(d,selectedSpecialties) && (selectedDoctorIds === null || selectedDoctorIds.includes(doctorId(d)))).map(doctorId));
  const keys = new Set(dates.map(localDateKey));
  const visibleAppointments = active ? appointments.filter(a => ids.has(String(a.doctor_id))) : appointments;
  const visibleRooms = active ? rooms.filter(room =>
    dates.some(date => schedulesForDate(room, date).some(s => ids.has(String(s.doctor_id)))) ||
    visibleAppointments.some(a => keys.has(a.appointment_date) && String(a.room_id) === String(room.id))
  ).map(room => ({...room, schedule: (room.schedule || []).filter(s => ids.has(String(s.doctor_id))),
    calendar_shifts: (room.calendar_shifts || []).filter(s => ids.has(String(s.doctor_id)))})) : rooms;
  return {rooms: visibleRooms, appointments: visibleAppointments, ids, active};
}
