import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { helpTopics } from '../src/features/help/helpCatalog.js';
import { categories, getHelpPath, filterTopics, resolveHelpLocation, resolveReturnPath } from '../src/features/help/helpNavigation.js';
import { canOpenPath, homeForUser } from '../src/utils/permissions.js';
test('catalog contains only HMS and CRM, unique topics, descriptions and real local screenshots', () => {
  assert.deepEqual(categories.map(c => c.id), ['hms','crm']);
  assert.ok(helpTopics.length >= 25);
  assert.equal(new Set(helpTopics.map(t=>t.id)).size,helpTopics.length);
  for(const topic of helpTopics){
    assert.ok(categories.some(c=>c.id===topic.c));assert.ok(topic.desc&&topic.steps.length&&topic.images.length);
    for(const img of topic.images){
      assert.match(img.src,/^\/help\/screens\/[a-z0-9-]+\.webp$/);
      assert.ok(img.caption&&img.width===1600&&img.height===1000);
      const path=fileURLToPath(new URL('../public'+img.src,import.meta.url));
      assert.ok(existsSync(path)&&statSync(path).size>0);
    }
    assert.equal(resolveHelpLocation(getHelpPath(topic.c,topic.id),helpTopics).topic.id,topic.id);
  }
});
test('search works in Russian, across step text and captions, and tolerates ё/е', () => {
  assert.ok(filterTopics(helpTopics,'резервная запись').some(t=>t.id==='calendar'));
  assert.ok(filterTopics(helpTopics,'отчет услуги').some(t=>t.id==='services-report'));
  assert.equal(filterTopics(helpTopics,'  ').length,helpTopics.length);
  assert.equal(filterTopics(helpTopics,'unmatched-Qwerty123').length,0);
});
test('help deep links identify the category and topic or show a not-found state', () => {
  assert.deepEqual(resolveHelpLocation('/help',helpTopics),{category:null,topic:null,invalid:false});
  assert.equal(resolveHelpLocation('/help/crm/',helpTopics).category.id,'crm');
  assert.equal(resolveHelpLocation('/help/hms/leads',helpTopics).invalid,true);
  assert.equal(resolveHelpLocation('/help/warehouse',helpTopics).invalid,true);
  assert.equal(resolveHelpLocation('/help/crm/leads/other',helpTopics).invalid,true);
});
test('return navigation honors access, avoids help loops and rejects external URLs', () => {
  const crm={role:'marketer',permissions:['crm_view']};
  assert.equal(resolveReturnPath('/crm-leads?period=7',crm,canOpenPath,homeForUser),'/crm-leads?period=7');
  for(const unsafe of ['/help','/help/hms','/patients','//evil.example','https://evil.example','javascript:alert(1)']) {
    assert.equal(resolveReturnPath(unsafe,crm,canOpenPath,homeForUser),'/crm-dashboard');
  }
});

test('refund article describes the actual cancellation flow and accounting limitations', () => {
  const topic=resolveHelpLocation('/help/hms/refund',helpTopics).topic;
  assert.ok(topic);assert.equal(topic.images.length,2);assert.equal(topic.route,'/calendar');
  assert.ok(filterTopics(helpTopics,'возврат средств').some(t=>t.id==='refund'));
  assert.match(topic.note,/не переводит их автоматически/);
  assert.ok(topic.steps.some(step=>step.includes('Доступно к возврату')));
});

test('complex treatment guide covers package configuration, scheduling, execution and payment', () => {
  const topic=resolveHelpLocation('/help/hms/complexes',helpTopics).topic;
  assert.ok(topic);assert.equal(topic.images.length,7);assert.equal(topic.route,'/patients');
  assert.ok(filterTopics(helpTopics,'комплексы лечения').some(t=>t.id==='complexes'));
  for(const phrase of ['Состав комплекса','Весь комплекс одним специалистом','Добавить в план','Отметить','Оплатить всё']) assert.ok(topic.steps.some(step=>step.includes(phrase)),phrase);
  assert.match(topic.note,/Доли услуг уже входят в цену комплекса/);
});
