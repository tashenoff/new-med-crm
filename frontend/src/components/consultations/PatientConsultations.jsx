import React, { useEffect, useRef, useState } from 'react';
import { FaChevronDown, FaChevronRight, FaFileMedical, FaUserMd, FaClipboardList, FaNotesMedical, FaStethoscope, FaCreditCard, FaFileAlt } from 'react-icons/fa';
import { canAction, permissionProps as documentPermissionProps } from '../../utils/permissions';
import { useGlobalRefresh } from '../../hooks/useGlobalRefresh';
import ConsultationSheetForm from './ConsultationSheetForm';

export default function PatientConsultations({ user, selectedPatient, showConsultationForm, setShowConsultationForm, onChanged }) {
  const currentPatientId = selectedPatient?.id || selectedPatient?._id;
  const API = import.meta.env.VITE_BACKEND_URL;
  const [consultationSheets, setConsultationSheets] = useState([]);
  const [archivingSheet, setArchivingSheet] = useState(null);
  const [archiveError, setArchiveError] = useState('');
  const [editingConsultation, setEditingConsultation] = useState(null);
  const [expandedConsultations, setExpandedConsultations] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const mounted = useRef(false);
  const loadRequest = useRef(0);
  const currentConsultationSheets = consultationSheets.filter(sheet => sheet.patient_id === currentPatientId);
  const { refreshTreatmentPlans, refreshAppointments, refreshCrmLeads, refreshCrmClients } = useGlobalRefresh();

  useEffect(() => {
    mounted.current = true;
    fetchConsultationSheets();
    return () => { mounted.current = false; ++loadRequest.current; };
  }, [currentPatientId]);

  const fetchConsultationSheets = async () => {
    const requestedPatient = currentPatientId;
    if (!requestedPatient || !canAction(user, 'patients_view')) return;
    const requestId = ++loadRequest.current;
    setLoading(true);
    setLoadError('');

    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/patients/${encodeURIComponent(requestedPatient)}/consultation-sheets`, {
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (!response.ok) throw new Error('Не удалось загрузить консультации');
      const sheets = await response.json();
      if (!Array.isArray(sheets)) throw new Error('Некорректный ответ сервера');
      if (mounted.current && requestId === loadRequest.current) setConsultationSheets(sheets);
    } catch (error) {
      if (mounted.current && requestId === loadRequest.current) setLoadError(error.message);
    } finally {
      if (mounted.current && requestId === loadRequest.current) setLoading(false);
    }
  };

  const handleSaveConsultation = async (formData) => {
    if (!canAction(user, 'patients_view', 'patients_edit') || formData.patient_id !== currentPatientId ||
        (editingConsultation && editingConsultation.patient_id !== currentPatientId)) throw new Error('Недостаточно прав или пациент изменился');
    try {
      const token = localStorage.getItem('token');
      const url = editingConsultation
        ? `${API}/api/consultation-sheets/${encodeURIComponent(editingConsultation.id)}`
        : `${API}/api/patients/${encodeURIComponent(currentPatientId)}/consultation-sheets`;

      const response = await fetch(url, {
        method: editingConsultation ? 'PUT' : 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(formData)
      });

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(typeof data?.detail === 'string' ? data.detail : JSON.stringify(data?.detail || response.status));
      }
    } catch (error) {
      console.error('Error saving consultation sheet:', error);
      throw error;
    }
  };

  const handleConsultationSaved = () => {
    if (mounted.current) {
      setShowConsultationForm(false);
      setEditingConsultation(null);
      fetchConsultationSheets();
      onChanged?.();
    }
    refreshTreatmentPlans?.();
    refreshAppointments?.();
  };

  const handleArchiveConsultation = async (sheet) => {
    if (archivingSheet || sheet.archived_at || sheet.patient_id !== currentPatientId ||
        !canAction(user, 'patients_view', 'patients_edit')) return;
    if (!window.confirm('Перенести консультационный лист в архив? Связанный расчёт не будет считаться долгом. Лист останется в истории.')) return;
    setArchiveError('');
    setArchivingSheet(sheet.id);
    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/consultation-sheets/${encodeURIComponent(sheet.id)}/archive`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (!response.ok) {
        const result = await response.json().catch(() => null);
        throw new Error(typeof result?.detail === 'string' ? result.detail : 'Не удалось архивировать консультационный лист.');
      }
      setExpandedConsultations(previous => ({ ...previous, [sheet.id]: false }));
      refreshTreatmentPlans?.();
      refreshCrmLeads?.();
      refreshCrmClients?.();
      if (mounted.current) await Promise.all([fetchConsultationSheets(), onChanged?.()]);
    } catch (error) {
      setArchiveError(error.message);
    } finally {
      setArchivingSheet(null);
    }
  };

  const handleDeleteConsultation = async (sheetId) => {
    if (!canAction(user, 'patients_view', 'patients_delete') || !currentConsultationSheets.some(sheet => sheet.id === sheetId && !sheet.archived_at)) return;
    if (!window.confirm('Удалить этот консультационный лист?')) return;

    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/consultation-sheets/${encodeURIComponent(sheetId)}`, {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        fetchConsultationSheets();
        onChanged?.();
        refreshTreatmentPlans?.();
      }
    } catch (error) {
      console.error('Error deleting consultation sheet:', error);
    }
  };

  // Печать консультационного листа: открывает новое окно с готовым к печати A4 документом
  const handlePrintConsultation = (sheet) => {
    if (!canAction(user, 'patients_view', 'patients_export') || sheet.patient_id !== currentPatientId) return;
    const patient = selectedPatient || {};
    const escapeHtml = (str) => {
      if (!str) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    };
    const nl2br = (str) => {
      if (!str) return '';
      return escapeHtml(str).replace(/\n/g, '<br/>');
    };

    const dateStr = sheet.consultation_date
      ? new Date(sheet.consultation_date).toLocaleDateString('ru-RU', {
          year: 'numeric', month: 'long', day: 'numeric'
        })
      : '';

    const icdList = (sheet.icd10_codes || [])
      .map((c) => `<div class="value">${escapeHtml(c.code)} — ${escapeHtml(c.name)}</div>`)
      .join('');

    const servicesList = (sheet.treatment_services || []).map((s) => {
      const main = `<tr>
        <td class="txt">${escapeHtml(s.service_name)}</td>
        <td class="num">${Number(s.quantity || 1)}</td>
        <td class="num">${Number(s.price_per_unit || 0).toLocaleString('ru-RU')}</td>
        <td class="num">${Number(s.total_price || 0).toLocaleString('ru-RU')}</td>
      </tr>`;
      // Для комплекса — состав: перечень услуг с ценой, количеством и скидкой
      let extra = '';
      if (s.is_complex && s.components && s.components.length) {
        const comps = s.components.map((c) => {
          const unit = Number(c.price || 0);
          const qty = Number(c.quantity || 1);
          const sum = unit * qty;
          const disc = (c.discount && c.discount > 0)
            ? `${Number(c.discount)}%`
            : (c.discount_amount && c.discount_amount > 0 ? `−${Number(c.discount_amount).toLocaleString('ru-RU')} ₸` : '');
          return `<div class="comp">
              <span>− ${escapeHtml(c.service_name)}</span>
              <span class="comp-meta">×${qty} · ${sum.toLocaleString('ru-RU')} ₸${disc ? `<i> · скидка ${disc}</i>` : ''}</span>
            </div>`;
        }).join('');
        extra = `<tr><td colspan="4"><div class="comp-list">${comps}</div></td></tr>`;
      }
      return main + extra;
    }).join('');

    const section = (title, content) => {
      if (!content) return '';
      return `
        <div class="section">
          <div class="section-title">${escapeHtml(title)}</div>
          <div class="value">${content}</div>
        </div>`;
    };

    const birthDate = patient.birth_date
      ? new Date(patient.birth_date).toLocaleDateString('ru-RU')
      : '';

    const printWindow = window.open('', '_blank', 'width=900,height=1200');
    if (!printWindow) {
      alert('Разрешите всплывающие окна для печати документа');
      return;
    }

    printWindow.document.write(`<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<title>Консультационный лист</title>
<style>
 * { box-sizing: border-box; }
 body {
 font-family: 'Times New Roman', 'Arial', sans-serif;
 font-size: 14px;
 color: #000;
 background: #fff;
 margin: 0;
 padding: 32px;
 }
 @page { size: A4; margin: 20mm; }
 .header {
 text-align: center;
 border-bottom: 2px solid #000;
 padding-bottom: 12px;
 margin-bottom: 18px;
 }
 .header .clinic { font-size: 16px; font-weight: bold; }
 .header .doc-title { font-size: 18px; font-weight: bold; margin-top: 6px; }
 .header .doc-date { font-size: 12px; color: #444; margin-top: 4px; }
 .info-table { width: 100%; margin-bottom: 16px; }
 .info-table td { padding: 4px 10px; vertical-align: top; }
 .info-table .label { font-weight: bold; color: #222; }
 .info-table .label::after { content: ':'; }
 .section { margin-bottom: 10px; page-break-inside: avoid; }
 .section-title {
 font-weight: bold;
 font-size: 14px;
 text-transform: uppercase;
 letter-spacing: 0.3px;
 margin-bottom: 4px;
 border-bottom: 1px solid #999;
 padding-bottom: 2px;
 }
 .value { white-space: normal; line-height: 1.5; margin-bottom: 6px; }
 .comp-list { padding: 4px 6px; background: #f7f7f7; border: 1px dashed #aaa; }
 .comp { display: flex; justify-content: space-between; gap: 12px; font-size: 12px; padding: 2px 0; }
 .comp-meta { color: #333; font-weight: normal; }
 .comp-meta i { color: #b00; font-style: italic; }
 .services-table { width: 100%; border-collapse: collapse; margin-bottom: 8px; }
 .services-table th, .services-table td {
 border: 1px solid #333;
 padding: 5px 8px;
 font-size: 13px;
 }
 .services-table th { background: #eee; text-align: left; }
 .num { text-align: right; }
 .txt { text-align: left; }
 .icd-item { border: 1px solid #333; padding: 4px 8px; margin: 3px 0; }
 .signature { margin-top: 30px; }
 .signature .line { border-bottom: 1px solid #000; width: 320px; height: 22px; display: inline-block; }
 .signature .caption { font-size: 12px; margin-top: 4px; }
 @media print {
 body { padding: 0; }
 }
</style>
</head>
<body>
 <div class="header">
 <div class="clinic">Медицинский центр</div>
 <div class="doc-title">Консультационный лист</div>
 <div class="doc-date">Дата консультации: ${escapeHtml(dateStr)}</div>
  </div>

  <table class="info-table">
    <tr>
      <td class="label">Пациент</td>
      <td>${escapeHtml(patient.full_name || '')}</td>
      <td class="label">Дата рождения</td>
      <td>${escapeHtml(birthDate)}</td>
    </tr>
    <tr>
      <td class="label">Телефон</td>
      <td>${escapeHtml(patient.phone || '')}</td>
      <td class="label">Врач</td>
      <td>${escapeHtml(sheet.doctor_name || '')}</td>
    </tr>
  </table>

  ${section('Жалобы', nl2br(sheet.complaints))}
  ${section('Анамнез заболевания', nl2br(sheet.anamnesis_morbi || sheet.anamnesis))}
  ${section('Анамнез жизни', nl2br(sheet.anamnesis_vitae))}
  ${section('Объективный осмотр', nl2br(sheet.examination))}
  ${section('Локальный статус', nl2br(sheet.local_status))}
  ${icdList ? `<div class="section"><div class="section-title">МКБ-10</div>${icdList}</div>` : ''}
  ${section('Диагноз', nl2br(sheet.diagnosis))}
  ${section('Назначенное лечение', nl2br(sheet.treatment))}
  ${servicesList ? `
    <div class="section">
      <div class="section-title">Назначенные услуги</div>
      <table class="services-table">
        <thead>
          <tr>
            <th>Услуга</th>
            <th class="num">Кол-во</th>
            <th class="num">Цена</th>
            <th class="num">Сумма</th>
          </tr>
        </thead>
        <tbody>${servicesList}</tbody>
      </table>
    </div>` : ''}
  ${section('Рекомендации', nl2br(sheet.recommendations))}
  ${section('Дополнительные заметки', nl2br(sheet.notes))}

  <div class="section signature">
    <div class="section-title">Подпись врача</div>
    <div class="line"></div>
    <div class="caption">${escapeHtml(sheet.doctor_name || '')}</div>
  </div>
</body>
</html>`);
    printWindow.document.close();

    // Ждём полной отрисовки и открываем диалог печати
    setTimeout(() => {
      printWindow.focus();
      printWindow.print();
    }, 300);
  };

  // Переключение сворачивания/разворачивания карточки консультации
  const toggleConsultation = (sheetId) => {
    setExpandedConsultations(prev => ({
      ...prev,
      [sheetId]: !(prev[sheetId] ?? !currentConsultationSheets.find(sheet => sheet.id === sheetId)?.archived_at)
    }));
  };

  if (!currentPatientId || !canAction(user, 'patients_view')) return null;
  return (
          <div className="curai-patient-consultations space-y-4">
            {!showConsultationForm ? (
              <>
                <div className="curai-consultations-heading flex justify-between items-center mb-4">
                  <h4 className="font-medium text-curai-ink">Консультационные листы</h4>
                  <button
                    type="button" onClick={() => { setEditingConsultation(null); setShowConsultationForm(true); }}
                    className="curai-button curai-button-primary"
                    data-guide="new-consultation-btn"
                   {...documentPermissionProps(user, "patients_view", "patients_edit")}>
                    + Добавить
                  </button>
                </div>

                {archiveError && <p role="alert" className="text-sm text-curai-negative">{archiveError}</p>}
                {/* Consultation Sheets List */}
                {loading ? <p className="text-curai-muted text-center py-8">Загрузка консультаций…</p> : loadError ? (
                  <div role="alert" className="text-sm text-curai-negative">{loadError} <button type="button" className="curai-button curai-button-secondary" onClick={fetchConsultationSheets}>Повторить</button></div>
                ) : currentConsultationSheets.length === 0 ? (
                  <p className="text-curai-muted text-center py-8">
                    Консультационные листы не найдены
                  </p>
                ) : (
                  <div className="space-y-3">
                    {currentConsultationSheets.map((sheet) => {
                      const isExpanded = expandedConsultations[sheet.id] ?? !sheet.archived_at;
                      return (
                        <div key={sheet.id} className="curai-consultation-card bg-curai-surface rounded-md shadow-none border border-curai-border overflow-hidden">
                          {/* Заголовок карточки - всегда видимый */}
                          <div

                            className="curai-consultation-card-header w-full px-4 py-3 flex items-center justify-between bg-curai-subtle transition-colors border-b border-curai-border"
                          >
                            <button type="button" onClick={() => toggleConsultation(sheet.id)} className="flex items-center space-x-3 min-w-0">
                              <div className={`transform transition-transform duration-200 ${isExpanded ? 'rotate-90' : ''}`}>
                                <FaChevronRight className="text-curai-muted text-sm" />
                              </div>
                              <FaFileMedical className="text-curai-blue" />
                              <div className="text-left min-w-0">
                                <h3 className="text-sm font-semibold text-curai-ink truncate">
                                  Консультация от {new Date(sheet.consultation_date).toLocaleDateString('ru-RU')}
                                </h3>
                                <div className="flex items-center space-x-2 text-xs text-curai-muted mt-0.5">
                                  <span className="flex items-center">
                                    <FaUserMd className="mr-1 text-curai-muted" />
                                    {sheet.doctor_name}
                                  </span>
                                  {sheet.archived_at && <span className="rounded bg-curai-selected px-2 py-0.5 font-medium text-curai-ink">В архиве</span>}
                                </div>
                                <div className="text-xs text-curai-muted mt-0.5 break-words">Автор: {sheet.created_by_name?.trim() || 'Не указан'}</div>
                              </div>
                            </button>
                            <div className="flex flex-wrap items-center justify-end gap-2 ml-2">
                              <button type="button"
                                onClick={(e) => { e.stopPropagation(); handlePrintConsultation(sheet); }}
                                className="px-2 py-1 text-curai-ink border border-curai-control rounded hover:bg-curai-subtle text-xs whitespace-nowrap"
                                title="Печать консультационного листа"
                               {...documentPermissionProps(user, "patients_view", "patients_export")}>
                                Печать
                              </button>
                              {!sheet.archived_at && <>
                              <button type="button"
                                onClick={() => handleArchiveConsultation(sheet)}
                                className="px-2 py-1 text-curai-ink border border-curai-control rounded hover:bg-curai-subtle text-xs whitespace-nowrap"
                                {...documentPermissionProps(user, "patients_view", "patients_edit")}
                                disabled={!!archivingSheet || !canAction(user, 'patients_view', 'patients_edit')}>
                                {archivingSheet === sheet.id ? 'Архивируем…' : 'В архив'}
                              </button>
                              <button type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setEditingConsultation(sheet);
                                  setShowConsultationForm(true);
                                }}
                                className="px-2 py-1 text-curai-blue border border-curai-control rounded hover:bg-curai-selected text-xs whitespace-nowrap"
                               {...documentPermissionProps(user, "patients_view", "patients_edit")}>
                                Редактировать
                              </button>
                              <button type="button"
                                onClick={(e) => { e.stopPropagation(); handleDeleteConsultation(sheet.id); }}
                                className="px-2 py-1 text-curai-negative border border-curai-negative rounded hover:bg-curai-negativeBg text-xs whitespace-nowrap"
                               {...documentPermissionProps(user, "patients_view", "patients_delete")}>
                                Удалить
                              </button>
                              </>}
                              {isExpanded ? <FaChevronDown className="text-curai-muted" /> : <FaChevronDown className="text-curai-muted rotate-180" />}
                            </div>
                          </div>

                          {/* Детальное содержимое - отображается только при раскрытии */}
                          {isExpanded && (
                            <div className="p-4">
                              {/* МКБ-10 коды */}
                              {sheet.icd10_codes && sheet.icd10_codes.length > 0 && (
                                <div className="mb-4">
                                  <div className="text-xs font-medium text-curai-ink mb-1">МКБ-10 коды:</div>
                                  <div className="flex flex-wrap gap-1">
                                    {sheet.icd10_codes.map((code) => (
                                      <span
                                        key={code.code}
                                        className="inline-flex items-center px-2 py-1 bg-curai-selected text-curai-blue rounded text-xs"
                                      >
                                        <span className="font-medium">{code.code}</span>
                                        <span className="ml-1 text-curai-blue">- {code.name}</span>
                                      </span>
                                    ))}
                                  </div>
                                </div>
                              )}

                              {/* Все поля консультации */}
                              <div className="curai-consultation-fields grid grid-cols-1 gap-3">
{sheet.complaints && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaClipboardList className="mr-1 text-curai-blue" />
                                      Жалобы
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.complaints}</div>
                                  </div>
                                )}
{sheet.anamnesis && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaNotesMedical className="mr-1 text-curai-positive" />
                                      Анамнез
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.anamnesis}</div>
                                  </div>
                                )}
{sheet.anamnesis_morbi && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaNotesMedical className="mr-1 text-curai-positive" />
                                      Анамнез заболевания
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.anamnesis_morbi}</div>
                                  </div>
                                )}
{sheet.anamnesis_vitae && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaNotesMedical className="mr-1 text-curai-positive" />
                                      Анамнез жизни
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.anamnesis_vitae}</div>
                                  </div>
                                )}
{sheet.local_status && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaStethoscope className="mr-1 text-curai-blue" />
                                      Локальный статус
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.local_status}</div>
                                  </div>
                                )}
{sheet.examination && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaStethoscope className="mr-1 text-curai-blue" />
                                      Объективный осмотр
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.examination}</div>
                                  </div>
                                )}
{sheet.diagnosis && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaUserMd className="mr-1 text-curai-warning" />
                                      Диагноз
                                    </div>
                                    <div className="text-sm text-curai-ink font-medium whitespace-pre-wrap">{sheet.diagnosis}</div>
                                  </div>
                                )}
{sheet.treatment && (
                                  <div className="bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaFileMedical className="mr-1 text-curai-negative" />
                                      Назначенное лечение
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.treatment}</div>
                                  </div>
                                )}
{sheet.treatment_services && sheet.treatment_services.length > 0 && (
                                  <div className="curai-consultation-wide bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaCreditCard className="mr-1 text-curai-positive" />
                                      Назначенные услуги
                                    </div>
                                    <div className="overflow-x-auto">
                                      <table className="w-full text-sm">
                                        <thead>
                                          <tr className="border-b border-curai-control">
                                            <th className="text-left py-1 px-2 text-curai-muted">Услуга</th>
                                            <th className="text-center py-1 px-2 text-curai-muted">Кол-во</th>
                                            <th className="text-right py-1 px-2 text-curai-muted">Цена</th>
                                            <th className="text-right py-1 px-2 text-curai-muted">Сумма</th>
                                          </tr>
                                        </thead>
                                        <tbody>
                                          {sheet.treatment_services.map((service, idx) => (
                                            <React.Fragment key={idx}>
                                              <tr className="border-b border-curai-border last:border-b-0">
                                                <td className="py-1 px-2 text-curai-ink">
                                                  {service.service_name}
                                                  {service.is_complex && <span className="ml-1 text-[10px] bg-curai-selected text-curai-blue px-1 rounded align-middle">Комплекс</span>}
                                                </td>
                                                <td className="text-center py-1 px-2 text-curai-ink">{service.quantity}</td>
                                                <td className="text-right py-1 px-2 text-curai-ink">{Number(service.price_per_unit).toLocaleString('ru-RU')} ₸</td>
                                                <td className="text-right py-1 px-2 text-curai-ink font-medium">
                                                  {Number(service.total_price).toLocaleString('ru-RU')} ₸
                                                  {service.discount_amount > 0 && (
                                                    <div className="text-[10px] text-curai-negative font-normal">скидка −{Number(service.discount_amount).toLocaleString('ru-RU')} ₸</div>
                                                  )}
                                                </td>
                                              </tr>
                                              {service.is_complex && service.components && service.components.length > 0 && (
                                                <tr key={`${idx}-comps`} className="bg-curai-selected border-b border-curai-border">
                                                  <td colSpan={4} className="py-1 px-2">
                                                    <div className="text-[11px] text-curai-muted mb-0.5">Что входит:</div>
                                                    {service.components.map((c, ci) => {
                                                      const unit = Number(c.price || 0);
                                                      const qty = Number(c.quantity || 1);
                                                      const sum = unit * qty;
                                                      const d = c.discount_amount ? `−${Number(c.discount_amount).toLocaleString('ru-RU')} ₸` : (c.discount ? `${Number(c.discount)}%` : '');
                                                      return (
                                                        <div key={ci} className="flex justify-between text-xs py-0.5">
                                                          <span className="text-curai-ink">− {c.service_name} ×{qty}</span>
                                                          <span className="text-curai-muted">{sum.toLocaleString('ru-RU')} ₸{d ? <span className="text-curai-negative"> · скидка {d}</span> : ''}</span>
                                                        </div>
                                                      );
                                                    })}
                                                  </td>
                                                </tr>
                                              )}
                                            </React.Fragment>
                                          ))}
                                        </tbody>
                                      </table>
                                    </div>
                                  </div>
                                )}
{sheet.recommendations && (
                                  <div className="curai-consultation-wide bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaClipboardList className="mr-1 text-curai-warning" />
                                      Рекомендации
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.recommendations}</div>
                                  </div>
                                )}
{sheet.notes && (
                                  <div className="curai-consultation-wide bg-curai-subtle rounded-md p-3 border border-curai-border">
                                    <div className="text-xs font-medium text-curai-ink mb-1 flex items-center">
                                      <FaFileAlt className="mr-1 text-curai-muted" />
                                      Дополнительные заметки
                                    </div>
                                    <div className="text-sm text-curai-ink whitespace-pre-wrap">{sheet.notes}</div>
                                  </div>
                                )}
</div>

                              <div className="text-xs text-curai-muted mt-3 pt-2 border-t border-curai-border">
                                Создано {new Date(sheet.created_at).toLocaleString('ru-RU')}
                                {' '}пользователем {sheet.created_by_name}
                                {sheet.updated_at && (
                                  <> · Обновлено {new Date(sheet.updated_at).toLocaleString('ru-RU')}</>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            ) : (
              <>

                <ConsultationSheetForm
                  patientId={currentPatientId}
                  editingSheet={editingConsultation}
                  authorName={user?.full_name}
                  onSave={handleSaveConsultation}
                  onSaved={handleConsultationSaved}
                  onCancel={() => {
                    setShowConsultationForm(false);
                    setEditingConsultation(null);
                  }}
                />
              </>
            )}


          </div>
  );
}
