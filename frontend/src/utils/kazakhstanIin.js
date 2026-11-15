const FIRST_WEIGHTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const SECOND_WEIGHTS = [3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2];

// A convenience for legacy date-encoded IINs, never proof of identity or DOB.
// Return null whenever the number cannot supply a reliable date suggestion.
export function birthDateFromIin(iin, today = new Date()) {
  if (typeof iin !== 'string' || iin.length !== 12 || !/^[0-9]{12}$/.test(iin)) return null;

  const digits = Array.from(iin, Number);
  const remainder = weights => weights.reduce((sum, weight, i) => sum + weight * digits[i], 0) % 11;
  let checkDigit = remainder(FIRST_WEIGHTS);
  if (checkDigit === 10) checkDigit = remainder(SECOND_WEIGHTS);
  if (checkDigit === 10 || checkDigit !== digits[11]) return null;

  const centuryCode = digits[6];
  if (centuryCode < 1 || centuryCode > 6) return null;
  const year = 1800 + Math.floor((centuryCode - 1) / 2) * 100 + Number(iin.slice(0, 2));
  const month = Number(iin.slice(2, 4));
  const day = Number(iin.slice(4, 6));
  const leapYear = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const monthDays = [31, leapYear ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  if (month < 1 || month > 12 || day < 1 || day > monthDays[month - 1]) return null;

  const birthDate = `${year}-${iin.slice(2, 4)}-${iin.slice(4, 6)}`;
  const todayDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
  return Number.isNaN(today.getTime()) || birthDate > todayDate ? null : birthDate;
}
