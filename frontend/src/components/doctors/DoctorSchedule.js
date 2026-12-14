import RowActions from '../common/RowActions';
import { LoadingSpinner } from '../common/LoadingIndicator';
import { permissionProps } from '../../utils/permissions.js';
import { scheduleErrorMessage } from './scheduleValidation';
import React, { useState, useEffect, useMemo } from 'react';
import PanelHeader from '../common/PanelHeader';
import PagePanel from '../common/PagePanel';
import Modal from '../modals/Modal';
import MonthlyDoctorSchedule from './MonthlyDoctorSchedule';
import { inputClasses, selectClasses, buttonPrimaryClasses, buttonSecondaryClasses, tableClasses, tableHeaderClasses, tableRowClasses } from '../modals/modalUtils';

const DoctorSchedule = ({ doctors, user, canEdit, rooms = [] }) => {
  const [schedules, setSchedules] = useState([]);
  const [allRooms, setAllRooms] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [roomError, setRoomError] = useState('');
  const [success, setSuccess] = useState('');
  
  // Filters
  const [selectedScheduleType, setSelectedScheduleType] = useState('all');
  const [selectedShift, setSelectedShift] = useState('all');
  const [selectedDoctor, setSelectedDoctor] = useState('all');
  const [selectedRoom, setSelectedRoom] = useState('all');
  const [selectedMonth, setSelectedMonth] = useState(new Date().getMonth());
  const [selectedYear, setSelectedYear] = useState(new Date().getFullYear());
  
  // Pagination
  const [currentPage, setCurrentPage] = useState(1);
  const itemsPerPage = 10;
  
  // Modal states
  const [showAddModal, setShowAddModal] = useState(false);
  const [showFixedModal, setShowFixedModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [showWeekModal, setShowWeekModal] = useState(false);
  const [showMonthModal, setShowMonthModal] = useState(false);
  const [editingSchedule, setEditingSchedule] = useState(null);
  const [editSelectedDays, setEditSelectedDays] = useState([]);
  const [editDayTimes, setEditDayTimes] = useState({});
  const [editDayOfWeeks, setEditDayOfWeeks] = useState({});
  const [editSaving, setEditSaving] = useState(false);
  const [formData, setFormData] = useState({
    doctor_id: '',
    day_of_week: 0,
    start_time: '09:00',
    end_time: '18:00',
    room_id: '',
    schedule_type: 'fixed', // fixed, shift
    replacement_doctor_id: ''
  });
  
  // Week schedule state - для выбора нескольких дней
  const [weekScheduleData, setWeekScheduleData] = useState({
      doctor_id: '',
      room_id: '',
      selectedDays: [],
      default_start: '09:00',
      default_end: '18:00',
      dayTimes: {}
    });
    const [applyToAllDays, setApplyToAllDays] = useState(false);
  const [weekScheduleSaving, setWeekScheduleSaving] = useState(false);
  const [roomConflicts, setRoomConflicts] = useState({}); // {dayId: {is_available, conflicts}}

  const API = import.meta.env.VITE_BACKEND_URL;
  
  const months = [
    { value: 0, label: 'Январь' },
    { value: 1, label: 'Февраль' },
    { value: 2, label: 'Март' },
    { value: 3, label: 'Апрель' },
    { value: 4, label: 'Май' },
    { value: 5, label: 'Июнь' },
    { value: 6, label: 'Июль' },
    { value: 7, label: 'Август' },
    { value: 8, label: 'Сентябрь' },
    { value: 9, label: 'Октябрь' },
    { value: 10, label: 'Ноябрь' },
    { value: 11, label: 'Декабрь' }
  ];
  
  const daysOfWeek = [
    { id: 0, name: 'Понедельник' },
    { id: 1, name: 'Вторник' },
    { id: 2, name: 'Среда' },
    { id: 3, name: 'Четверг' },
    { id: 4, name: 'Пятница' },
    { id: 5, name: 'Суббота' },
    { id: 6, name: 'Воскресенье' }
  ];

  const years = useMemo(() => {
    const currentYear = new Date().getFullYear();
    return Array.from({ length: 5 }, (_, i) => currentYear - 2 + i);
  }, []);

  // Fetch all schedules when doctors list changes
  useEffect(() => {
    if (doctors && doctors.length > 0) {
      fetchAllSchedules();
    }
  }, [doctors]);

  // Fetch rooms on mount
  useEffect(() => {
    fetchRooms();
  }, []);

  const fetchRooms = async () => {
    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/rooms`, {
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        const data = await response.json();
        setAllRooms(data);
      }
    } catch (error) {
      console.error('Error fetching rooms:', error);
    }
  };

  const fetchAllSchedules = async () => {
    setLoading(true);
    setError('');
    
    try {
      const token = localStorage.getItem('token');
      const allSchedules = [];
      
      // Fetch schedules for all active doctors
      for (const doctor of doctors.filter(d => d.is_active)) {
        try {
          const response = await fetch(`${API}/api/doctors/${doctor.id}/schedule`, {
            headers: {
              'Authorization': `Bearer ${token}`,
              'Content-Type': 'application/json'
            }
          });

          if (response.ok) {
            const scheduleData = await response.json();
            // Add doctor info to each schedule
            scheduleData.forEach(schedule => {
              allSchedules.push({
                ...schedule,
                doctor_name: doctor.full_name,
                doctor_specialty: doctor.specialty,
                doctor_id: doctor.id
              });
            });
          }
        } catch (err) {
          console.error(`Error fetching schedule for doctor ${doctor.id}:`, err);
        }
      }
      
      // Also fetch room schedules to get room assignments
      try {
        const roomsResponse = await fetch(`${API}/api/rooms-with-schedule`, {
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          }
        });
        
        if (roomsResponse.ok) {
          const roomsData = await roomsResponse.json();
          
          // Map room info to schedules
          roomsData.forEach(room => {
            room.schedule?.forEach(roomSchedule => {
              const existingScheduleIdx = allSchedules.findIndex(
                s => s.doctor_id === roomSchedule.doctor_id && s.day_of_week === roomSchedule.day_of_week
              );
              
              if (existingScheduleIdx !== -1) {
                allSchedules[existingScheduleIdx].room_name = room.name;
                allSchedules[existingScheduleIdx].room_id = room.id;
              }
            });
          });
        }
      } catch (err) {
        console.error('Error fetching rooms with schedule:', err);
      }
      
      setSchedules(allSchedules);
    } catch (error) {
      setError('Ошибка при загрузке расписания');
      console.error('Error fetching schedules:', error);
    } finally {
      setLoading(false);
    }
  };

  // Group schedules by doctor for display
  const groupedSchedules = useMemo(() => {
    const grouped = {};
    
    schedules.forEach(schedule => {
      const key = schedule.doctor_id;
      if (!grouped[key]) {
        grouped[key] = {
          doctor_id: schedule.doctor_id,
          doctor_name: schedule.doctor_name,
          doctor_specialty: schedule.doctor_specialty,
          schedules: [],
          room_name: schedule.room_name || '-',
          schedule_type: 'fixed'
        };
      }
      grouped[key].schedules.push(schedule);
      if (schedule.room_name) {
        grouped[key].room_name = schedule.room_name;
      }
    });
    
    return Object.values(grouped);
  }, [schedules]);

  // Filter schedules
  const filteredSchedules = useMemo(() => {
    return groupedSchedules.filter(item => {
      // Filter by doctor
      if (selectedDoctor !== 'all' && item.doctor_id !== selectedDoctor) {
        return false;
      }
      
      // Filter by room
      if (selectedRoom !== 'all' && item.room_name !== selectedRoom && item.room_name !== allRooms.find(r => r.id === selectedRoom)?.name) {
        return false;
      }
      
      // Filter by schedule type
      if (selectedScheduleType !== 'all' && item.schedule_type !== selectedScheduleType) {
        return false;
      }
      
      return true;
    });
  }, [groupedSchedules, selectedDoctor, selectedRoom, selectedScheduleType]);

  // Pagination
  const totalPages = Math.ceil(filteredSchedules.length / itemsPerPage);
  const paginatedSchedules = filteredSchedules.slice(
    (currentPage - 1) * itemsPerPage,
    currentPage * itemsPerPage
  );

  // Check room availability before creating schedule
  const checkRoomAvailability = async (roomId, dayOfWeek, startTime, endTime) => {
    if (!roomId) return { is_available: true, conflicts: [] };
    
    try {
      const token = localStorage.getItem('token');
      const response = await fetch(
        `${API}/api/doctors/schedule/check-room-availability/${roomId}?day_of_week=${dayOfWeek}&start_time=${startTime}&end_time=${endTime}`,
        {
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          }
        }
      );
      
      if (response.ok) {
        return await response.json();
      }
      return { is_available: true, conflicts: [] };
    } catch (error) {
      console.error('Error checking room availability:', error);
      return { is_available: true, conflicts: [] };
    }
  };

  const handleCreateSchedule = async () => {
    if (!formData.room_id?.trim()) { setRoomError('Выберите кабинет'); return; }
    setRoomError('');
    if (!formData.doctor_id || !formData.start_time || !formData.end_time) {
      setError('Заполните все обязательные поля');
      return;
    }

    // Check room availability if room is selected
    if (formData.room_id) {
      const availability = await checkRoomAvailability(
        formData.room_id,
        formData.day_of_week,
        formData.start_time,
        formData.end_time
      );
      
      if (!availability.is_available) {
        const conflictInfo = availability.conflicts.map(c => 
          `${c.doctor_name} (${c.start_time}-${c.end_time})`
        ).join(', ');
        setError(`Кабинет занят в это время: ${conflictInfo}`);
        setTimeout(() => setError(''), 7000);
        return;
      }
    }

    try {
      const token = localStorage.getItem('token');
      
      // Use new endpoint that creates both doctor and room schedule
      const response = await fetch(`${API}/api/doctors/schedule/with-room`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          doctor_id: formData.doctor_id,
          day_of_week: parseInt(formData.day_of_week),
          start_time: formData.start_time,
          end_time: formData.end_time,
          room_id: formData.room_id || null
        })
      });

      if (response.ok) {
        const result = await response.json();
        const successMsg = formData.room_id 
          ? 'График добавлен успешно (врач + кабинет)' 
          : 'График добавлен успешно';
        setSuccess(successMsg);
        fetchAllSchedules();
        setShowAddModal(false);
        setShowFixedModal(false);
        resetForm();
        setTimeout(() => setSuccess(''), 3000);
      } else {
        const errorData = await response.json();
        setError(scheduleErrorMessage(errorData.detail) || 'Ошибка при создании графика');
        setTimeout(() => setError(''), 5000);
      }
    } catch (error) {
      setError('Ошибка соединения');
      console.error('Error creating schedule:', error);
      setTimeout(() => setError(''), 5000);
    }
  };

  const handleDeleteSchedule = async (doctorId, scheduleId) => {
    if (!window.confirm('Удалить этот график?')) return;

    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/doctors/${doctorId}/schedule/${scheduleId}`, {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        setSuccess('График удален успешно');
        fetchAllSchedules();
        setTimeout(() => setSuccess(''), 3000);
      } else {
        const errorData = await response.json();
        setError(scheduleErrorMessage(errorData.detail) || 'Ошибка при удалении графика');
        setTimeout(() => setError(''), 5000);
      }
    } catch (error) {
      setError('Ошибка соединения');
      console.error('Error deleting schedule:', error);
      setTimeout(() => setError(''), 5000);
    }
  };

  // Удаление всех расписаний врача
  const handleDeleteAllSchedules = async (doctorId, schedules) => {
    if (!schedules || schedules.length === 0) return;
    
    const daysNames = schedules.map(s => daysOfWeek[s.day_of_week]?.name).join(', ');
    if (!window.confirm(`Удалить ВСЕ расписания врача (${schedules.length} дн.: ${daysNames})?`)) return;

    setLoading(true);
    const token = localStorage.getItem('token');
    let deletedCount = 0;
    let failedCount = 0;

    for (const schedule of schedules) {
      try {
        const response = await fetch(`${API}/api/doctors/${doctorId}/schedule/${schedule.id}`, {
          method: 'DELETE',
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          }
        });
        if (response.ok) {
          deletedCount++;
        } else {
          failedCount++;
        }
      } catch (error) {
        failedCount++;
      }
    }

    setLoading(false);
    
    if (deletedCount > 0) {
      setSuccess(`Удалено ${deletedCount} из ${schedules.length} записей`);
      fetchAllSchedules();
    }
    if (failedCount > 0) {
      setError(`Не удалось удалить ${failedCount} записей`);
    }
    setTimeout(() => { setSuccess(''); setError(''); }, 5000);
  };

  // Открытие модалки редактирования
  const handleOpenEditModal = (item, scheduleIndex = 0) => {
    if (!item.schedules || item.schedules.length === 0) return;
    
    const schedule = item.schedules[scheduleIndex];
    setEditingSchedule({
      ...schedule,
      doctor_name: item.doctor_name,
      doctor_specialty: item.doctor_specialty,
      allSchedules: item.schedules,
      currentIndex: scheduleIndex
    });
    setFormData({
      doctor_id: item.doctor_id,
      day_of_week: schedule.day_of_week,
      start_time: schedule.start_time,
      end_time: schedule.end_time,
      room_id: item.room_id || '',
      schedule_type: 'fixed',
      replacement_doctor_id: ''
    });
    // Инициализируем выбор дней: по умолчанию выбран текущий день
    setEditSelectedDays([schedule.id]);
    const timesMap = {};
    const dayMap = {};
    (item.schedules || []).forEach((s) => {
      timesMap[s.id] = { start_time: s.start_time, end_time: s.end_time };
      dayMap[s.id] = s.day_of_week;
    });
    setEditDayTimes(timesMap);
    setEditDayOfWeeks(dayMap);
    setShowEditModal(true);
  };

  const getEditDayTimes = (scheduleId) => {
    return editDayTimes[scheduleId] || { start_time: '09:00', end_time: '18:00' };
  };

  const updateEditDayTime = (scheduleId, field, value) => {
    setEditSelectedDays(prev => prev.includes(scheduleId) ? prev : [...prev, scheduleId]);
    setEditDayTimes(prev => {
      const current = prev[scheduleId] || { start_time: '09:00', end_time: '18:00' };
      return { ...prev, [scheduleId]: { ...current, [field]: value } };
    });
  };

  // Обновление дня недели для конкретной записи расписания
  const updateEditDayOfWeek = (scheduleId, newDayOfWeek) => {
    setEditSelectedDays(prev => prev.includes(scheduleId) ? prev : [...prev, scheduleId]);
    setEditDayOfWeeks(prev => ({ ...prev, [scheduleId]: newDayOfWeek }));
  };

  // Переключение выбора дня для массового редактирования
  // Обычный клик — выбрать только этот день; Ctrl/Cmd+клик — добавить/убрать из набора
  const toggleEditDaySelection = (scheduleId, event) => {
    const multi = event?.ctrlKey || event?.metaKey;
    const target = editingSchedule?.allSchedules?.find(s => s.id === scheduleId);

    if (!multi) {
      setEditSelectedDays([scheduleId]);
      if (target) {
        setFormData(prev => ({
          ...prev,
          day_of_week: target.day_of_week
        }));
      }
      return;
    }

    setEditSelectedDays(prev => {
      if (prev.includes(scheduleId)) {
        if (prev.length === 1) return prev;
        return prev.filter(id => id !== scheduleId);
      }
      return [...prev, scheduleId];
    });
  };

  const selectAllEditDays = () => {
    if (!editingSchedule?.allSchedules) return;
    setEditSelectedDays(editingSchedule.allSchedules.map(s => s.id));
  };

  const selectWorkEditDays = () => {
    if (!editingSchedule?.allSchedules) return;
    const ids = editingSchedule.allSchedules
      .filter(s => s.day_of_week >= 0 && s.day_of_week <= 4)
      .map(s => s.id);
    if (ids.length > 0) setEditSelectedDays(ids);
  };

  const clearEditDaysSelection = () => {
    if (!editingSchedule) return;
    setEditSelectedDays([editingSchedule.id]);
  };

  // Обновление расписания (один день или несколько выбранных)
  const handleUpdateSchedule = async () => {
    if (!editingSchedule) {
      setError('Заполните все обязательные поля');
      return;
    }

    const idsToUpdate = editSelectedDays.length > 0
      ? editSelectedDays
      : [editingSchedule.id];

    const missingTime = idsToUpdate.some((id) => {
      const times = getEditDayTimes(id);
      return !times.start_time || !times.end_time;
    });
    if (missingTime) {
      setError('Укажите время начала и окончания для каждого выбранного дня');
      return;
    }

    setEditSaving(true);
    try {
      const token = localStorage.getItem('token');
      let updatedCount = 0;
      let lastError = '';

      for (const scheduleId of idsToUpdate) {
        const times = getEditDayTimes(scheduleId);
        const target = editingSchedule.allSchedules?.find(s => s.id === scheduleId);
        const dayOfWeek = (editDayOfWeeks[scheduleId] ?? target?.day_of_week ?? formData.day_of_week);

        if (formData.room_id) {
          const availability = await checkRoomAvailability(
            formData.room_id,
            dayOfWeek,
            times.start_time,
            times.end_time
          );

          if (!availability.is_available) {
            const isSameSchedule = availability.conflicts.some(
              c => c.doctor_id === formData.doctor_id
            );
            if (!isSameSchedule) {
              const conflictInfo = availability.conflicts.map(c =>
                `${c.doctor_name} (${c.start_time}-${c.end_time})`
              ).join(', ');
              lastError = `Кабинет занят: ${conflictInfo}`;
              continue;
            }
          }
        }

        const response = await fetch(`${API}/api/doctors/${formData.doctor_id}/schedule/${scheduleId}`, {
          method: 'PUT',
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          },
          body: JSON.stringify({
            day_of_week: parseInt(dayOfWeek),
            start_time: times.start_time,
            end_time: times.end_time,
            room_id: formData.room_id || null
          })
        });

        if (response.ok) {
          updatedCount += 1;
        } else {
          const errorData = await response.json();
          lastError = scheduleErrorMessage(errorData.detail) || 'Ошибка при обновлении графика';
        }
      }

      if (updatedCount > 0) {
        setSuccess(updatedCount > 1
          ? `График обновлён для ${updatedCount} дней`
          : 'График обновлён успешно');
        fetchAllSchedules();
        setShowEditModal(false);
        setEditingSchedule(null);
        setEditSelectedDays([]);
        setEditDayTimes({});
        setEditDayOfWeeks({});
        resetForm();
        setTimeout(() => setSuccess(''), 3000);
      } else {
        setError(lastError || 'Ошибка при обновлении графика');
        setTimeout(() => setError(''), 5000);
      }
    } catch (error) {
      setError('Ошибка соединения');
      console.error('Error updating schedule:', error);
      setTimeout(() => setError(''), 5000);
    } finally {
      setEditSaving(false);
    }
  };

  const resetForm = () => {
    setRoomError('');
    setFormData({
      doctor_id: '',
      day_of_week: 0,
      start_time: '09:00',
      end_time: '18:00',
      room_id: '',
      schedule_type: 'fixed',
      replacement_doctor_id: ''
    });
  };

  const resetWeekForm = () => {
    setRoomError('');
    setWeekScheduleData({
      doctor_id: '',
      room_id: '',
      selectedDays: [],
      default_start: '09:00',
      default_end: '18:00',
      dayTimes: {}
    });
    setRoomConflicts({});
  };

  const getDayTimes = (dayId, data = weekScheduleData) => {
    return data.dayTimes?.[dayId] || {
      start_time: data.default_start || '09:00',
      end_time: data.default_end || '18:00'
    };
  };

  const ensureDayTimes = (days, data) => {
    const next = { ...(data.dayTimes || {}) };
    days.forEach((dayId) => {
      if (!next[dayId]) {
        next[dayId] = {
          start_time: data.default_start || '09:00',
          end_time: data.default_end || '18:00'
        };
      }
    });
    Object.keys(next).forEach((key) => {
      if (!days.includes(Number(key))) delete next[key];
    });
    return next;
  };

  // Переключение выбора дня недели
  // Обычный клик — выбрать только этот день; Ctrl/Cmd+клик — добавить/убрать из набора
  const toggleDaySelection = (dayId, event) => {
    const multi = event?.ctrlKey || event?.metaKey;
    let newDays;
    if (!multi) {
      newDays = [dayId];
    } else {
      const isSelected = weekScheduleData.selectedDays.includes(dayId);
      newDays = isSelected
        ? weekScheduleData.selectedDays.filter(d => d !== dayId)
        : [...weekScheduleData.selectedDays, dayId].sort((a, b) => a - b);
    }
    updateWeekScheduleWithCheck({
      selectedDays: newDays,
      dayTimes: ensureDayTimes(newDays, weekScheduleData)
    });
  };

  // Выбрать все рабочие дни (Пн-Пт)
  const selectWorkDays = () => {
    const days = [0, 1, 2, 3, 4];
    updateWeekScheduleWithCheck({
      selectedDays: days,
      dayTimes: ensureDayTimes(days, weekScheduleData)
    });
  };

  // Выбрать все дни недели
  const selectAllDays = () => {
    const days = [0, 1, 2, 3, 4, 5, 6];
    updateWeekScheduleWithCheck({
      selectedDays: days,
      dayTimes: ensureDayTimes(days, weekScheduleData)
    });
  };

  // Очистить выбор дней
  const clearDaysSelection = () => {
    setWeekScheduleData(prev => ({
      ...prev,
      selectedDays: [],
      dayTimes: {}
    }));
    setRoomConflicts({});
  };

  const updateDayTime = (dayId, field, value) => {
      const selected = weekScheduleData.selectedDays.includes(dayId)
        ? weekScheduleData.selectedDays
        : [...weekScheduleData.selectedDays, dayId].sort((a, b) => a - b);
      // Режим "одно поле -> все выбранные дни": применяем введённое ко всем выбранным
      const newTimes = { ...(weekScheduleData.dayTimes || {}) };
      if (applyToAllDays && selected.length > 1) {
        selected.forEach((d) => {
          const t = getDayTimes(d);
          newTimes[d] = { start_time: t.start_time, end_time: t.end_time, [field]: value };
        });
      } else {
        const current = getDayTimes(dayId);
        newTimes[dayId] = { ...current, [field]: value };
      }
      const nextTimes = ensureDayTimes(selected, {
        ...weekScheduleData,
        dayTimes: newTimes
      });
      updateWeekScheduleWithCheck({ selectedDays: selected, dayTimes: nextTimes });
    };

  // Проверка занятости кабинета для выбранных дней
  const checkWeekRoomAvailability = async (roomId, days, data) => {
    if (!roomId || days.length === 0) {
      setRoomConflicts({});
      return;
    }

    const newConflicts = {};
    for (const dayId of days) {
      const times = getDayTimes(dayId, data);
      const result = await checkRoomAvailability(roomId, dayId, times.start_time, times.end_time);
      newConflicts[dayId] = result;
    }
    setRoomConflicts(newConflicts);
  };

  // Обновление weekScheduleData с проверкой кабинета
  const updateWeekScheduleWithCheck = (updates) => {
    const newData = { ...weekScheduleData, ...updates };
    setWeekScheduleData(newData);

    if (newData.room_id && newData.selectedDays.length > 0) {
      checkWeekRoomAvailability(newData.room_id, newData.selectedDays, newData);
    } else {
      setRoomConflicts({});
    }
  };

  // Сохранение недельного расписания
  const handleSaveWeekSchedule = async () => {
    if (!weekScheduleData.room_id?.trim()) { setRoomError('Выберите кабинет'); return; }
    setRoomError('');
    if (!weekScheduleData.doctor_id) {
      setError('Выберите врача');
      setTimeout(() => setError(''), 3000);
      return;
    }

    if (weekScheduleData.selectedDays.length === 0) {
      setError('Выберите хотя бы один день недели');
      setTimeout(() => setError(''), 3000);
      return;
    }

    const missingTime = weekScheduleData.selectedDays.some((dayOfWeek) => {
      const times = getDayTimes(dayOfWeek);
      return !times.start_time || !times.end_time;
    });
    if (missingTime) {
      setError('Укажите время начала и окончания для каждого выбранного дня');
      setTimeout(() => setError(''), 3000);
      return;
    }

    setWeekScheduleSaving(true);
    setError('');

    const token = localStorage.getItem('token');
    const results = { success: [], failed: [] };

    // Создаём расписание для каждого выбранного дня
    for (const dayOfWeek of weekScheduleData.selectedDays) {
      const times = getDayTimes(dayOfWeek);
      try {
        // Проверяем доступность кабинета если выбран
        if (weekScheduleData.room_id) {
          const availability = await checkRoomAvailability(
            weekScheduleData.room_id,
            dayOfWeek,
            times.start_time,
            times.end_time
          );

          if (!availability.is_available) {
            const dayName = daysOfWeek[dayOfWeek]?.name || dayOfWeek;
            const conflictInfo = availability.conflicts.map(c =>
              `${c.doctor_name} (${c.start_time}-${c.end_time})`
            ).join(', ');
            results.failed.push({
              day: dayName,
              reason: `Кабинет занят: ${conflictInfo}`
            });
            continue;
          }
        }

        // Используем endpoint с поддержкой кабинета
        const response = await fetch(`${API}/api/doctors/schedule/with-room`, {
          method: 'POST',
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          },
          body: JSON.stringify({
            doctor_id: weekScheduleData.doctor_id,
            day_of_week: dayOfWeek,
            start_time: times.start_time,
            end_time: times.end_time,
            room_id: weekScheduleData.room_id || null
          })
        });

        const dayName = daysOfWeek[dayOfWeek]?.name || dayOfWeek;

        if (response.ok) {
          results.success.push(dayName);
        } else {
          const errorData = await response.json();
          results.failed.push({
            day: dayName,
            reason: scheduleErrorMessage(errorData.detail) || 'Ошибка создания'
          });
        }
      } catch (err) {
        const dayName = daysOfWeek[dayOfWeek]?.name || dayOfWeek;
        results.failed.push({
          day: dayName,
          reason: 'Ошибка соединения'
        });
      }
    }

    setWeekScheduleSaving(false);

    // Формируем сообщение о результате
    if (results.success.length > 0 && results.failed.length === 0) {
      setSuccess(`Расписание успешно создано для: ${results.success.join(', ')}`);
      setShowWeekModal(false);
      resetWeekForm();
      fetchAllSchedules();
    } else if (results.success.length > 0 && results.failed.length > 0) {
      setSuccess(`Создано для: ${results.success.join(', ')}`);
      const failedMsg = results.failed.map(f => `${f.day}: ${f.reason}`).join('; ');
      setError(`Не удалось создать для: ${failedMsg}`);
      fetchAllSchedules();
    } else {
      const failedMsg = results.failed.map(f => `${f.day}: ${f.reason}`).join('; ');
      setError(`Ошибка создания расписания: ${failedMsg}`);
    }

    setTimeout(() => {
      setSuccess('');
      setError('');
    }, 7000);
  };

  const getMonthYearLabel = () => {
    return `${months[selectedMonth].label} ${selectedYear}`;
  };

  const formatScheduleInfo = (schedules) => {
    if (!schedules || schedules.length === 0) {
      return '-';
    }
    
    // Show schedule summary
    const days = schedules.map(s => daysOfWeek[s.day_of_week]?.name?.slice(0, 2)).join(', ');
    const times = schedules.length > 0 ? `${schedules[0].start_time}-${schedules[0].end_time}` : '';
    
    return `${times} (${days})`;
  };

  return (
    <div className="space-y-6">
      <PagePanel>
        <PanelHeader
          title="Расписание врачей"
          subtitle="Управление рабочим временем и графиком врачей"
          actions={canEdit && (
              <div className="flex gap-2 flex-wrap">
                <button
                  data-guide="add-doctor-schedule-btn"
                  onClick={() => setShowAddModal(true)}
                  className="px-4 py-2 bg-curai-blue text-white rounded-md hover:bg-curai-blue text-sm font-medium"
                 {...permissionProps(user, "calendar_view", "calendar_edit")}>
                  + График врача
                </button>
                <button
                  onClick={() => setShowWeekModal(true)}
                  className="px-4 py-2 bg-curai-positive text-white rounded-md hover:bg-curai-positive text-sm font-medium"
                >
                  📅 На неделю
                </button>
                <button type="button" onClick={() => { setSuccess(''); setShowMonthModal(true); }}
                  className="px-4 py-2 rounded-md border border-curai-control text-sm font-medium hover:border-curai-blue"
                  {...permissionProps(user, "calendar_view", "calendar_edit")}>
                  На месяц
                </button>
              </div>
            )}
        />

        <div className="curai-page-panel-body">
          {/* Статистика */}
          <div className="curai-page-panel-toolbar flex flex-wrap justify-between items-center gap-4">
            <div className="text-sm text-curai-muted">
              Врачей: {doctors.length} (активных: {doctors.filter(doctor => doctor.is_active).length})
            </div>
          </div>

          {/* Фильтры */}
          <div className="curai-page-panel-filters">
            <div className="flex flex-wrap gap-4 items-center">
              {/* Тип графика */}
              <select
                value={selectedScheduleType}
                onChange={(e) => setSelectedScheduleType(e.target.value)}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface "
              >
                <option value="all">Все графики</option>
                <option value="fixed">Фиксированный график</option>
                <option value="shift">Сменный график</option>
              </select>

              {/* Смены */}
              <select
                value={selectedShift}
                onChange={(e) => setSelectedShift(e.target.value)}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface "
              >
                <option value="all">Все смены</option>
                <option value="morning">Утренняя</option>
                <option value="evening">Вечерняя</option>
                <option value="night">Ночная</option>
              </select>

              {/* Врач */}
              <select
                value={selectedDoctor}
                onChange={(e) => setSelectedDoctor(e.target.value)}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface min-w-[200px]"
              >
                <option value="all">Любой врач</option>
                {doctors.filter(d => d.is_active).map(doctor => (
                  <option key={doctor.id} value={doctor.id}>
                    {doctor.full_name}
                  </option>
                ))}
              </select>

              {/* Кресло/Кабинет */}
              <select
                value={selectedRoom}
                onChange={(e) => setSelectedRoom(e.target.value)}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface min-w-[150px]"
              >
                <option value="all">Любой кабинет</option>
                {allRooms.map(room => (
                  <option key={room.id} value={room.id}>
                    {room.name}
                  </option>
                ))}
              </select>

              {/* Месяц */}
              <select
                value={selectedMonth}
                onChange={(e) => setSelectedMonth(parseInt(e.target.value))}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface "
              >
                {months.map(month => (
                  <option key={month.value} value={month.value}>
                    {month.label}
                  </option>
                ))}
              </select>

              {/* Год */}
              <select
                value={selectedYear}
                onChange={(e) => setSelectedYear(parseInt(e.target.value))}
                className="px-3 py-2 border border-curai-control rounded-md text-sm bg-curai-surface "
              >
                {years.map(year => (
                  <option key={year} value={year}>
                    {year}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Сообщения */}
          {error && (
            <div className="curai-page-panel-message bg-curai-negativeBg border border-curai-negative text-curai-negative px-4 py-3 rounded-md ">
              {error}
            </div>
          )}
          
          {success && (
            <div className="curai-page-panel-message bg-curai-positiveBg border border-curai-positive text-curai-positive px-4 py-3 rounded-md ">
              {success}
            </div>
          )}

          {/* Таблица расписания */}
          <div className="curai-page-panel-table overflow-x-auto">
            {loading ? (
              <div className="text-center py-8">
                <LoadingSpinner />
                <div className="text-curai-muted mt-2">Загружаем расписание...</div>
              </div>
            ) : (
              <table className={tableClasses}>
                <thead>
                  <tr className={tableHeaderClasses}>
                    <th className="px-6 py-3 text-left text-xs font-medium text-curai-muted uppercase tracking-wider ">
                      Врач
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-curai-muted uppercase tracking-wider ">
                      Дата
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-curai-muted uppercase tracking-wider ">
                      Сменный график работы
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-curai-muted uppercase tracking-wider ">
                      Кабинет
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-curai-muted uppercase tracking-wider ">
                      Заменяемый врач
                    </th>
                    {canEdit && (
                      <th className="px-6 py-3 text-right text-xs font-medium text-curai-muted uppercase tracking-wider ">
                        Действия
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-curai-border ">
                  {paginatedSchedules.length === 0 ? (
                    <tr>
                      <td colSpan={canEdit ? 6 : 5} className="px-6 py-8 text-center text-curai-muted">
                        <div className="text-2xl mb-2">📅</div>
                        <p>Расписание не найдено</p>
                        <p className="text-sm">Добавьте график врача</p>
                      </td>
                    </tr>
                  ) : (
                    paginatedSchedules.map((item, index) => (
                      <tr key={item.doctor_id} className={tableRowClasses}>
                        <td className="px-6 py-4">
                          <div className="font-medium text-curai-ink ">
                            {item.doctor_name}
                          </div>
                          {item.doctor_specialty && (
                            <div className="text-sm text-curai-muted ">
                              {item.doctor_specialty}
                            </div>
                          )}
                        </td>
                        <td className="px-6 py-4 text-curai-muted ">
                          {getMonthYearLabel()}
                        </td>
                        <td className="px-6 py-4">
                          <span className="text-curai-warning underline cursor-pointer hover:text-curai-warning">
                            Фиксированный график на месяц
                          </span>
                          <div className="text-sm text-curai-muted mt-1">
                            {formatScheduleInfo(item.schedules)}
                          </div>
                        </td>
                        <td className="px-6 py-4 text-curai-muted ">
                          {item.room_name || '-'}
                        </td>
                        <td className="px-6 py-4 text-curai-muted ">
                          -
                        </td>
                        {canEdit && (
                          <td className="px-6 py-4">
                            <RowActions>
                              <>
                                <RowActions.Item action="edit"
                                  onClick={() => handleOpenEditModal(item)}
                                  title="Редактировать"
                                />
                                <RowActions.Item action="delete"
                                  onClick={() => handleDeleteAllSchedules(item.doctor_id, item.schedules)}
                                  title={`Удалить все расписания (${item.schedules?.length || 0} дн.)`}
                                  {...permissionProps(user, "calendar_view", "calendar_delete")}
                                />
                              </>
                            </RowActions>
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}
          </div>

          {/* Пагинация */}
          <div className="curai-page-panel-footer flex flex-col sm:flex-row justify-between items-center gap-4">
            <div className="text-sm text-curai-muted ">
              Всего {filteredSchedules.length} записей
            </div>
            
            {totalPages > 1 && (
              <div className="flex items-center gap-1">
                {Array.from({ length: totalPages }, (_, i) => i + 1).map(page => (
                  <button
                    key={page}
                    onClick={() => setCurrentPage(page)}
                    className={`px-3 py-1 rounded ${
                      currentPage === page
                        ? "bg-curai-blue text-white"
                        : "bg-curai-subtle text-curai-ink hover:bg-curai-border "
                    }`}
                  >
                    {page}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </PagePanel>

      {/* Модальное окно добавления графика */}
      <Modal
        show={showAddModal || showFixedModal}
        onClose={() => {
          setShowAddModal(false);
          setShowFixedModal(false);
          resetForm();
        }}
        title={showFixedModal ? 'Добавить зафиксированный график' : 'Добавить график врача'}
      >
        <div className="space-y-4" data-guide-form="doctor-schedule">
          {error && <p role="alert" className="text-sm text-curai-negative">{error}</p>}
          <div>
            <label className="block text-sm font-medium mb-1 ">Врач *</label>
            <select
              value={formData.doctor_id}
              onChange={(e) => setFormData({ ...formData, doctor_id: e.target.value })}
              className={selectClasses}
              required
            >
              <option value="">Выберите врача</option>
              {doctors.filter(d => d.is_active).map(doctor => (
                <option key={doctor.id} value={doctor.id}>
                  {doctor.full_name} - {doctor.specialty}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium mb-1 ">День недели *</label>
            <select
              value={formData.day_of_week}
              onChange={(e) => setFormData({ ...formData, day_of_week: parseInt(e.target.value) })}
              className={selectClasses}
              required
            >
              {daysOfWeek.map(day => (
                <option key={day.id} value={day.id}>{day.name}</option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium mb-1 ">Время начала *</label>
              <input
                type="time"
                value={formData.start_time}
                onChange={(e) => setFormData({ ...formData, start_time: e.target.value })}
                className={inputClasses}
                required
              />
            </div>
            <div>
              <label className="block text-sm font-medium mb-1 ">Время окончания *</label>
              <input
                type="time"
                value={formData.end_time}
                onChange={(e) => setFormData({ ...formData, end_time: e.target.value })}
                className={inputClasses}
                required
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium mb-1 ">Кабинет *</label>
            <select
              value={formData.room_id}
              onChange={(e) => { setRoomError(''); setFormData({ ...formData, room_id: e.target.value }); }}
              id="doctor-schedule-room" aria-label="Кабинет" required aria-required="true" aria-invalid={Boolean(roomError)} aria-describedby={roomError ? 'doctor-schedule-room-error' : undefined}
              className={selectClasses}
            >
              <option value="">Выберите кабинет</option>
              {allRooms.map(room => (
                <option key={room.id} value={room.id}>
                  {room.name}
                </option>
              ))}
            </select>
            {roomError && <p id="doctor-schedule-room-error" role="alert" className="text-sm text-curai-negative mt-1">{roomError}</p>}
          </div>

          <div className="flex justify-end space-x-3 pt-4">
            <button
              onClick={() => {
                setShowAddModal(false);
                setShowFixedModal(false);
                resetForm();
              }}
              className={buttonSecondaryClasses}
            >
              Отмена
            </button>
            <button
              data-guide="save-doctor-schedule-btn"
              onClick={handleCreateSchedule}
              className={buttonPrimaryClasses}
              disabled={!formData.doctor_id}
             {...permissionProps(user, "calendar_view", "calendar_edit")}>
              Добавить
            </button>
          </div>
        </div>
      </Modal>

      {/* Модальное окно редактирования графика */}
      <Modal
        show={showEditModal}
        onClose={() => {
          setShowEditModal(false);
          setEditingSchedule(null);
          setEditSelectedDays([]);
          setEditDayTimes({});
          setEditDayOfWeeks({});
          resetForm();
        }}
        title="Редактировать график"
      >
        <div className="space-y-4">
          {editingSchedule && (
            <div className="bg-curai-selected border border-curai-control rounded-md p-3 mb-4">
              <div className="font-medium text-curai-blue ">
                {editingSchedule.doctor_name}
              </div>
              {editingSchedule.doctor_specialty && (
                <div className="text-sm text-curai-blue ">
                  {editingSchedule.doctor_specialty}
                </div>
              )}
            </div>
          )}

          {/* Выбор дней для редактирования */}
          {editingSchedule?.allSchedules && editingSchedule.allSchedules.length > 0 && (
            <div className="mb-4">
              <div className="flex items-center justify-between mb-2">
                <label className="block text-sm font-medium ">
                  Дни для изменения ({editSelectedDays.length} из {editingSchedule.allSchedules.length})
                </label>
                <div className="flex gap-2 text-xs">
                  <button type="button" onClick={selectAllEditDays} className="text-curai-blue hover:underline ">Все дни</button>
                  <button type="button" onClick={selectWorkEditDays} className="text-curai-blue hover:underline ">Пн–Пт</button>
                  <button type="button" onClick={clearEditDaysSelection} className="text-curai-muted hover:underline">Сбросить</button>
                </div>
              </div>
              <div className="space-y-2">
                {editingSchedule.allSchedules.map((schedule) => {
                  const selected = editSelectedDays.includes(schedule.id);
                  const times = getEditDayTimes(schedule.id);
                  return (
                    <div
                      key={schedule.id}
                      className={`px-3 py-2 rounded-md border-2 transition-all ${
                        selected
                          ? "bg-curai-selected border-curai-control"
                          : "bg-curai-surface border-curai-control "
                      }`}
                    >
                      <div className="flex items-center gap-3">
                        <div className="flex items-center gap-2 shrink-0">
                          <input
                            type="checkbox"
                            checked={selected}
                            onChange={() => {
                              setEditSelectedDays(prev => {
                                if (prev.includes(schedule.id)) {
                                  return prev.length > 1 ? prev.filter(id => id !== schedule.id) : prev;
                                }
                                return [...prev, schedule.id];
                              });
                            }}
                            className="w-4 h-4 text-curai-blue bg-curai-subtle border-curai-control rounded focus:ring-curai-focus focus:ring-2 "
                          />
                          <select
                            value={editDayOfWeeks[schedule.id] ?? schedule.day_of_week}
                            onChange={(e) => updateEditDayOfWeek(schedule.id, Number(e.target.value))}
                            className={`${selectClasses} py-1 w-[145px]`}
                          >
                            {daysOfWeek.map(day => (
                              <option key={day.id} value={day.id}>{day.name}</option>
                            ))}
                          </select>
                        </div>
                        <div className="flex items-center gap-2">
                          <input
                            type="time"
                            value={times.start_time}
                            onChange={(e) => updateEditDayTime(schedule.id, 'start_time', e.target.value)}
                            className={`${inputClasses} py-1`}
                          />
                          <span className="text-curai-muted">–</span>
                          <input
                            type="time"
                            value={times.end_time}
                            onChange={(e) => updateEditDayTime(schedule.id, 'end_time', e.target.value)}
                            className={`${inputClasses} py-1`}
                          />
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
              <p className="mt-2 text-xs text-curai-muted ">
                Время задаётся прямо у дня. Клик по названию дня выбирает только его; Ctrl+клик — несколько дней. Изменение времени автоматически включает день.
              </p>
            </div>
          )}

          <div>
            <label className="block text-sm font-medium mb-1 ">Кабинет</label>
            <select
              value={formData.room_id}
              onChange={(e) => setFormData({ ...formData, room_id: e.target.value })}
              className={selectClasses}
            >
              <option value="">Выберите кабинет</option>
              {allRooms.map(room => (
                <option key={room.id} value={room.id}>
                  {room.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex justify-end space-x-3 pt-4">
            <button
              onClick={() => {
                setShowEditModal(false);
                setEditingSchedule(null);
                setEditSelectedDays([]);
                setEditDayTimes({});
                setEditDayOfWeeks({});
                resetForm();
              }}
              className={buttonSecondaryClasses}
            >
              Отмена
            </button>
            <button
              onClick={handleUpdateSchedule}
              className={buttonPrimaryClasses}
              disabled={editSaving || editSelectedDays.length === 0}
            >
              {editSaving ? 'Сохранение...' : (editSelectedDays.length > 1 ? `Сохранить (${editSelectedDays.length} дн.)` : 'Сохранить')}
            </button>
          </div>
        </div>
      </Modal>

      {canEdit && showMonthModal && <MonthlyDoctorSchedule api={API} doctors={doctors} rooms={allRooms.length ? allRooms : rooms}
        onClose={() => setShowMonthModal(false)}
        onSaved={message => {
          setShowMonthModal(false);
          setSuccess(message);
          window.dispatchEvent(new Event('crm-room-schedules-changed'));
        }} />}

      {/* Модальное окно для создания недельного расписания */}
      <Modal show={showWeekModal} onClose={() => { setShowWeekModal(false); resetWeekForm(); }} title="Расписание на неделю" size="max-w-2xl">
        <div className="space-y-6">
          {error && <p role="alert" className="text-sm text-curai-negative">{error}</p>}
          <div>
            <label className="block text-sm font-medium mb-1 ">Врач *</label>
            <select value={weekScheduleData.doctor_id} onChange={(e) => setWeekScheduleData({ ...weekScheduleData, doctor_id: e.target.value })} className={selectClasses} required>
              <option value="">Выберите врача</option>
              {doctors.filter(d => d.is_active).map(doctor => (
                <option key={doctor.id} value={doctor.id}>{doctor.full_name} - {doctor.specialty}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium mb-2 ">
              Дни недели * <span className="text-curai-muted font-normal ml-2">(выбрано: {weekScheduleData.selectedDays.length})</span>
            </label>
            <div className="flex gap-2 mb-3">
              <button type="button" onClick={selectWorkDays} className="px-3 py-1 text-xs bg-curai-subtle hover:bg-curai-border text-curai-ink rounded-md border border-curai-control ">Пн-Пт</button>
              <button type="button" onClick={selectAllDays} className="px-3 py-1 text-xs bg-curai-subtle hover:bg-curai-border text-curai-ink rounded-md border border-curai-control ">Все дни</button>
              <button type="button" onClick={clearDaysSelection} className="px-3 py-1 text-xs bg-curai-subtle hover:bg-curai-border text-curai-ink rounded-md border border-curai-control ">Очистить</button>
                          </div>
                          <label className="flex items-center gap-2 mb-2 text-xs text-curai-muted cursor-pointer select-none">
                            <input type="checkbox" checked={applyToAllDays} onChange={(e) => setApplyToAllDays(e.target.checked)} className="w-3.5 h-3.5 accent-blue-600" />
                            Применять введённое время ко всем выбранным дням
                          </label>
                          <div className="space-y-2">
              {daysOfWeek.map(day => {
                const isSelected = weekScheduleData.selectedDays.includes(day.id);
                const times = getDayTimes(day.id);
                const conflict = roomConflicts[day.id];
                const hasConflict = conflict && !conflict.is_available;
                return (
                  <div
                    key={day.id}
                    className={`px-3 py-2 rounded-md border-2 transition-all ${
                      isSelected
                        ? hasConflict
                          ? "bg-curai-negativeBg border-curai-negative"
                          : "bg-curai-selected border-curai-control"
                        : "bg-curai-surface border-curai-control "
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={(e) => toggleDaySelection(day.id, e)}
                        className={`min-w-[140px] shrink-0 text-left px-3 py-2 rounded-md text-sm font-medium ${
                          isSelected ? "text-curai-blue " : "text-curai-ink "
                        }`}
                      >
                        {isSelected ? '✓ ' : ''}{day.name}
                      </button>
                      <div className="flex items-center gap-2">
                        <input
                          type="time"
                          value={times.start_time}
                          onChange={(e) => updateDayTime(day.id, 'start_time', e.target.value)}
                          className={`${inputClasses} py-1`}
                        />
                        <span className="text-curai-muted">–</span>
                        <input
                          type="time"
                          value={times.end_time}
                          onChange={(e) => updateDayTime(day.id, 'end_time', e.target.value)}
                          className={`${inputClasses} py-1`}
                        />
                      </div>
                    </div>
                    {hasConflict && (
                      <p className="mt-1 ml-[152px] text-xs text-curai-negative ">
                        Кабинет занят: {conflict.conflicts.map(c => `${c.doctor_name} (${c.start_time}–${c.end_time})`).join(', ')}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
            <p className="mt-2 text-xs text-curai-muted ">
              Время задаётся прямо у дня. Клик по названию дня выбирает только его; Ctrl+клик — несколько дней. Изменение времени автоматически включает день.
            </p>
          </div>

          <div>
            <label className="block text-sm font-medium mb-1 ">Кабинет *</label>
            <select aria-label="Кабинет" required aria-required="true" aria-invalid={Boolean(roomError)} aria-describedby={roomError ? "doctor-week-room-error" : undefined} value={weekScheduleData.room_id} onChange={(e) => { setRoomError(''); updateWeekScheduleWithCheck({ room_id: e.target.value }); }} className={selectClasses}>
              <option value="">Выберите кабинет</option>
              {allRooms.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}
            </select>
            {roomError && <p id="doctor-week-room-error" role="alert" className="text-sm text-curai-negative mt-1">{roomError}</p>}
          </div>

          {Object.values(roomConflicts).some(c => !c.is_available) && (
            <div className="bg-curai-warningBg border border-curai-warning rounded-md p-3 text-sm text-curai-warning ">
              ⚠️ Внимание: кабинет занят в некоторые дни. При сохранении эти дни будут пропущены.
            </div>
          )}

          <div className="flex justify-end space-x-3 pt-4 border-t ">
            <button onClick={() => { setShowWeekModal(false); resetWeekForm(); }} className={`px-4 ${buttonSecondaryClasses}`} disabled={weekScheduleSaving}>Отмена</button>
            <button onClick={handleSaveWeekSchedule} className={`px-4 ${buttonPrimaryClasses}`} disabled={weekScheduleSaving || !weekScheduleData.selectedDays.length || !weekScheduleData.doctor_id} {...permissionProps(user, "calendar_view", "calendar_edit")}>
              {weekScheduleSaving ? 'Сохранение...' : `Сохранить (${weekScheduleData.selectedDays.length} дн.)`}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};

export default DoctorSchedule;
