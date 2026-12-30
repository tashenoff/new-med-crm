import React,{useEffect,useState} from 'react';
import {Plug,CheckCircle2,Copy,ShieldCheck,KeyRound,Trash2,Pencil} from 'lucide-react';
import {apiClient,handleApiError} from '../../api/config';
import Modal from '../modals/Modal';
import {buttonPrimaryClasses,buttonSecondaryClasses} from '../modals/modalUtils';

const labels={
 patients:'Пациенты, медкарты, консультации и планы лечения',calendar:'Календарь, записи и графики',
 doctors:'Врачи и специалисты',directories:'Прайс, услуги и справочники',
 statistics:'Статистика HMS и отчёты по услугам',loyalty:'Лояльность и бонусы пациентов',
 quality:'Оценка качества и обратная связь',
 laboratories:'Лаборатории и привязанные к ним услуги',laboratory_create:'Добавлять лаборатории и их услуги',
 laboratory_edit:'Редактировать лаборатории и их услуги',laboratory_delete:'Деактивировать лаборатории и их услуги',
 price_list:'Прайс и позиции услуг',price_create:'Добавлять услуги в прайс',price_edit:'Редактировать услуги и комплексы прайса',
 price_delete:'Деактивировать позиции прайса',directory_create:'Добавлять категории, специальности и типы оплат',
 directory_edit:'Редактировать категории, специальности и типы оплат',directory_delete:'Деактивировать категории, специальности и типы оплат',
 room_create:'Добавлять кабинеты',room_edit:'Редактировать кабинеты',room_delete:'Деактивировать кабинеты',
 staff:'Сотрудники и права',settings:'Настройки и уведомления',
 finance:'Финансы и собственные платёжные операции',finance_cash:'Общая касса клиники (все сотрудники, дни и способы оплаты)',payroll:'Начисления врачей',doctor_rates:'Просматривать ставки врачей',doctor_rates_edit:'Назначать и изменять ставки врачей',admin_bonuses:'Бонусы администраторов',
 crm_leads:'Лиды и воронка',crm_contacts:'Клиенты и контакты',crm_deals:'Сделки',
 crm_tasks:'Задачи и сводка',crm_analytics:'Аналитика продаж',crm_sources:'Источники и каналы',
 telephony:'Телефония и звонки',broadcast:'Рассылки: шаблоны и каналы (чтение)',warehouse:'Склад, остатки, партии и история',
 marketplace:'Просмотр состояния маркетплейса и готовности склада',marketplace_transition:'Подключать, активировать, приостанавливать и возобновлять склад',
 warehouse_material_create:'Добавлять материалы',warehouse_material_edit:'Редактировать материалы и минимальные остатки',warehouse_material_delete:'Архивировать материалы',warehouse_material_restore:'Восстанавливать материалы из архива',
 warehouse_operations:'Проводить приход, начальные остатки, инвентаризацию, перемещения и списания',warehouse_configuration:'Добавлять склады, поставщиков и единицы измерения',warehouse_reversal:'Отменять складские списания с сохранением истории',
 whatsapp:'Чаты WhatsApp и история сообщений',whatsapp_reply:'Отправлять ответы клиентам через Wazzup',
};
const groupOrder=['HMS','CRM','Laboratory','Price','Directories','Warehouse','Marketplace','Finance','WhatsApp','Management'];
const groupLabels={Marketplace:'Маркетплейс',HMS:'HMS',CRM:'CRM',Laboratory:'Лаборатории',Price:'Прайс и услуги',Directories:'Справочники',Finance:'Финансы',Warehouse:'Склад',WhatsApp:'WhatsApp',Management:'Управление'};
const requiredRead=key=>key==='whatsapp_reply'?'whatsapp':key==='marketplace_transition'?'marketplace':key.startsWith('warehouse_')?'warehouse':null;
const formatExpiry=v=>new Date(v*1000).toLocaleDateString('ru-RU');

