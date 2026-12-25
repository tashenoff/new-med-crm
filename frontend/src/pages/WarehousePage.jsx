import React,{useContext} from 'react';
import WarehouseModuleContext from '../context/WarehouseModuleContext';
import WarehouseMaterialsLegacy from '../components/warehouse/WarehouseMaterialsLegacy';
import WarehouseInventory from '../components/warehouse/WarehouseInventory';
import WarehouseAttention from '../components/warehouse/WarehouseAttention';
import {useNavigate} from 'react-router-dom';
import WarehouseMaterials from '../components/warehouse/WarehouseMaterials';
import WarehouseLedger from '../components/warehouse/WarehouseLedger';

const WarehousePage = ({ user, warehouseView = 'warehouse-stock', onWarehouseSectionChange, onOpenAiChat, onCloseAiChat, aiChatSidebarOpen, materialRefreshTrigger }) => {
  const {mode,refresh}=useContext(WarehouseModuleContext);
  const navigate=useNavigate();
  const isNew=mode==='active'||(mode==='preparation'&&user?.role==='super_admin');
  if(mode===null)return <div className="bg-curai-surface rounded p-6 space-y-3"><p>Не удалось определить состояние склада.</p><button className="curai-button curai-button-secondary" onClick={refresh}>Обновить</button></div>;
  if(mode==='paused')return <div className="bg-curai-surface rounded p-6 space-y-3"><h2 className="text-lg font-semibold">Склад приостановлен</h2><p>Партии, остатки и история сохранены. Операции недоступны.</p>{user?.role==='super_admin'&&<button className="curai-button curai-button-primary" onClick={()=>navigate('/marketplace')}>Маркетплейс</button>}</div>;
  if(!isNew){
    const legacyUser=mode==='preparation'?{...user,permissions:(user?.permissions||[]).filter(p=>!['warehouse_edit','warehouse_delete'].includes(p))}:user;
    const legacyView=['warehouse-materials','warehouse-deleted','warehouse-inventory','warehouse-attention'].includes(warehouseView)?warehouseView:'warehouse-materials';
    return <div className="space-y-4">{mode==='preparation'&&<p className="bg-curai-warningBg rounded p-3">Идёт подготовка нового склада. Старый учёт доступен только для чтения.</p>}{legacyView==='warehouse-inventory'?<WarehouseInventory user={legacyUser}/>:legacyView==='warehouse-attention'?<WarehouseAttention/>:<WarehouseMaterialsLegacy user={legacyUser} viewKey={legacyView} onOpenAiChat={mode==='legacy'?onOpenAiChat:undefined} onCloseAiChat={onCloseAiChat} aiChatSidebarOpen={aiChatSidebarOpen} materialRefreshTrigger={materialRefreshTrigger}/>}</div>;
  }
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
