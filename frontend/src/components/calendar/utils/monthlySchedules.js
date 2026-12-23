export function schedulesForDate(room, date) {
  if (!room) return [];
  const key = typeof date === 'string'
    ? date : [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-');
  const weekday = (new Date(key + 'T00:00:00Z').getUTCDay() + 6) % 7;
  const overridden = new Set((room.calendar_overrides || [])
    .filter(entry => entry.month === key.slice(0, 7) && (!entry.date || entry.date === key)).flatMap(entry => entry.doctor_ids).map(String));
  return [
    ...(room.schedule || []).filter(entry => Number(entry.day_of_week) === weekday && !overridden.has(String(entry.doctor_id))),
    ...(room.calendar_shifts || []).filter(entry => entry.date === key),
  ].filter(entry => entry.is_active !== false);
}
