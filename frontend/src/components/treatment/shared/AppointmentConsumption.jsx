import React,{useEffect,useState} from 'react';
import Modal from '../../modals/Modal';
import ClinicalConsumption from './ClinicalConsumption';
import {buttonSecondaryClasses} from '../../modals/modalUtils';

export default function AppointmentConsumption({appointmentId,onClose}){
 const [proposal,setProposal]=useState(null),[error,setError]=useState('');
 const load=async()=>{setError('');try{const {apiClient}=await import('../../../api/config');const {data}=await apiClient.get('/warehouse/clinical/appointments/'+encodeURIComponent(appointmentId));setProposal(data);}catch(e){setError(typeof e.response?.data?.detail==='string'?e.response.data.detail:e.message);}};
 useEffect(()=>{load();},[appointmentId]);
 if(!proposal)return <Modal show title="Расход материалов на пациента" onClose={onClose} size="max-w-lg"><p>{error||'Загружаем выполненные процедуры…'}</p>{error&&<button type="button" className={buttonSecondaryClasses} onClick={load}>Повторить</button>}{' '}<button type="button" className={buttonSecondaryClasses} onClick={onClose}>Закрыть</button></Modal>;
 const standalone=proposal.standalone;
 const options=[...(proposal.options||[]),...(standalone?.services||[]).map(s=>({...s,source:'appointment',visits:[standalone.visit],materials:standalone.materials,patient_name:standalone.patient_name,doctor_name:standalone.doctor_name}))];
 return <ClinicalConsumption options={options} requireSelection={!proposal.options?.length&&options.length>1} blocked={proposal.blocked} onClose={onClose}/>;
}
