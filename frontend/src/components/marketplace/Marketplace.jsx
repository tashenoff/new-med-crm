import React,{useEffect,useState} from 'react';
import {Store,Stethoscope,UsersRound,Package,Wallet,CheckCircle2,ArrowRight,ShieldCheck} from 'lucide-react';
import {useNavigate} from 'react-router-dom';
import {apiClient,handleApiError} from '../../api/config';
import PagePanel from '../common/PagePanel';
import PanelHeader from '../common/PanelHeader';
import Modal from '../modals/Modal';
import McpMarketplaceCard from './McpMarketplaceCard';
import {buttonPrimaryClasses,buttonSecondaryClasses} from '../modals/modalUtils';

const modeTitle={legacy:'Доступен для подключения',preparation:'Подготовка',active:'Подключён',paused:'Приостановлен'};
const modes={
 legacy:{label:'Начать настройку',action:'prepare',confirmation:'Обнаружены прежние данные склада. Сначала нужно сверить начальные остатки; обычные движения станут доступны после подключения.'},
 preparation:{label:'Подключить новый склад',action:'activate',confirmation:'Новый склад станет основным источником остатков. Старые цифры не переносятся автоматически. Убедитесь, что все склады сверены и закупочные цены подтверждены.'},
 active:{label:'Приостановить',action:'pause',confirmation:'Новые складские операции и списание из HMS будут недоступны. Существующие партии и история сохранятся. Возврата к неверным старым остаткам не будет.'},
 paused:{label:'Возобновить',action:'resume',confirmation:'Восстановится доступ к новому складу с сохранёнными партиями, остатками и историей.'},
};
const core=[{title:'HMS',icon:Stethoscope,description:'Пациенты, календарь, консультации и планы лечения.',link:'/calendar'},{title:'CRM',icon:UsersRound,description:'Заявки, воронка продаж, контакты и задачи.',link:'/crm-dashboard'},{title:'Финансы',icon:Wallet,description:'Поступления, расходы и расчёты сотрудников.',link:'/finance-dashboard'}];

