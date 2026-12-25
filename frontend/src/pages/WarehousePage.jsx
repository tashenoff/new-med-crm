import React from 'react';
import WarehouseMaterials from '../components/warehouse/WarehouseMaterials';
import WarehouseLedger from '../components/warehouse/WarehouseLedger';

const WarehousePage = ({ user, warehouseView = 'warehouse-stock', onWarehouseSectionChange, onOpenAiChat, onCloseAiChat, aiChatSidebarOpen, materialRefreshTrigger }) => {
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
      {renderSection()}
    </div>
  );
};

export default WarehousePage;
