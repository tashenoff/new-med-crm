import { canAction, hasPermission } from '../utils/permissions.js';
import React, { useState, useEffect, useRef, useCallback, useContext } from 'react';
import { useAppointments } from '../hooks/useAppointments';
import { usePatients } from '../hooks/usePatients';
import { useDoctors } from '../hooks/useDoctors';
import { useRooms } from '../hooks/useRooms';
import { useGlobalRefresh } from '../hooks/useGlobalRefresh';
import { useModal } from '../context/ModalContext';
import CalendarView from '../components/calendar/CalendarView';
import NewCalendar from '../components/calendar/NewCalendar';
import DoctorCashbackWidget from '../components/loyalty/DoctorCashbackWidget';
import PatientBonusWidget from '../components/loyalty/PatientBonusWidget';
import { canRefundBooking } from '../components/modals/appointment/BookingDepositRefund';
import WarehouseModuleContext from '../context/WarehouseModuleContext';
import AppointmentConsumption from '../components/treatment/shared/AppointmentConsumption';

const CalendarPage = ({ user }) => {
  const {mode:warehouseMode}=useContext(WarehouseModuleContext);
  const canConsume=warehouseMode==='active'&&canAction(user,'warehouse_view','warehouse_edit','patients_view','patients_edit','calendar_view');
  const [warehouseVisit,setWarehouseVisit]=useState(null);

  const [currentDate, setCurrentDate] = useState(new Date());
  const [visibleRange, setVisibleRange] = useState(() => {
    const key = `${currentDate.getFullYear()}-${String(currentDate.getMonth() + 1).padStart(2, '0')}-${String(currentDate.getDate()).padStart(2, '0')}`;
    return { date_from: key, date_to: key };
  });
  const handleVisibleRangeChange = useCallback(({ date_from, date_to }) => {
    setVisibleRange(previous => previous.date_from === date_from && previous.date_to === date_to
      ? previous : { date_from, date_to });
  }, []);
  // Data hooks
  const appointmentsHook = useAppointments(visibleRange);
  const patientsHook = usePatients();
  const doctorsHook = useDoctors(user);
  const roomsHook = useRooms();
  const { refreshTriggers } = useGlobalRefresh();
  

  
  // Modal hook
  const { openModal, closeModal, updateModalProps, getModalProps } = useModal();

  // UI состояния
  const [pendingAppointment, setPendingAppointment] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  
  // Состояние формы записи
  const [currentAppointmentForm, setCurrentAppointmentForm] = useState({});
  const [currentEditingItem, setCurrentEditingItem] = useState(null);
  
  // Ref для хранения актуальной формы (решение проблемы с React batching)
  const appointmentFormRef = useRef({});
  const editingItemRef = useRef(null);

  // Форма записи теперь управляется через ModalContext

  // Загрузка данных при монтировании
  useEffect(() => {
    patientsHook.fetchPatients();
    doctorsHook.fetchDoctors();
  }, [patientsHook.fetchPatients, doctorsHook.fetchDoctors]);


  // Initial load and bookings outside the calendar share one refresh path.
  useEffect(() => {
    appointmentsHook.fetchAppointments().catch(() => setErrorMessage('Не удалось загрузить записи календаря'));
  }, [visibleRange.date_from, visibleRange.date_to, refreshTriggers.appointments, appointmentsHook.fetchAppointments]);

  useEffect(() => {
    patientsHook.fetchPatients();
  }, [refreshTriggers.patients, patientsHook.fetchPatients]);

  useEffect(() => {
    doctorsHook.fetchDoctors();
  }, [refreshTriggers.doctors, doctorsHook.fetchDoctors]);


  useEffect(() => {
    let request;
    const refresh = () => {
      request?.abort();
      request = new AbortController();
      roomsHook.fetchRooms(visibleRange, request.signal).catch(() => setErrorMessage('Не удалось загрузить расписание кабинетов'));
    };
    refresh();
    window.addEventListener('crm-room-schedules-changed', refresh);
    return () => {
      request?.abort();
      window.removeEventListener('crm-room-schedules-changed', refresh);
    };
  }, [visibleRange, refreshTriggers.rooms, roomsHook.fetchRooms]);

  // Автоматическое скрытие ошибок через 5 секунд
  useEffect(() => {
    if (errorMessage) {
      const timer = setTimeout(() => setErrorMessage(null), 5000);
      return () => clearTimeout(timer);
    }
  }, [errorMessage]);

  // Утилита для проверки пересечений времени
  const doTimesOverlapSimple = (start1, end1, start2, end2) => {
    if (!end1 || !end2) return false;
    
    const parseTime = (timeStr) => {
      const [hours, minutes] = timeStr.split(':').map(Number);
      return hours * 60 + minutes;
    };
    
    const start1Minutes = parseTime(start1);
    const end1Minutes = parseTime(end1);
    const start2Minutes = parseTime(start2);
    const end2Minutes = parseTime(end2);
    
    return start1Minutes < end2Minutes && end1Minutes > start2Minutes;
  };

  // Обработчики записей
  const handleNewAppointment = () => {
    const appointmentForm = {
      patient_id: '',
      doctor_id: '',
      appointment_date: '',
      appointment_time: '',
      end_time: '',
      price: '',
      deposit_type: '',
      deposit: 0,
      status: 'unconfirmed',
      reason: '',
      notes: '',
      patient_notes: '',
      room_id: ''
    };
    editingItemRef.current = null;
    appointmentFormRef.current = appointmentForm;
    setCurrentEditingItem(null);
    setCurrentAppointmentForm(appointmentForm);
    setErrorMessage(null);
    openModal('appointment', {
      appointmentForm,
      setAppointmentForm: (form) => {
        appointmentFormRef.current = form;
        setCurrentAppointmentForm(form);
        updateModalProps('appointment', { appointmentForm: form });
      },
      patients: patientsHook.patients,
      doctors: doctorsHook.doctors,
      editingItem: null,
      loading,
      errorMessage: null,
      onSave: handleSaveAppointment,
      onRefundRecorded: () => appointmentsHook.fetchAppointments(),
      onCreatePatient: handleCreatePatientFromAppointment,
      appointments: appointmentsHook.appointments,
      enableConsultations: true,
      allowReserveBooking: true,
      hideAddPlanForm: true // Скрываем форму добавления плана лечения в календаре
    });
  };

  const handleSlotClick = (date, time, roomId = null) => {
    // Автоматически вычисляем время окончания (по умолчанию 30 минут)
    const calculateEndTime = (startTime, durationMinutes = 30) => {
      const [hours, minutes] = startTime.split(':').map(Number);
      const totalMinutes = hours * 60 + minutes + durationMinutes;
      const endHours = Math.floor(totalMinutes / 60);
      const endMinutes = totalMinutes % 60;
      return `${endHours.toString().padStart(2, '0')}:${endMinutes.toString().padStart(2, '0')}`;
    };
    
    const appointmentForm = {
      patient_id: '',
      doctor_id: '',
      appointment_date: date,
      appointment_time: time,
      end_time: calculateEndTime(time, 30), // По умолчанию 30 минут
      duration: 30, // Добавляем поле длительности
      price: '',
      deposit_type: '',
      deposit: 0,
      status: 'unconfirmed',
      reason: '',
      notes: '',
      patient_notes: '',
      room_id: roomId || ''
    };
    
    // Сохраняем данные в локальном состоянии и ref
    setCurrentAppointmentForm(appointmentForm);
    setCurrentEditingItem(null);
    appointmentFormRef.current = appointmentForm;
    editingItemRef.current = null;
    
    const modalProps = {
      appointmentForm,
      setAppointmentForm: (form) => {
        console.log('🔥 DEBUG: setAppointmentForm вызван с:', form);
        console.log('🔥 DEBUG: form.patient_id:', form.patient_id);
        appointmentFormRef.current = form; // Сохраняем в ref немедленно
        setCurrentAppointmentForm(form);
        updateModalProps('appointment', { appointmentForm: form });
      },
      patients: patientsHook.patients,
      doctors: doctorsHook.doctors,
      editingItem: null,
      loading,
      errorMessage: null,
      onSave: handleSaveAppointment,
      onRefundRecorded: () => appointmentsHook.fetchAppointments(),
      onCreatePatient: handleCreatePatientFromAppointment,
      appointments: appointmentsHook.appointments,
      enableConsultations: true,
      allowReserveBooking: true,
      hideAddPlanForm: true // Скрываем форму добавления плана лечения в календаре
    };
    
    openModal('appointment', modalProps);
  };

  const handleEditAppointment = (appointment) => {
    const appointmentForm = {
      patient_id: appointment.patient_id,
      doctor_id: appointment.doctor_id,
      reserve_booking: Boolean(appointment.reserve_booking),
      room_id: appointment.room_id || '',
      appointment_date: appointment.appointment_date,
      appointment_time: appointment.appointment_time,
      end_time: appointment.end_time || '',
      price: appointment.price || '',
      deposit_type: appointment.deposit_type || '',
      deposit: appointment.deposit ?? 0,
      payment_type_id: appointment.payment_type_id || '',
      payment_type_name: appointment.payment_type_name || '',
      source: appointment.source || '',
      source_id: appointment.source_id || '',
      channel_id: appointment.channel_id || null,
      campaign_id: appointment.campaign_id || null,
      source_name: appointment.source_name || null,
      channel_name: appointment.channel_name || null,
      campaign_name: appointment.campaign_name || null,
      status: appointment.status || 'unconfirmed',
      reason: appointment.reason || '',
      notes: appointment.notes || '',
      patient_notes: appointment.patient_notes || ''
    };
    
    // Сохраняем данные в локальном состоянии и ref
    setCurrentAppointmentForm(appointmentForm);
    setCurrentEditingItem(appointment);
    appointmentFormRef.current = appointmentForm;
    editingItemRef.current = appointment;
    
    const modalProps = {
      appointmentForm,
      setAppointmentForm: (form) => {
        console.log('🔥 DEBUG: setAppointmentForm (edit) вызван с:', form);
        appointmentFormRef.current = form; // Сохраняем в ref немедленно
        setCurrentAppointmentForm(form);
        updateModalProps('appointment', { appointmentForm: form });
      },
      patients: patientsHook.patients,
      doctors: doctorsHook.doctors,
      editingItem: appointment,
      loading,
      errorMessage: null,
      onSave: handleSaveAppointment,
      onRefundRecorded: () => appointmentsHook.fetchAppointments(),
      onCreatePatient: handleCreatePatientFromAppointment,
      appointments: appointmentsHook.appointments,
      enableConsultations: true,
      allowReserveBooking: true,
      hideAddPlanForm: true // Скрываем форму добавления плана лечения в календаре
    };
    
    openModal('appointment', modalProps);
  };

  const handleSaveAppointment = async (formData) => {
    // formData приходит из AppointmentModal, это данные формы, а не event
    setLoading(true);
    setErrorMessage(null);
    
    // Используем переданные данные формы или ref для получения актуальных данных
    const appointmentForm = formData || appointmentFormRef.current;
    const editingItem = editingItemRef.current;
    
    console.log('🔥 DEBUG: appointmentFormRef.current:', appointmentForm);
    console.log('🔥 DEBUG: patient_id:', appointmentForm.patient_id);
    
    try {
      
      // Проверяем обязательные поля
      if (!appointmentForm.patient_id) {
        throw new Error('Выберите пациента!');
      }
      if (!appointmentForm.doctor_id) {
        throw new Error('Выберите врача!');
      }
      if (!appointmentForm.appointment_date) {
        throw new Error('Выберите дату!');
      }
      if (!appointmentForm.appointment_time) {
        throw new Error('Выберите время!');
      }
      
      // The server picks the next free interval for new bookings. Cached
      // calendar rows must not block that shared scheduling rule.
      let savedBooking;
      if (editingItem) {
        const appointmentId = editingItem.id || editingItem._id;
        
        // Отладка: логируем что передаем в updateAppointment
        console.log('📝 Обновляем запись через модальное окно:', {
          appointmentId,
          appointmentForm,
          end_time: appointmentForm.end_time
        });
        
        const result = await appointmentsHook.updateAppointment(appointmentId, appointmentForm);
        savedBooking = result.data;
        if (!result.success) {
          throw new Error(result.error);
        }
        
        // ОБНОВЛЯЕМ календарь после редактирования записи через модальное окно
        console.log('🔄 Обновляем календарь после редактирования записи');
        await appointmentsHook.fetchAppointments();
      } else {
        const result = await appointmentsHook.createAppointment(appointmentForm);
        savedBooking = result.data;
        if (!result.success) {
          throw new Error(result.error);
        }
        
        // ОБНОВЛЯЕМ календарь после создания новой записи
        console.log('🔄 Обновляем календарь после создания записи');
        await appointmentsHook.fetchAppointments();
      }
      
      if (savedBooking?.status === 'cancelled' && editingItem?.status !== 'cancelled' && Number(savedBooking.deposit) > 0 && !savedBooking.deposit_refunded_kzt && canRefundBooking(user)) {
        handleEditAppointment({ ...editingItem, ...savedBooking });
      } else {
        closeModal('appointment');
      }
      if(canConsume&&savedBooking?.status==='completed'&&editingItem?.status!=='completed')setWarehouseVisit(savedBooking.id||savedBooking._id);
      return savedBooking;
    } catch (error) {
      console.error('Error saving appointment:', error);
      const errorMessage = error.message || 'Ошибка при сохранении записи';
      setErrorMessage(errorMessage);
      updateModalProps('appointment', { errorMessage });
      throw error;
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteAppointment = async (id) => {
    if (window.confirm('Вы уверены, что хотите переместить эту запись в архив?')) {
      try {
        console.log('Archiving appointment:', id);
        const result = await appointmentsHook.updateAppointmentStatus(id, 'cancelled');
        
        if (!result.success) {
          throw new Error(result.error);
        }
        
        console.log('Appointment archived successfully');
        if (Number(result.data?.deposit) > 0 && !result.data?.deposit_refunded_kzt && canRefundBooking(user)) {
          const original = appointmentsHook.appointments.find(a => (a.id || a._id) === id);
          handleEditAppointment({ ...original, ...result.data });
        }
      } catch (error) {
        console.error('Error archiving appointment:', error);
        setErrorMessage('Ошибка при архивировании записи');
      }
    }
  };

  const handleStatusChange = async (appointmentId, newStatus) => {
    const before=appointmentsHook.appointments.find(a=>(a.id||a._id)===appointmentId);
    console.log(' Смена статуса:', appointmentId, newStatus);
    try {
      const result = await appointmentsHook.updateAppointmentStatus(appointmentId, newStatus);
      if (!result.success) {
        throw new Error(result.error);
      }
      await appointmentsHook.fetchAppointments();
      
      if (!result.success) {
        throw new Error(result.error);
      }
      
      // Если прием завершен, можно добавить дополнительную логику
      if (newStatus === 'cancelled' && Number(result.data?.deposit) > 0 && !result.data?.deposit_refunded_kzt && canRefundBooking(user)) {
        const original = appointmentsHook.appointments.find(a => (a.id || a._id) === appointmentId);
        handleEditAppointment({ ...original, ...result.data });
      }
      if (newStatus === 'completed' && canConsume && before?.status!=='completed') setWarehouseVisit(appointmentId);
    } catch (error) {
      console.error('Error updating status:', error);
      setErrorMessage('Ошибка при обновлении статуса');
    }
  };

  const handleMoveAppointment = async (appointmentId, newDoctorId, newDate, newTime, newRoomId = null) => {
    console.log(`🎯 HANDLE MOVE: appointmentId=${appointmentId}, doctorId=${newDoctorId}, date=${newDate}, time=${newTime}, roomId=${newRoomId}`);
    try {
      setLoading(true);
      
      // Находим оригинальную запись чтобы сохранить все её данные
      const originalAppointment = appointmentsHook.appointments.find(apt => 
        (apt.id || apt._id) === appointmentId
      );
      
      console.log(`🔍 Найдена оригинальная запись:`, originalAppointment);
      
      if (!originalAppointment) {
        throw new Error('Запись не найдена');
      }
      
      // Пересчитываем end_time при перемещении
      let newEndTime = originalAppointment.end_time;
      if (originalAppointment.end_time && originalAppointment.appointment_time) {
        const originalStart = originalAppointment.appointment_time;
        const originalEnd = originalAppointment.end_time;
        
        // Вычисляем продолжительность в минутах
        const [startHour, startMin] = originalStart.split(':').map(Number);
        const [endHour, endMin] = originalEnd.split(':').map(Number);
        const durationMinutes = (endHour * 60 + endMin) - (startHour * 60 + startMin);
        
        // Вычисляем новый end_time
        const [newHour, newMin] = newTime.split(':').map(Number);
        const newEndTotalMinutes = (newHour * 60 + newMin) + durationMinutes;
        const newEndHour = Math.floor(newEndTotalMinutes / 60);
        const newEndMin = newEndTotalMinutes % 60;
        
        newEndTime = `${newEndHour.toString().padStart(2, '0')}:${newEndMin.toString().padStart(2, '0')}`;
        
        console.log(`⏰ Пересчитан end_time: ${originalStart}-${originalEnd} -> ${newTime}-${newEndTime} (${durationMinutes} мин)`);
      }

      // Сохраняем все данные оригинальной записи и обновляем только нужные поля
      const updateData = {
        ...originalAppointment,
        doctor_id: newDoctorId,
        appointment_date: newDate,
        appointment_time: newTime,
        room_id: newRoomId,
        end_time: newEndTime
      };
      
      // Удаляем поля которые не нужны для API
      delete updateData._id;
      delete updateData.id;
      
      const result = await appointmentsHook.updateAppointment(appointmentId, updateData);
      
      if (!result.success) {
        throw new Error(result.error);
      }
      
      // Принудительно обновляем календарь для отображения изменений
      await appointmentsHook.fetchAppointments();
    } catch (error) {
      console.error('Error moving appointment:', error);
      
      // Определяем тип ошибки для пользователя
      let userMessage = 'Ошибка при перемещении записи';
      if (error.message.includes('Time slot already booked')) {
        userMessage = 'Этот временной слот уже занят';
      } else if (error.message.includes('400')) {
        userMessage = 'Неверные данные для перемещения';
      }
      
      setErrorMessage(userMessage);
      
      // ВАЖНО: Обновляем календарь чтобы вернуть карточку на место
      await appointmentsHook.fetchAppointments();
    } finally {
      setLoading(false);
    }
  };

  const handleCloseAppointmentModal = () => {
    setShowAppointmentModal(false);
    setEditingItem(null);
    setAppointmentForm({
      patient_id: '',
      doctor_id: '',
      appointment_date: '',
      appointment_time: '',
      end_time: '',
      price: '',
      status: 'unconfirmed',
      reason: '',
      notes: '',
      patient_notes: '',
      room_id: ''
    });
  };

  // Создание пациента из записи
  const handleCreatePatientFromAppointment = async (newPatientData) => {
    try {
      setLoading(true);
      const result = await patientsHook.createPatient(newPatientData);
      
      if (result.success) {
        const newPatientId = result.data.id || result.data._id;
        const newPatient = result.data;
        
        // Обновляем форму записи с новым пациентом через ref
        const updatedForm = {
          ...appointmentFormRef.current,
          patient_id: newPatientId
        };
        appointmentFormRef.current = updatedForm;
        setCurrentAppointmentForm(updatedForm);
        
        // Добавляем нового пациента в текущий список пациентов для немедленного отображения
        const updatedPatients = [...patientsHook.patients, newPatient];
        
        // Обновляем пропсы модального окна с новым списком пациентов и формой
        updateModalProps('appointment', { 
          appointmentForm: updatedForm,
          patients: updatedPatients
        });
        
        // Фоновая загрузка для синхронизации с сервером
        patientsHook.fetchPatients();
        
        console.log('✅ Новый пациент создан и добавлен в список:', newPatientId);
      }
      
      return result;
    } catch (error) {
      console.error('Error creating patient from appointment:', error);
      return { success: false, error: 'Ошибка при создании пациента' };
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Error Message */}
      {errorMessage && (
        <div className="bg-curai-negativeBg border border-curai-negative text-curai-negative px-4 py-3 rounded mb-4">
          {errorMessage}
          <button 
            onClick={() => setErrorMessage(null)}
            className="float-right font-semibold text-curai-negative hover:text-curai-negative"
          >
            ×
          </button>
        </div>
      )}

      {/* Виджет кэшбэка для врачей */}
      {user?.role === 'doctor' && user?.id && hasPermission(user, 'payroll_view') && (
        <DoctorCashbackWidget doctorId={user.id} />
      )}

      {/* Виджет бонусов для пациентов */}
      {user?.role === 'patient' && user?.id && (
        <PatientBonusWidget patientId={user.id} />
      )}

      {/* Старый календарь (временно) */}
      <CalendarView
        appointments={appointmentsHook.appointments}
        rooms={roomsHook.rooms}
        patients={patientsHook.patients}
        doctors={doctorsHook.doctors}
        currentDate={currentDate}
        onDateChange={setCurrentDate}
        onVisibleRangeChange={handleVisibleRangeChange}
        user={user}
        onSlotClick={handleSlotClick}
        onEditAppointment={handleEditAppointment}
        onMoveAppointment={handleMoveAppointment}
        canEdit={canAction(user, 'calendar_view', 'calendar_edit')}
        onNewAppointment={handleNewAppointment}
        onStatusChange={handleStatusChange}
      />

      {warehouseVisit&&canConsume&&<AppointmentConsumption key={warehouseVisit} appointmentId={warehouseVisit} onClose={()=>setWarehouseVisit(null)}/>}
      {/* Модальные окна теперь управляются через ModalManager */}
    </div>
  );
};

export default CalendarPage;