export default function Marketplace({onModeChange}) {
 const navigate=useNavigate();
 const [data,setData]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[dialog,setDialog]=useState(null),[reconciled,setReconciled]=useState(false),[confirmed,setConfirmed]=useState(false);
 const load=async()=>{try{const {data}=await apiClient.get('/modules/marketplace');if(!modeTitle[data.mode])throw new Error('Состояние модуля недоступно');setData(data);setError('');onModeChange?.(data.mode);return data;}catch(e){setError(handleApiError(e));return null;}};
 useEffect(()=>{load();},[]);
 const show=(action,label,confirmation)=>{setDialog({action,label,confirmation});setReconciled(false);setConfirmed(false);setError('');};
 const connectEmpty=async()=>{
  if(busy||!data?.can_connect_directly)return;
  setBusy(true);setError('');
  try{
    const {data:next}=await apiClient.post('/modules/warehouse/transition',{action:'connect_empty',revision:data.revision,confirmed:true});
    setData(next);onModeChange?.(next.mode);navigate('/warehouse');
  }catch(e){setError(handleApiError(e));}finally{setBusy(false);}
 };
 const change=async()=>{
  if(!dialog||!confirmed||busy)return;
  setBusy(true);setError('');
  try{
    const {data:next}=await apiClient.post('/modules/warehouse/transition',{action:dialog.action,revision:data.revision,confirmed,reconciled});
    setData(next);onModeChange?.(next.mode);setDialog(null);
  }catch(e){setError(handleApiError(e));}finally{setBusy(false);}
 };
 return <PagePanel>
  <PanelHeader title="Маркетплейс" subtitle="Модули Curai · управляйте возможностями вашей клиники" onAction={load} actionLabel="Обновить"/>
  <div className="p-5 space-y-5">
   <div className="rounded-lg bg-curai-subtle border border-curai-border p-4 flex gap-4 items-start"><Store size={28} className="text-curai-blue shrink-0"/><div><h2 className="font-semibold text-curai-ink">Приложения для вашей клиники</h2><p className="text-sm text-curai-muted mt-1">Подключение модуля действует на всю клинику. Права отдельных сотрудников настраиваются отдельно, в разделе «Сотрудники».</p></div></div>
   {error&&!dialog&&<p role="alert" className="bg-curai-negativeBg text-curai-negative rounded p-3">{error}</p>}
   <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
   {core.map(({title,icon:Icon,description,link})=><article key={title} className="border border-curai-border bg-curai-surface rounded-lg p-5 flex flex-col gap-3"><div className="flex items-center justify-between"><span className="bg-curai-selected text-curai-blue rounded-lg p-3"><Icon size={24}/></span><span className="text-xs font-medium text-curai-positive flex items-center gap-1"><CheckCircle2 size={14}/> Подключён</span></div><h3 className="text-lg font-semibold text-curai-ink">{title}</h3><p className="text-sm text-curai-muted flex-1">{description}</p><div className="flex items-center justify-between gap-2"><span className="text-xs text-curai-muted">Базовый модуль</span><button type="button" className={buttonSecondaryClasses} onClick={()=>navigate(link)}>Открыть <ArrowRight size={14}/></button></div></article>)}
   <McpMarketplaceCard/>
   <article className="border border-curai-border bg-curai-surface rounded-lg p-5 flex flex-col gap-3">
    <div className="flex items-center justify-between"><span className="bg-curai-selected text-curai-blue rounded-lg p-3"><Package size={24}/></span><span className="text-xs font-medium text-curai-blue">{data?modeTitle[data.mode]:'Проверка статуса…'}</span></div>
    <div className="flex items-center gap-2"><h3 className="text-lg font-semibold text-curai-ink">Склад 2.0</h3><span className="text-xs bg-curai-selected text-curai-blue rounded px-2 py-1">Новый</span></div>
    <p className="text-sm text-curai-muted">Партионный учёт, поступления, перемещения, сроки годности и расход материалов в HMS.</p>
    {data?.mode==='legacy'&&<p className="text-xs text-curai-muted">{data.can_connect_directly?'Склад пока не использовался. Подключите модуль и начните заполнять материалы.':'Обнаружены прежние данные. Для подключения нужна начальная сверка.'}</p>}
    {data?.mode==='preparation'&&<div className="bg-curai-warningBg border border-curai-warning rounded-md p-3 text-sm"><strong>Подготовка склада</strong><p>Прежние данные сохраняются. Создайте склады, поставщиков и введите проверенные остатки.</p><p className="mt-2">Требуют сверки: {data.pending.length} · Сверено: {data.verified_count}</p>{data.pending.length>0&&<details className="mt-2"><summary>Материалы для сверки</summary><ul className="list-disc pl-4">{data.pending.map(m=><li key={m.id}>{m.name} · старая цифра {m.balance} {m.unit}</li>)}</ul></details>}</div>}
    {data?.mode==='active'&&<p className="text-xs text-curai-positive">Новый склад используется в HMS. История сохраняется независимо от состояния модуля.</p>}
    {data?.mode==='paused'&&<p className="text-xs text-curai-muted">Складские операции остановлены. Данные сохранены.</p>}
    <div className="mt-auto flex flex-wrap gap-2">
     {data&&<button type="button" disabled={busy||data.busy||(data.mode==='preparation'&&data.pending.length>0)} className={buttonPrimaryClasses} onClick={()=>data.mode==='legacy'&&data.can_connect_directly?connectEmpty():show(modes[data.mode].action,modes[data.mode].label,modes[data.mode].confirmation)}>{data.mode==='legacy'&&data.can_connect_directly?'Подключить склад':modes[data.mode].label}</button>}
     {data&&['preparation','active'].includes(data.mode)&&<button type="button" className={buttonSecondaryClasses} onClick={()=>navigate('/warehouse')}>{data.mode==='preparation'?'Настроить склад':'Открыть склад'}</button>}
     {data?.mode==='preparation'&&!data.has_journal&&<button type="button" className={buttonSecondaryClasses} onClick={()=>show('cancel_preparation','Отменить подготовку','Подготовка будет отменена. Созданные справочники сохранятся. Такое действие доступно только до оформления начальных остатков.')}>Отменить подготовку</button>}
    </div>
   </article>
   </div>
   <div className="flex gap-2 text-sm text-curai-muted items-center"><ShieldCheck size={18}/> Включение и приостановка модулей не удаляют данные. Базовые модули не отключаются из маркетплейса.</div>
  </div>
  {dialog&&<Modal show title={dialog.label} onClose={()=>!busy&&setDialog(null)} size="max-w-lg"><div className="space-y-4"><p>{dialog.confirmation}</p><label className="flex gap-2 items-start text-sm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Я понимаю последствия и подтверждаю переход.</label>{dialog.action==='activate'&&<label className="flex gap-2 items-start text-sm"><input type="checkbox" checked={reconciled} onChange={e=>setReconciled(e.target.checked)}/> Фактические остатки всех складов и цены проверены.</label>}{error&&<p role="alert" className="text-curai-negative">{error}</p>}<button type="button" disabled={busy||!confirmed||(dialog.action==='activate'&&!reconciled)} className={buttonPrimaryClasses} onClick={change}>{busy?'Сохраняем…':'Подтвердить'}</button> <button type="button" disabled={busy} className={buttonSecondaryClasses} onClick={()=>setDialog(null)}>Отмена</button></div></Modal>}
 </PagePanel>;
}
