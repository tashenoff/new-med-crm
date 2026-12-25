import React, { useState, useContext } from 'react';
import AuthContext from '../../../context/AuthContextValue';
import WarehouseModuleContext from '../../../context/WarehouseModuleContext';
import { canAction } from '../../../utils/permissions';
import ClinicalConsumption from './ClinicalConsumption';
import { completionRequest, ledgerFetch } from '../../../utils/accountingLedger';
export function useTreatmentExecution(plan, onUpdate) {
const [loading, setLoading] = useState(false);
const [warehouseOptions,setWarehouseOptions]=useState(null);
const user=useContext(AuthContext)?.user;
const {mode}=useContext(WarehouseModuleContext);
const canConsume=mode==='active'&&canAction(user,'warehouse_view','warehouse_edit','patients_view','patients_edit');
const offerMaterials=async (service=null,component=null,occurrenceId=null) => {
  if(!canConsume) return;
  try {
    const {apiClient}=await import('../../../api/config');
    const {data}=await apiClient.get('/warehouse/clinical/'+encodeURIComponent(plan.id));
    if(service){
      const filtered=data.filter(o=>o.service_row_id===service.service_row_id&&(o.component_id||null)===(component?.component_id||null)&&(!occurrenceId||o.occurrence_id===occurrenceId));
      if(filtered.length)setWarehouseOptions(filtered);
    }else setWarehouseOptions(data);
  } catch(error) {
    if(!service)alert(typeof error.response?.data?.detail==='string'?error.response.data.detail:error.message);
    else console.warn('Не удалось предложить расход; доступно повторное открытие из плана',error);
  }
};
const consumptionModal=warehouseOptions === null ? null : React.createElement(ClinicalConsumption,{planId:plan.id,options:warehouseOptions,onClose:()=>setWarehouseOptions(null)});

const API = import.meta.env.VITE_BACKEND_URL;
const markProcedureCompleted = async (service, component) => {
    if (loading) return;
    try {
      setLoading(true);
      const { path, payload } = completionRequest(plan, service, component);
      const updatedPlan = await ledgerFetch(`${API}${path}`, payload);
      if (onUpdate) await onUpdate(updatedPlan.plan || updatedPlan);
      const occurrenceId = payload.session_id || (path.includes("/occurrences/") ? decodeURIComponent(path.split("/").at(-2)) : null);
      await offerMaterials(service,component,occurrenceId);
    } catch (error) {
      console.error('Error marking procedure completed:', error);
      alert('Ошибка при отметке процедуры: ' + error.message);
    } finally {
      setLoading(false);
    }
  };
const executionCounts = service => {
    if (service.is_complex) {
      return (service.components || []).reduce((sum, part) => ({
        total: sum.total + (part.occurrence_ids?.length || part.quantity || 1),
        completed: sum.completed + (part.quantity_completed || 0)
      }), { total: 0, completed: 0 });
    }
    if (service.is_course || service.payment_type === 'per_session') {
      return { total: (service.sessions || []).length,
        completed: (service.sessions || []).filter(session => session.completed).length };
    }
    return { total: service.occurrence_ids?.length || service.quantity_total || service.quantity || 1,
      completed: service.quantity_completed || 0 };
  };
const calculateProgress = () => {
    const counts = plan.services.map(executionCounts).reduce((sum, part) => ({
      total: sum.total + part.total, completed: sum.completed + part.completed
    }), { total: 0, completed: 0 });
    return { ...counts, percentage: counts.total ? Math.round(counts.completed / counts.total * 100) : 0 };
  };
const progress = calculateProgress();
return { loading, markProcedureCompleted, executionCounts, progress, canConsume, offerMaterials, consumptionModal };
}
