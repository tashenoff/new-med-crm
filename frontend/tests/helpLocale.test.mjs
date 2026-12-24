import test from 'node:test';
import assert from 'node:assert/strict';
import { helpTopics } from '../src/features/help/helpCatalog.js';
import { kazakhHelp } from '../src/features/help/helpCatalog.kk.js';
import { getHelpLocale, readHelpLanguage, saveHelpLanguage, HELP_LANGUAGE_KEY, imageCount, sectionCount, catalogCount } from '../src/features/help/helpLocale.js';
import { filterTopics, resolveHelpLocation, getHelpPath } from '../src/features/help/helpNavigation.js';

test('Kazakh catalog covers every article, step, notice and image without changing routes or assets',()=>{
  const ru=getHelpLocale('ru'),kk=getHelpLocale('kk');
  assert.deepEqual(Object.keys(ru.labels).sort(),Object.keys(kk.labels).sort());
  for(const key of Object.keys(ru.labels)) assert.ok(kk.labels[key],key);
  assert.deepEqual(Object.keys(kazakhHelp).sort(),helpTopics.map(topic=>topic.id).sort());
  assert.equal(kk.topics.length,ru.topics.length);
  assert.deepEqual(kk.categories.map(c=>c.id),ru.categories.map(c=>c.id));
  for(const [index,source] of ru.topics.entries()){
    const localized=kk.topics[index],translation=kazakhHelp[source.id];
    assert.equal(localized.id,source.id);
    assert.equal(localized.route,source.route);
    assert.equal(localized.c,source.c);
    assert.ok(translation.title&&translation.desc&&translation.steps.every(Boolean));
    assert.equal(localized.steps.length,source.steps.length);
    assert.equal(Boolean(localized.note),Boolean(source.note));
    assert.equal(translation.captions.length,source.images.length);
    assert.ok(translation.captions.every(Boolean));
    assert.deepEqual(localized.images.map(({src,width,height})=>({src,width,height})),source.images.map(({src,width,height})=>({src,width,height})));
    const page=resolveHelpLocation(getHelpPath(source.c,source.id),kk.topics,kk.categories);
    assert.equal(page.topic.title,translation.title);
    assert.equal(page.category.title,kk.categories.find(c=>c.id===source.c).title);
  }
});
test('search accepts Kazakh and Russian input while results remain in selected language',()=>{
  const kk=getHelpLocale('kk'),ru=getHelpLocale('ru');
  for(const query of ['ҚАРАЖАТТЫ ҚАЙТАРУ','возврат средств','Емдеу кешендері','комплексы лечения']){
    const found=filterTopics(kk.topics,query,kk.alternateTopics);
    assert.ok(found.some(t=>t.id===(query.toLowerCase().includes('кешен')||query.includes('комплексы')?'complexes':'refund')),query);
    assert.ok(found.every(t=>kk.topics.includes(t)));
  }
  assert.ok(filterTopics(ru.topics,'емдеу кешендері',ru.alternateTopics).some(t=>t.id==='complexes'));
  assert.equal(filterTopics(kk.topics,'not-a-real-medcrm-term',kk.alternateTopics).length,0);
});
test('language preference defaults to Russian, persists and tolerates unavailable storage',()=>{
  const data=new Map(),storage={getItem:key=>data.get(key),setItem:(key,value)=>data.set(key,value)};
  assert.equal(readHelpLanguage(storage),'ru');
  assert.equal(saveHelpLanguage('kk',storage),'kk');
  assert.equal(data.get(HELP_LANGUAGE_KEY),'kk');
  assert.equal(readHelpLanguage(storage),'kk');
  assert.equal(saveHelpLanguage('ru',storage),'ru');
  assert.equal(readHelpLanguage(storage),'ru');
  assert.equal(saveHelpLanguage('bogus',storage),'ru');
  const blocked={getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}};
  assert.equal(readHelpLanguage(blocked),'ru');
  assert.equal(saveHelpLanguage('kk',blocked),'kk');
  assert.equal(getHelpLocale('unknown').lang,'ru');
});
test('counts use the chosen language',()=>{
  assert.equal(imageCount(7,'kk'),'7 сурет');
  assert.equal(imageCount(7,'ru'),'7 иллюстраций');
  assert.equal(sectionCount(2,'kk'),'2 бөлім');
  assert.equal(catalogCount(2,30,'kk'),'2 санат · 30 нұсқаулық');
});
