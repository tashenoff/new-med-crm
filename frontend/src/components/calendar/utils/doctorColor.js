// DoctorModal stores opaque hex colours. Reject malformed legacy values so
// one invalid custom property cannot make a slot/card background transparent.
export const DEFAULT_DOCTOR_COLOR = '#3B82F6';
export function calendarDoctorColor(...candidates) {
  for (const value of candidates) {
    if (typeof value === 'string' && /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(value.trim())) return value.trim();
  }
  return DEFAULT_DOCTOR_COLOR;
}
