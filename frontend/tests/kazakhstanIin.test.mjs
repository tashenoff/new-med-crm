import assert from 'node:assert/strict';
import test from 'node:test';
import { birthDateFromIin } from '../src/utils/kazakhstanIin.js';

// Synthetic numbers with small serials; no patient records or external services.
const today = new Date(2026, 10, 12, 12);

test('all six century codes decode without an arbitrary age cutoff', () => {
  for (const [iin, date] of [
    ['000101100016', '1800-01-01'], ['991231200017', '1899-12-31'],
    ['000101300019', '1900-01-01'], ['991231400014', '1999-12-31'],
    ['000229500018', '2000-02-29'], ['040229600011', '2004-02-29']
  ]) assert.equal(birthDateFromIin(iin, today), date);
});

test('checksum checks both passes and rejects a second remainder of ten', () => {
  assert.equal(birthDateFromIin('000229500018', today), '2000-02-29'); // First sum 118 % 11 = 8.
  assert.equal(birthDateFromIin('000229500909', today), '2000-02-29'); // Sums 197 % 11 = 10, 152 % 11 = 9.
  assert.equal(birthDateFromIin('000229500019', today), null);
  assert.equal(birthDateFromIin('000229500908', today), null);
  assert.equal(birthDateFromIin('000229500960', today), null); // Both remainders are 10, never map to zero.
});

test('requires exactly twelve ASCII digits and preserves leading zeroes', () => {
  for (const value of ['', null, undefined, 229500018, {}, '00022950001', '0002295000180',
    '00022950001x', ' 000229500018', '000229500018 ', '000229500018\n',
    '000229-500018', '０００２２９５０００１８', '000000000000', '000101000015', '000101700014']) {
    assert.equal(birthDateFromIin(value, today), null, String(value));
  }
});

test('calendar validation includes Gregorian leap years and rejects date rollover', () => {
  for (const iin of ['000229300015', '000229100012', '010229500016', '260400500012',
    '260431500019', '260100500019', '260032500014', '261301500014']) {
    assert.equal(birthDateFromIin(iin, today), null, iin);
  }
});

test('today is allowed but future dates are never suggested and the century is never guessed', () => {
  assert.equal(birthDateFromIin('261112500017', today), '2026-11-12');
  assert.equal(birthDateFromIin('261113500012', today), null);
  assert.equal(birthDateFromIin('991231600012', today), null); // 2099, not 1999.
  assert.equal(birthDateFromIin('000229500018', new Date(NaN)), null);
});
