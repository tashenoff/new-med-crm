import { useEffect, useRef } from 'react';
import { birthDateFromIin } from '../utils/kazakhstanIin';

export function useIinBirthDate(form, setForm, { enabled, sessionKey } = {}) {
  const automaticDate = useRef(null);
  const manuallyChanged = useRef(false);

  useEffect(() => {
    automaticDate.current = null;
    manuallyChanged.current = false;
  }, [enabled, sessionKey]);

  const changeIin = iin => {
    const next = { ...form, iin };
    // Only dates supplied by this opening's IIN input belong to autofill.
    if (enabled && !manuallyChanged.current &&
        (!form.birth_date || (automaticDate.current !== null && form.birth_date === automaticDate.current))) {
      automaticDate.current = birthDateFromIin(iin);
      next.birth_date = automaticDate.current || '';
    }
    setForm(next);
  };

  const changeBirthDate = birth_date => {
    // Clearing a date is an explicit manual choice as well.
    manuallyChanged.current = true;
    automaticDate.current = null;
    setForm({ ...form, birth_date });
  };

  return { changeIin, changeBirthDate };
}
