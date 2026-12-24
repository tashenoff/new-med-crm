import { helpTopics } from './helpCatalog.js';
import { kazakhHelp } from './helpCatalog.kk.js';
import { categories, pluralRu } from './helpNavigation.js';

export const HELP_LANGUAGE_KEY = 'curai.help.language';
export const helpLanguages = [{id:'ru',label:'Русский'},{id:'kk',label:'Қазақша'}];
const normalizeLanguage = value => value === 'kk' ? 'kk' : 'ru';
export function readHelpLanguage(storage) {
  try { return normalizeLanguage((storage ?? globalThis.localStorage)?.getItem(HELP_LANGUAGE_KEY)); }
  catch { return 'ru'; }
}
export function saveHelpLanguage(language, storage) {
  const selected = normalizeLanguage(language);
  try { (storage ?? globalThis.localStorage)?.setItem(HELP_LANGUAGE_KEY, selected); }
  catch { /* the current language still works when storage is unavailable */ }
  return selected;
}

const text = {
  ru:{
    brand:'Curai — центр справки', help:'Справка', language:'Язык справки',
    guide:'Интерактивный гид', guideTitle:'Интерактивный гид', back:'Вернуться в CRM',
    center:'Центр помощи CURAI', welcome:'Как вам помочь?',
    intro:'Инструкции по работе с системой: от первой записи пациента до управления сделками.',
    searchHome:'Найти инструкцию, например «запись»', search:'Поиск по справке', clear:'Очистить поиск',
    stepsMeta:'Пошаговые инструкции', shotsMeta:'Скриншоты реального интерфейса',
    results:'Результаты поиска', found:'Найдено:', noResults:'Ничего не найдено',
    retryCategory:'Попробуйте поиск по другому слову или выберите категорию.',
    retry:'Ничего не найдено. Попробуйте другое слово.',
    chooseSpace:'Выберите рабочее пространство', startCategory:'Начните с нужной категории.',
    start:'С чего начать', common:'Часто используемые возможности.',
    missing:'Раздел справки не найден', missingDetail:'Возможно, ссылка устарела. Выберите одну из доступных категорий.',
    home:'На главную справки', sections:'Разделы справки', allCategories:'Все категории', navigation:'Навигация',
    instruction:'Инструкция', how:'Как пользоваться', openSection:'Открыть этот раздел в CRM',
    interface:'Интерфейс', gallery:'Нажмите на изображение для увеличения. Все данные демонстрационные.',
    zoom:'Увеличить:', closeShot:'Закрыть скриншот', other:'Другие инструкции',
    prev:'Предыдущая', next:'Следующая', open:'Открыть',
    footer:'curai · Справочный центр', footerData:'Интерфейс от 24.12.2026 · Демонстрационные данные',
  },
  kk:{
    brand:'Curai — анықтама орталығы', help:'Анықтама', language:'Анықтама тілі',
    guide:'Интерактивті нұсқаулық', guideTitle:'CRM ішіндегі интерактивті нұсқаулық орыс тілінде', back:'CRM-ге оралу',
    center:'CURAI анықтама орталығы', welcome:'Сізге қалай көмектесе аламыз?',
    intro:'Жүйемен жұмыс істеу нұсқаулықтары: пациентті алғаш қабылдауға жазудан мәмілелерді басқаруға дейін.',
    searchHome:'Нұсқаулықты іздеу, мысалы, «қабылдау»', search:'Анықтамадан іздеу', clear:'Іздеуді тазарту',
    stepsMeta:'Қадамдық нұсқаулықтар', shotsMeta:'CRM интерфейсінің скриншоттары (орыс тілінде)',
    results:'Іздеу нәтижелері', found:'Табылды:', noResults:'Ештеңе табылмады',
    retryCategory:'Басқа сөзбен іздеп көріңіз немесе санатты таңдаңыз.',
    retry:'Ештеңе табылмады. Басқа сөзді қолданып көріңіз.',
    chooseSpace:'Жұмыс кеңістігін таңдаңыз', startCategory:'Қажетті санаттан бастаңыз.',
    start:'Неден бастау керек?', common:'Жиі қолданылатын мүмкіндіктер.',
    missing:'Анықтама бөлімі табылмады', missingDetail:'Сілтеме ескірген болуы мүмкін. Қолжетімді санаттардың бірін таңдаңыз.',
    home:'Анықтаманың басты бетіне', sections:'Анықтама бөлімдері', allCategories:'Барлық санаттар', navigation:'Шарлау',
    instruction:'Нұсқаулық', how:'Қалай пайдалану керек?', openSection:'Бұл бөлімді CRM-де ашу',
    interface:'Интерфейс', gallery:'Үлкейту үшін суретті басыңыз. Скриншоттардағы CRM интерфейсі орыс тілінде, деректер демонстрациялық.',
    zoom:'Үлкейту:', closeShot:'Скриншотты жабу', other:'Басқа нұсқаулықтар',
    prev:'Алдыңғы', next:'Келесі', open:'Ашу',
    footer:'curai · Анықтама орталығы', footerData:'24.12.2026 күнгі интерфейс · Демонстрациялық деректер',
  }
};
const categoryKk = {
  hms:{title:'Клиниканы басқару',description:'Күнтізбе, пациенттер, дәрігерлер, емдеу, анықтамалықтар және операциялық есептер.'},
  crm:{title:'Клиенттермен жұмыс',description:'Мәмілелер, байланыстар, сату воронкасы, пациенттерді тарту, дереккөздер және байланыс арналары.'},
};
const kkTopics = helpTopics.map(topic => {
  const translation=kazakhHelp[topic.id];
  if (!translation) return topic;
  const {captions,...copy}=translation;
  return {...topic,...copy,images:topic.images.map((image,index)=>({...image,caption:captions[index] ?? image.caption}))};
});
const locales = {
  ru:{lang:'ru',labels:text.ru,categories,topics:helpTopics,alternateTopics:kkTopics},
  kk:{lang:'kk',labels:text.kk,categories:categories.map(c=>({...c,...categoryKk[c.id]})),topics:kkTopics,alternateTopics:helpTopics}
};
export const getHelpLocale = language => locales[normalizeLanguage(language)];
export const imageCount = (count,lang) => lang === 'kk' ? count+' сурет' : count+' '+pluralRu(count,'иллюстрация','иллюстрации','иллюстраций');
export const sectionCount = (count,lang) => lang === 'kk' ? count+' бөлім' : count+' '+pluralRu(count,'раздел','раздела','разделов');
export const catalogCount = (categoriesCount,topicCount,lang) => lang === 'kk'
  ? categoriesCount+' санат · '+topicCount+' нұсқаулық'
  : categoriesCount+' '+pluralRu(categoriesCount,'категория','категории','категорий')+' · '+topicCount+' '+pluralRu(topicCount,'инструкция','инструкции','инструкций');