export default function McpMarketplaceCard(){
 const [data,setData]=useState(null),[open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [name,setName]=useState(''),[sections,setSections]=useState([]),[confirmed,setConfirmed]=useState(false);
 const [editing,setEditing]=useState(null),[issued,setIssued]=useState(null),[copied,setCopied]=useState(false);
 const load=async()=>{try{const {data:next}=await apiClient.get('/modules/mcp');setData(next);setError('');return next;}catch(e){setError(handleApiError(e));return null;}};
 useEffect(()=>{load();},[]);
 const reset=()=>{setName('');setSections([]);setConfirmed(false);setEditing(null);setIssued(null);setCopied(false);};
 const close=()=>{if(!busy){reset();setOpen(false);}};
 const show=()=>{reset();setOpen(true);load();};
 const choose=(key)=>{
  setConfirmed(false);
  setSections(old=>{
   if(old.includes(key))return old.filter(x=>x!==key&&requiredRead(x)!==key);
   const next=[...old,key];const required=requiredRead(key);if(required&&!next.includes(required))next.push(required);return next;
  });
 };
 const selectAll=()=>{setSections(data.sections.filter(x=>x.allowed&&!x.action).map(x=>x.key));setConfirmed(false);};
 const edit=row=>{setEditing(row.id);setName(row.name);setSections(row.sections);setConfirmed(false);setIssued(null);setError('');};
 const copy=async(value)=>{try{await navigator.clipboard.writeText(value);setCopied(true);setTimeout(()=>setCopied(false),1700);}catch{setError('Не удалось скопировать. Выделите и скопируйте значение вручную.');}};
 const submit=async()=>{
  if(busy||!confirmed||!sections.length||!name.trim())return;setBusy(true);setError('');
  try{
   const payload={name:name.trim(),sections,confirmed:true};
   if(editing){await apiClient.patch('/modules/mcp/'+editing,payload);reset();}
   else {const {data:result}=await apiClient.post('/modules/mcp',payload);setIssued(result);setConfirmed(false);}
   await load();
  }catch(e){setError(handleApiError(e));}finally{setBusy(false);}
 };
 const revoke=async(row)=>{
  if(busy||!window.confirm('Отозвать ключ «'+row.name+'»? Подключённый ИИ сразу потеряет доступ.'))return;
  setBusy(true);setError('');try{await apiClient.delete('/modules/mcp/'+row.id);if(editing===row.id||issued?.connection.id===row.id)reset();await load();}catch(e){setError(handleApiError(e));}finally{setBusy(false);}
 };
 const active=data?.connections?.filter(c=>c.active)||[];
 const selectedActions=data?.sections?.filter(s=>s.action&&sections.includes(s.key))||[];
 return <>
  <article className="border border-curai-border bg-curai-surface rounded-lg p-5 flex flex-col gap-3">
   <div className="flex items-center justify-between"><span className="bg-curai-selected text-curai-blue rounded-lg p-3"><Plug size={24}/></span><span className={'text-xs font-medium flex gap-1 items-center '+(active.length?'text-curai-positive':'text-curai-muted')}>{active.length>0&&<CheckCircle2 size={14}/>} {data?(active.length?'Подключений: '+active.length:'Нет новых ключей'):'Проверка...'}</span></div>
   <h3 className="text-lg font-semibold text-curai-ink">MCP · AI-интеграции</h3>
   <p className="text-sm text-curai-muted">Подключайте ИИ к данным HMS, CRM, финансов, склада и WhatsApp. Управляйте доступом каждого подключения отдельно.</p>
   <div className="flex flex-wrap gap-1.5">{['HMS','CRM','Склад','Финансы','WhatsApp'].map(x=><span key={x} className="px-2 py-1 rounded bg-curai-subtle text-xs text-curai-muted">{x}</span>)}</div>
   <button type="button" className={buttonPrimaryClasses+' mt-auto'} onClick={show}><KeyRound size={15}/> Настроить MCP</button>
  </article>
  {open&&<Modal show title="Подключение ИИ через MCP" size="max-w-3xl" onClose={close}>
   <div className="space-y-5">
    {error&&<p role="alert" className="text-sm p-3 rounded bg-curai-negativeBg text-curai-negative">{error}</p>}
    <div className="bg-curai-subtle border border-curai-border rounded-lg p-4 text-sm space-y-2">
     <h3 className="font-semibold text-curai-ink">Инструкция по подключению</h3>
     <p>1. Выберите разделы, задайте имя подключения и создайте ключ. Ключ действует 30 дней, его можно отозвать в любой момент.</p>
     <p>2. В MCP-клиенте с поддержкой Streamable HTTP укажите адрес и заголовок Authorization: Bearer &lt;ключ&gt;.</p>
     <p>Для Grok: для включения склада выберите права маркетплейса, а для работы с остатками и документами отдельно права склада. После изменения режима или прав обновите список инструментов MCP (при необходимости переподключите клиент). В режиме подготовки нужна также галочка чтения маркетплейса.</p>
     <div className="flex gap-2 items-center"><code className="text-xs break-all flex-1">{data?.url||'https://medcrm.duckdns.org/api/reporting/mcp'}</code><button type="button" className={buttonSecondaryClasses} onClick={()=>copy(data?.url||'https://medcrm.duckdns.org/api/reporting/mcp')}><Copy size={14}/> Копировать</button></div>
     <p>3. Клиент получит только выбранные инструменты. В каждом инструменте чтения ресурс catalog покажет доступные операции и фильтры. Разрешения на запись включаются отдельно. Для удаления используется деактивация, без массового удаления и уничтожения истории. Для WhatsApp отдельно разрешите реальные ответы. OAuth-подключения с ранее выданными доступами не изменяются.</p>
     {copied&&<p className="text-curai-positive" role="status">Скопировано</p>}
    </div>
    {issued?<div className="border border-curai-border bg-curai-selected rounded-lg p-4 space-y-3">
     <h3 className="font-semibold">Ключ создан</h3>
     <p className="text-sm">Скопируйте ключ сейчас. Повторно он не отображается. Не публикуйте его и не отправляйте другим людям.</p>
     <div className="flex gap-2 items-center"><input aria-label="Ключ MCP" value={issued.token} readOnly className="min-w-0 flex-1 rounded border border-curai-border p-2 font-mono text-sm"/><button type="button" className={buttonSecondaryClasses} onClick={()=>copy(issued.token)}><Copy size={15}/> Копировать</button></div>
     <details className="text-sm"><summary className="cursor-pointer">Пример параметров подключения</summary><pre className="whitespace-pre-wrap break-all text-xs bg-curai-surface p-3 rounded mt-2">{JSON.stringify({url:issued.url,transport:'streamable-http',headers:{Authorization:'Bearer <ваш ключ>'}},null,2)}</pre></details>
     <button type="button" className={buttonPrimaryClasses} onClick={reset}>Готово</button>
    </div>:data&&<div className="space-y-4">
     <div className="flex justify-between items-center"><h3 className="font-semibold">{editing?'Изменить доступы':'Новое подключение'}</h3>{editing&&<button type="button" className={buttonSecondaryClasses} onClick={reset}>Отмена</button>}</div>
     <label className="block text-sm">Название подключения<input value={name} onChange={e=>{setName(e.target.value);setConfirmed(false);}} placeholder="Например, ИИ-администратор" maxLength={80} className="w-full mt-1 p-2 rounded border border-curai-border bg-curai-surface"/></label>
     <div className="flex flex-wrap items-center gap-2"><button type="button" className={buttonSecondaryClasses} onClick={selectAll}>Выбрать все для чтения</button><button type="button" className={buttonSecondaryClasses} onClick={()=>{setSections([]);setConfirmed(false);}}>Снять выбор</button><span className="text-xs text-curai-muted">Выбрано: {sections.length}</span></div>
     <div className="grid md:grid-cols-2 gap-3 items-start">
      {groupOrder.filter(group=>data.sections.some(s=>s.group===group)).map(group=><fieldset key={group} className="rounded-lg border border-curai-border p-3 space-y-2"><legend className="font-semibold px-1 text-sm">{groupLabels[group]||group}</legend>
       {data.sections.filter(s=>s.group===group).map(s=><label key={s.key} className={'flex items-start gap-2 text-sm '+(!s.allowed?'opacity-60':'')}>
        <input type="checkbox" checked={sections.includes(s.key)} disabled={busy||(!s.allowed&&!sections.includes(s.key))} onChange={()=>choose(s.key)} className="mt-1"/>
        <span>{labels[s.key]||s.title}{s.action&&<span className={'ml-1 text-xs font-medium '+(['delete','transition','inventory','reverse'].includes(s.action_kind)?'text-curai-negative':'text-curai-warning')}>{({create:'Добавление',edit:'Изменение',delete:'Удаление',transition:'Управление модулем',inventory:'Проведение операций',reverse:'Отмена списания',reply:'Отправка'})[s.action_kind]||'Действие'}</span>}{!s.allowed&&<small className="block text-curai-muted">Нет прав у владельца</small>}{!s.available&&<small className="block text-curai-muted">Сейчас недоступно в режиме склада; разрешение сохранится и вступит в силу при подходящем режиме.</small>}</span>
       </label>)}</fieldset>)}
     </div>
     <label className="flex gap-2 items-start text-sm p-3 bg-curai-subtle rounded"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/><span>Я разрешаю этому подключению получать данные выбранных разделов.{sections.includes('finance_cash')?' Разрешаю читать платёжные операции всей клиники, включая сотрудников и способы оплаты.':''}{sections.includes('whatsapp_reply')?' Также разрешаю отправлять реальные ответы клиентам в существующих чатах WhatsApp.':''}{selectedActions.some(s=>s.action_kind==='create'||s.action_kind==='edit')?' Разрешаю создавать и изменять выбранные справочные записи.':''}{sections.includes('marketplace_transition')?' Разрешаю управлять состоянием модуля склада; активация или пауза требует подтверждения конкретного действия.':''}{sections.includes('warehouse_operations')?' Разрешаю проводить реальные операции склада, включая инвентаризацию, приход, перемещение и списание.':''}{sections.includes('warehouse_reversal')?' Разрешаю отменять складские списания с сохранением журнала.':''}{sections.includes('doctor_rates_edit')?' Изменение ставок влияет на будущие начисления и расчёт по текущим настройкам.':''}{selectedActions.some(s=>s.action_kind==='delete')?' Разрешаю деактивацию выбранных справочных записей.':''}</span></label>
     <button type="button" disabled={busy||!name.trim()||!sections.length||!confirmed||sections.some(key=>!data.sections.find(s=>s.key===key)?.allowed)} className={buttonPrimaryClasses} onClick={submit}>{busy?'Сохранение...':editing?'Сохранить доступы':'Создать ключ'}</button>
    </div>}
    {data&&<div className="space-y-2"><h3 className="font-semibold">Подключения</h3>{!data.connections.length&&<p className="text-sm text-curai-muted">Подключений пока нет.</p>}{data.connections.map(row=><div key={row.id} className="border border-curai-border rounded-lg p-3 flex flex-wrap gap-2 items-center">
      <div className="min-w-0 flex-1"><div className="font-medium">{row.name} <span className={'text-xs '+(row.active?'text-curai-positive':'text-curai-muted')}>{row.active?'Активен':'Отозван / истёк'}</span></div><p className="text-xs text-curai-muted break-words">{row.sections.map(key=>labels[key]||key).join(' · ')}</p><p className="text-xs text-curai-muted">До {formatExpiry(row.expires_at)} · доступно {row.effective_sections?.length??row.sections.length} из {row.sections.length}</p></div>
      {row.active&&<><button type="button" disabled={busy} className={buttonSecondaryClasses} onClick={()=>edit(row)} aria-label={'Изменить '+row.name}><Pencil size={15}/></button><button type="button" disabled={busy} className={buttonSecondaryClasses} onClick={()=>revoke(row)} aria-label={'Отозвать '+row.name}><Trash2 size={15}/></button></>}
    </div>)}</div>}
    <p className="text-xs text-curai-muted flex gap-2"><ShieldCheck size={16}/> Доступ может включать медицинские и персональные данные. Выдавайте его только доверенному ИИ. Ключ не заменяет права сотрудника. Отключение склада или отзыв разрешения вступает в силу при следующем вызове. MCP не выдаёт ключи доступа к базе данных.</p>
   </div>
  </Modal>}
 </>;
}
