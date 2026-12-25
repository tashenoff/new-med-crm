import React,{useContext} from 'react';
import WarehouseModuleContext from '../context/WarehouseModuleContext';
import {useNavigate} from 'react-router-dom';
import WarehouseMaterials from '../components/warehouse/WarehouseMaterials';
import WarehouseLedger from '../components/warehouse/WarehouseLedger';

const WarehousePage = ({ user, warehouseView = 'warehouse-stock', onWarehouseSectionChange, onOpenAiChat, onCloseAiChat, aiChatSidebarOpen, materialRefreshTrigger }) => {
  const {mode,refresh}=useContext(WarehouseModuleContext);
  const navigate=useNavigate();
  const isNew=mode==='active'||(mode==='preparation'&&user?.role==='super_admin');
  if(mode===null)return <div className="bg-curai-surface rounded p-6 space-y-3"><p>Не удалось определить состояние склада.</p><button className="curai-button curai-button-secondary" onClick={refresh}>Обновить</button></div>;
  if(mode==='legacy')return <div className="bg-curai-surface border border-curai-border rounded-lg p-8 space-y-4"><h2 className="text-xl font-semibold text-curai-ink">Склад ещё не подключён</h2><p className="text-curai-muted">Подключите Склад 2.0 для учёта материалов, поступлений и списаний.</p>{user?.role==='super_admin'?<button className="curai-button curai-button-primary" onClick={()=>navigate('/marketplace')}>Открыть маркетплейс</button>:<p className="text-sm text-curai-muted">Для подключения обратитесь к суперадминистратору.</p>}</div>;
  if(mode==='paused')return <div className="bg-curai-surface rounded p-6 space-y-3"><h2 className="text-lg font-semibold">Склад приостановлен</h2><p>Партии, остатки и история сохранены. Операции недоступны.</p>{user?.role==='super_admin'&&<button className="curai-button curai-button-primary" onClick={()=>navigate('/marketplace')}>Маркетплейс</button>}</div>;
  if(!isNew)return <div className="bg-curai-surface border border-curai-border rounded p-6"><h2 className="text-lg font-semibold">Склад на подготовке</h2><p className="text-curai-muted mt-2">Суперадминистратор настраивает новый склад. Операции будут доступны после подключения.</p></div>;
  const renderSection = () => {
    if (warehouseView === 'warehouse-materials' || warehouseView === 'warehouse-deleted') {
      return <WarehouseMaterials
        user={user}
        viewKey={warehouseView}
        onOpenAiChat={onOpenAiChat}
        onCloseAiChat={onCloseAiChat}
        aiChatSidebarOpen={aiChatSidebarOpen}
        materialRefreshTrigger={materialRefreshTrigger}
      />;
    }

    return <WarehouseLedger user={user} onNavigate={onWarehouseSectionChange} view={warehouseView.replace('warehouse-', '')} />;
  };

  return (
    <div className="space-y-6">
      {mode==='preparation'&&<div className="rounded p-3 bg-curai-warningBg flex justify-between items-center gap-2"><span>Режим подготовки. Оформите начальные остатки; обычные движения и расход в HMS пока отключены.</span><button className="curai-button curai-button-secondary" onClick={()=>navigate('/marketplace')}>Маркетплейс</button></div>}
      {renderSection()}
    </div>
  );
};

export default WarehousePage;
