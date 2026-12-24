export const categories = [
  { id: 'hms', name: 'HMS', title: 'Управление клиникой', icon: 'doctors', description: 'Календарь, пациенты, врачи, лечение, справочники и операционная отчётность.' },
  { id: 'crm', name: 'CRM', title: 'Работа с клиентами', icon: 'crm-leads', description: 'Сделки, контакты, воронка продаж, привлечение, источники и коммуникации.' },
];
export const getHelpPath = (category, topic) => ['/help', category, topic].filter(Boolean).join('/');
const normalize = text => String(text ?? '').normalize('NFC').toLocaleLowerCase('ru-RU').replaceAll('ё','е');
const searchText = t => t ? [t.title,t.desc,...t.steps,t.note,...t.images.map(i=>i.caption),t.c].filter(Boolean).join(' ') : '';
export function filterTopics(topics, query, alternateTopics = []) {
  const terms = normalize(query).trim().split(/\s+/).filter(Boolean);
  if (!terms.length) return topics;
  const alternateById = new Map(alternateTopics.map(t => [t.id,t]));
  return topics.filter(t => {
    const searchable = normalize(searchText(t)+' '+searchText(alternateById.get(t.id)));
    return terms.every(word => searchable.includes(word));
  });
}
export function resolveHelpLocation(pathname, topics, categoryList = categories) {
  const parts = String(pathname).split('/').filter(Boolean);
  if (parts[0] !== 'help' || parts.length > 3) return { invalid: true };
  if (parts.length===1) return { category: null,topic: null,invalid: false };
  const category = categoryList.find(c => c.id === parts[1]);
  if (!category) return {invalid:true};
  if (parts.length===2) return {category,topic:null,invalid:false};
  const topic = topics.find(t => t.c===category.id && t.id===parts[2]);
  return topic ? {category,topic,invalid:false} : {invalid:true};
}
export function resolveReturnPath(value, user, canOpenPath, homeForUser) {
  // The navigation state is not authoritative; only allow safe internal, authorized destinations.
  if (typeof value==='string' && /^\/[a-z0-9-]+(?:\/[a-z0-9-]+)*\/?(?:\?[^#]*)?$/i.test(value) &&
      !/^\/help(?:[/?]|$)/.test(value) && canOpenPath(user,value.split('?')[0])) return value;
  return homeForUser(user);
}


export const pluralRu = (n, one, few, many) => { const v = Math.abs(n) % 100; return v >= 11 && v <= 14 ? many : v % 10 === 1 ? one : v % 10 >= 2 && v % 10 <= 4 ? few : many; };
