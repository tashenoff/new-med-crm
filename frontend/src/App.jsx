import './theme/curai-workspace-background.css';
import SessionGate from './components/auth/SessionGate';
import { canOpenPath, hasPermission, homeForUser } from './utils/permissions';
import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Routes, Route, Navigate, useNavigate, useLocation } from 'react-router-dom';
import axios from 'axios';
import { useDoctors } from './hooks/useDoctors';
import Header from './components/layout/Header';
import Navigation from './components/layout/Navigation';
import ErrorMessage from './components/layout/ErrorMessage';
import InsightsBar from './components/insights/InsightsBar';
import WhatsAppWidget from './components/crm/telephony/WhatsAppWidget';


import AIChatSidebar from './components/layout/AIChatSidebar';

// Модальные компоненты перенесены в ModalManager

import DoctorSchedule from './components/doctors/DoctorSchedule';
import ServicePrices from './components/directory/ServicePrices';
import Laboratories from './components/directory/Laboratories';
import LabPriceStatistics from './components/directory/LabPriceStatistics';
import Rooms from './components/directory/Rooms';
import Specialties from './components/specialties/Specialties';
import PaymentTypes from './components/payment-types/PaymentTypes';
import ServicesReport from './components/reports/ServicesReport';

import EnhancedCrmDashboard from './components/crm/dashboard/EnhancedCrmDashboard';
import EnhancedLeadsView from './components/crm/leads/EnhancedLeadsView';
import ClientsView from './components/crm/clients/ClientsView';
import FunnelView from './components/crm/funnel/FunnelView';
import AcquisitionView from './components/crm/contacts/AcquisitionView';
import SourcesView from './components/crm/contacts/ContactsView';
import TasksView from './components/crm/tasks/TasksView';
import TaskTitles from './components/crm/directory/TaskTitles';
import TaskStatuses from './components/crm/directory/TaskStatuses';

import FinanceDashboard from './components/finance/dashboard/FinanceDashboard';
import IncomeView from './components/finance/income/IncomeView';
import ExpensesView from './components/finance/expenses/ExpensesView';
import SalariesView from './components/finance/salaries/SalariesView';
import AdminBonuses from './components/finance/AdminBonuses';
import ReportsView from './components/finance/reports/ReportsView';

import DoctorStatistics from './components/statistics/DoctorStatistics';
import TreatmentPlanStatistics from './components/statistics/TreatmentPlanStatistics';
import LoginForm from './components/auth/LoginForm';
import RegisterForm from './components/auth/RegisterForm';
import { CalendarPage, PatientsPage, DoctorsPage, WarehousePage, QualityAssessmentPage } from './pages';
import LoyaltyPage from './pages/LoyaltyPage';
import BroadcastPage from './pages/BroadcastPage';
import StaffManagementPage from './pages/StaffManagementPage';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ModalProvider } from './context/ModalContext';
import { NotificationProvider } from './context/NotificationContext';
import ModalManager from './components/modals/ModalManager';
import NotificationCenter from './components/notifications/NotificationCenter';
import LiveNotifications from './components/notifications/LiveNotifications';
import { useApi } from './hooks/useApi';
import { materialsApi } from './api/materials';
import {apiClient} from './api/config';
import WarehouseModuleContext from './context/WarehouseModuleContext';
import { GlobalRefreshProvider, useGlobalRefresh } from './hooks/useGlobalRefresh';
import { ThemeProvider } from './hooks/useTheme';
import { GuideProvider } from './context/GuideContext';
import { AppLoading } from './components/common/LoadingIndicator';
import { GuideTourModal, GuideTour } from './components/guide';
import './App.css';

const Marketplace = React.lazy(() => import('./components/marketplace/Marketplace'));
const HelpCenter = React.lazy(() => import('./features/help/HelpCenter'));

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

function ClinicApp() {
  const { user, logout } = useAuth();
  // API hook
  const api = useApi();
  
  
  // Doctors hook
  const doctorsHook = useDoctors(user);
  
  // Отладочная информация для врачей
  console.log('App.jsx - doctorsHook.doctors:', doctorsHook.doctors);
  console.log('App.jsx - doctors length:', doctorsHook.doctors.length);
  
  // Global refresh hook
  const { refreshTriggers } = useGlobalRefresh();
  
  // Auth hook

  
  // Router hooks
  const navigate = useNavigate();
  const location = useLocation();
  const canViewFinance = hasPermission(user, 'finance_view');
  const canManageFinance = canViewFinance;
  
  // Determine activeTab from current route
  const getActiveTabFromPath = (pathname) => {
    if (pathname === '/marketplace') return 'marketplace';
    if (pathname.startsWith('/warehouse')) return 'warehouse';
    if (pathname.startsWith('/calendar')) return 'calendar';
    if (pathname.startsWith('/patients')) return 'patients';
    if (pathname.startsWith('/broadcast')) return 'broadcast';
    if (pathname.startsWith('/doctors')) return 'doctors';
    if (pathname.startsWith('/statistics')) return 'statistics';
    if (pathname.startsWith('/treatment-statistics')) return 'treatment-statistics';
    if (pathname.startsWith('/doctor-statistics')) return 'doctor-statistics';
    if (pathname.startsWith('/lab-price-statistics')) return 'lab-price-statistics';
    if (pathname.startsWith('/service-prices')) return 'service-prices';
    if (pathname.startsWith('/specialties')) return 'specialties';
    if (pathname.startsWith('/payment-types')) return 'payment-types';
    if (pathname.startsWith('/room-management')) return 'room-management';
    if (pathname.startsWith('/doctor-schedule')) return 'doctor-schedule';
    if (pathname.startsWith('/loyalty')) return 'loyalty';
    if (pathname.startsWith('/quality-assessment')) return 'quality-assessment';
    if (pathname.startsWith('/services-report')) return 'services-report';
    if (pathname.startsWith('/crm')) return pathname.replace('/', '');
    if (pathname.startsWith('/finance')) return pathname.replace('/', '');
    return 'calendar';
  };

  const getSectionFromPath = (pathname) => {
    // Preserve existing task URLs, but show task management in the HMS workspace.
    if (['/crm-tasks', '/crm-task-titles', '/crm-task-statuses'].includes(pathname.replace(/\/$/, ''))) return 'hms';
    if (pathname.startsWith('/crm')) return 'crm';
    if (pathname.startsWith('/finance')) return 'finance';
    if (pathname.startsWith('/warehouse')) return 'warehouse';
    return 'hms';
  };
  
  const activeTab = getActiveTabFromPath(location.pathname);
  const [errorMessage, setErrorMessage] = useState(null);
  const [warehouseView, setWarehouseView] = useState('warehouse-materials');
  const [warehouseMode,setWarehouseMode]=useState(null);
  const moduleRequest=useRef(0);
  const applyWarehouseMode=useCallback(mode=>{moduleRequest.current+=1;setWarehouseMode(mode);},[]);
  const refreshModule=useCallback(async()=>{
    const request=++moduleRequest.current;
    try{
      const {data}=await apiClient.get('/modules/status');
      if(request!==moduleRequest.current)return;
      setWarehouseMode(['legacy','preparation','active','paused'].includes(data?.warehouse_mode)?data.warehouse_mode:null);
    }catch(e){if(request===moduleRequest.current)setWarehouseMode(e.response?.status===404?'legacy':null);}
  },[]);
  useEffect(()=>{refreshModule();},[refreshModule,location.pathname,user?.id]);
  useEffect(()=>{const onFocus=()=>refreshModule(); window.addEventListener('focus',onFocus); const timer=setInterval(onFocus,30000); return()=>{window.removeEventListener('focus',onFocus);clearInterval(timer);};},[refreshModule]);
  const newWarehouse=warehouseMode==='active'||(warehouseMode==='preparation'&&user?.role==='super_admin');
  useEffect(()=>{setWarehouseView(newWarehouse?'warehouse-stock':'warehouse-materials');},[newWarehouse,warehouseMode]);

  
  // Sync activeTab with URL changes
  useEffect(() => {
    if(location.pathname==='/marketplace')return;
    const newSection = getSectionFromPath(location.pathname);
    setActiveSection(newSection);
  }, [location.pathname]);
  
  // Navigation function that uses router
  const handleTabChange = (tab) => {
    navigate(`/${tab}`);
  };
  
  const [searchTerm, setSearchTerm] = useState('');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [activeSection, setActiveSection] = useState('hms');
  const [aiChatSidebarOpen, setAiChatSidebarOpen] = useState(false);

  const [currentChatBadge, setCurrentChatBadge] = useState(null);
  const [showMaterialForm, setShowMaterialForm] = useState(false);
  const [materialRefreshTrigger, setMaterialRefreshTrigger] = useState(0);

  // Управляем сайдбаром в зависимости от размера экрана
  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 1024) {
        setSidebarOpen(false);
      }
    };
    
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // Модальные окна перенесены в ModalContext
  
  // Clear error after some time
  useEffect(() => {
    if (errorMessage) {
      const timer = setTimeout(() => setErrorMessage(null), 5000);
      return () => clearTimeout(timer);
    }
  }, [errorMessage]);

  // Слушаем глобальный триггер обновления врачей
  useEffect(() => {
    if (refreshTriggers.doctors > 0) {
      console.log('🔄 App.jsx: Получен триггер обновления врачей, перезагружаем список');
      doctorsHook.fetchDoctors();
    }
  }, [refreshTriggers.doctors, doctorsHook.fetchDoctors]);

  // Permissions
  const canManagePatients = user?.role === 'admin' || user?.role === 'doctor';
  const canManageDoctors = user?.role === 'admin';

  // Функция переключения секций с автоматической установкой первого таба
  const handleSectionChange = (section) => {
    setActiveSection(section);
    if (section === 'warehouse') {
      setWarehouseView(newWarehouse?'warehouse-stock':'warehouse-materials');
    }
    
    // При переключении в CRM, устанавливаем первый CRM таб
    if (section === 'crm') {
      handleTabChange('crm-dashboard');
    } else if (section === 'finance') {
      handleTabChange(canViewFinance ? 'finance-dashboard' : hasPermission(user, 'payroll_view') ? 'finance-salaries' : 'finance-admin-bonuses');
    } else if (section === 'warehouse') {
      handleTabChange('warehouse');
    } else {
      // При переключении в HMS, устанавливаем календарь
      handleTabChange(hasPermission(user, 'calendar_view') ? 'calendar' : hasPermission(user, 'crm_tasks_view') ? 'crm-tasks' : homeForUser(user).replace(/^\//, ''));
    }
  };

  const handleWarehouseSectionChange = (viewKey) => {
    setWarehouseView(viewKey);
  };

  // Get available tabs based on user role
  const getAvailableTabs = () => {
    if (activeSection === 'crm') {
      return [
        { key: 'crm-dashboard', label: 'Дашборд' },
        { key: 'crm-leads', label: 'Сделки' },
        { key: 'crm-clients', label: 'Контакты' },
        { key: 'crm-deals', label: 'Воронка' },
        { key: 'crm-acquisition', label: 'Привлечение' },
        { key: 'crm-contacts', label: 'Источники' }
      ].filter(tab => canOpenPath(user, '/' + tab.key));
    }
    
    if (activeSection === 'warehouse') {
      return [{ key: 'warehouse', label: 'Склад' }];
    }
    
    // HMS tabs
    const tabs = [
      { key: 'calendar', label: 'Календарь' }
    ];
    if (hasPermission(user, 'crm_tasks_view')) tabs.push({ key: 'crm-tasks', label: 'Задачи' });
    
    if (user?.role === 'admin' || user?.role === 'doctor') {
      tabs.push({ key: 'patients', label: 'Пациенты' });
      tabs.push({ key: 'statistics', label: 'Статистика' });
      tabs.push({ key: 'treatment-statistics', label: 'Планы лечения' });
      tabs.push({ key: 'doctor-statistics', label: 'Статистика врачей' });
    }
    
    if (user?.role === 'patient') {
    }
    
    if (user?.role === 'admin' || user?.role === 'doctor') {
      tabs.push({ key: 'doctors', label: 'Врачи' });
    }
    
    // Справочники (только для админов)
    if (user?.role === 'admin') {
      tabs.push({ key: 'doctor-schedule', label: 'Расписание врачей' });
      tabs.push({ key: 'service-prices', label: 'Прайс услуг' });
      tabs.push({ key: 'room-management', label: 'Кабинеты' });
      tabs.push({ key: 'specialties', label: 'Специальности' });
      tabs.push({ key: 'payment-types', label: 'Типы оплат' });
      tabs.push({ key: 'loyalty', label: 'Программа лояльности' });
    }
    
    return tabs;
  };

  const toggleSidebar = () => {
    setSidebarOpen(!sidebarOpen);
  };

  const openAiChatSidebar = () => {
    setAiChatSidebarOpen(true);
  };

  const closeAiChatSidebar = () => {
    setAiChatSidebarOpen(false);
    setCurrentChatBadge(null);
    setShowMaterialForm(false);
  };

  const openAiChatWithMaterialForm = () => {
    setShowMaterialForm(true);
    setAiChatSidebarOpen(true);
  };

  const handleMaterialSubmit = async (materialData) => {
    try {
      // Используем materialsApi для создания материала
      const response = await materialsApi.create(materialData);
      if (response.success) {
        setErrorMessage(null);
        closeAiChatSidebar();
        // Триггерим обновление списка материалов
        setMaterialRefreshTrigger(prev => prev + 1);
        // Можно добавить уведомление об успехе
        console.log('Материал успешно создан:', response.data);
      } else {
        setErrorMessage(response.error || 'Ошибка при создании материала');
      }
    } catch (error) {
      console.error('Ошибка при создании материала:', error);
      setErrorMessage('Ошибка при создании материала');
    }
  };

  return (
    <WarehouseModuleContext.Provider value={{mode:warehouseMode,refresh:refreshModule}}>
    <div
      className="curai-workspace relative min-h-screen"
    >
      <div className="curai-workspace-decoration" aria-hidden="true" />
      <div className="curai-workspace-frame relative min-h-screen">
        {/* Sidebar Navigation */}
        <Navigation
          activeTab={activeTab}
          setActiveTab={handleTabChange}
          availableTabs={getAvailableTabs()}
          sidebarOpen={sidebarOpen}
          setSidebarOpen={setSidebarOpen}
          user={user}
          activeSection={activeSection}
          warehouseView={warehouseView}
          warehouseMode={warehouseMode}
          onWarehouseSectionChange={handleWarehouseSectionChange}
          onToggleSidebar={toggleSidebar}
        />

        {/* Main Content Area */}
        <div className={`curai-workspace-content ${sidebarOpen ? 'is-menu-expanded' : ''} flex flex-col min-h-screen`}>
          <Header 
            user={user} 
            onLogout={logout} 
            onToggleSidebar={toggleSidebar}
            sidebarOpen={sidebarOpen}
            activeSection={activeSection}
            onNavigate={handleTabChange}
            onOpenHelp={() => navigate("/help", { state: { returnTo: location.pathname + location.search } })}
            setActiveSection={handleSectionChange}
          />

          {hasPermission(user, 'system_settings') && <InsightsBar />}

          <ErrorMessage 
            errorMessage={errorMessage} 
            setErrorMessage={setErrorMessage} 
          />

          <main className="curai-workspace-main flex-1 min-w-0">
            {!canOpenPath(user, location.pathname) ? <Navigate to={homeForUser(user)} replace />
            : location.pathname === '/no-access' ? <p role="status" className="p-6">Нет доступных разделов. Обратитесь к администратору.</p>
            : <Routes>
          <Route path="/" element={<CalendarPage user={user} />} />
          <Route path="/calendar" element={<CalendarPage user={user} />} />
          <Route path="/patients" element={<PatientsPage user={user} />} />
          <Route path="/broadcast" element={<BroadcastPage user={user} />} />
          <Route path="/doctors" element={<DoctorsPage user={user} />} />
          
          {/* Direct routes for statistics and directories */}
          <Route path="/treatment-statistics" element={<TreatmentPlanStatistics />} />
          <Route path="/doctor-statistics" element={<DoctorStatistics />} />
          <Route path="/lab-price-statistics" element={<LabPriceStatistics />} />
          <Route path="/service-prices" element={<ServicePrices user={user} />} />
          <Route path="/laboratories" element={<Laboratories user={user} />} />
          <Route path="/specialties" element={<Specialties user={user} />} />
          <Route path="/payment-types" element={<PaymentTypes user={user} />} />
          <Route path="/room-management" element={<Rooms user={user} />} />
          <Route path="/doctor-schedule" element={<DoctorSchedule doctors={doctorsHook.doctors} user={user} canEdit={hasPermission(user, 'calendar_view') && hasPermission(user, 'calendar_edit')} />} />
          <Route path="/loyalty" element={<LoyaltyPage user={user} />} />
          <Route path="/services-report" element={<ServicesReport user={user} />} />
          <Route path="/staff-management" element={<StaffManagementPage user={user} />} />
          <Route path="/settings" element={<Navigate to={homeForUser(user)} replace />} />
          <Route path="/quality-assessment" element={<QualityAssessmentPage user={user} />} />
          <Route path="/marketplace" element={<React.Suspense fallback={<AppLoading/>}><Marketplace onModeChange={applyWarehouseMode}/></React.Suspense>} />
          <Route path="/warehouse" element={<WarehousePage user={user} warehouseView={warehouseView} onWarehouseSectionChange={handleWarehouseSectionChange} onOpenAiChat={openAiChatWithMaterialForm} onCloseAiChat={closeAiChatSidebar} aiChatSidebarOpen={aiChatSidebarOpen} materialRefreshTrigger={materialRefreshTrigger} />} />
          
          {/* Fallback routes for other tabs */}
          <Route path="/crm-managers" element={<Navigate to="/crm-dashboard" replace />} />
          <Route path="/*" element={
            <div>
              {activeTab === 'crm-dashboard' && <EnhancedCrmDashboard user={user} />}
              {activeTab === 'crm-leads' && <EnhancedLeadsView user={user} />}
              {activeTab === 'crm-tasks' && <TasksView user={user} />}
              {activeTab === 'crm-clients' && <ClientsView user={user} />}
              {activeTab === 'crm-deals' && <FunnelView user={user} />}
              {activeTab === 'crm-acquisition' && <AcquisitionView user={user} />}
              {activeTab === 'crm-contacts' && <SourcesView user={user} />}
              {activeTab === 'crm-task-statuses' && <TaskStatuses user={user} />}
              {activeTab === 'crm-task-titles' && <TaskTitles user={user} />}
              {activeTab.startsWith('finance') && (
                activeTab === 'finance-admin-bonuses' ? <AdminBonuses user={user} refreshVersion={refreshTriggers.treatmentPlans} />
                : !canViewFinance && activeTab !== 'finance-salaries' ? <Navigate to={homeForUser(user)} replace />
                : activeTab === 'finance-salaries' ? <SalariesView user={user} refreshVersion={refreshTriggers.treatmentPlans} />
                : !canManageFinance || activeTab === 'finance' ? <Navigate to="/finance-dashboard" replace />
                : <>
                    {activeTab === 'finance-dashboard' && <FinanceDashboard user={user} />}
                    {activeTab === 'finance-income' && <IncomeView user={user} />}
                    {activeTab === 'finance-expenses' && <ExpensesView user={user} />}
                    {activeTab === 'finance-reports' && <ReportsView user={user} />}
                  </>
              )}
              {activeTab === 'statistics' && <DoctorStatistics user={user} />}
              {activeTab === 'treatment-statistics' && <TreatmentPlanStatistics />}
              {activeTab === 'doctor-statistics' && <DoctorStatistics />}
              {activeTab === 'doctor-schedule' && <DoctorSchedule doctors={doctorsHook.doctors} user={user} canEdit={hasPermission(user, 'calendar_view') && hasPermission(user, 'calendar_edit')} />}
              {activeTab === 'service-prices' && <ServicePrices user={user} />}
              {activeTab === 'specialties' && <Specialties user={user} />}
              {activeTab === 'payment-types' && <PaymentTypes user={user} />}
              {activeTab === 'services-report' && <ServicesReport user={user} />}
              {activeTab === 'room-management' && <Rooms user={user} />}
              {activeTab === 'quality-assessment' && <QualityAssessmentPage user={user} />}
              {activeTab === 'warehouse' && <WarehousePage user={user} warehouseView={warehouseView} onWarehouseSectionChange={handleWarehouseSectionChange} onOpenAiChat={openAiChatWithMaterialForm} onCloseAiChat={closeAiChatSidebar} aiChatSidebarOpen={aiChatSidebarOpen} />}
            </div>
          } />
            </Routes>}
          </main>

          {/* Универсальный менеджер модальных окон */}
          <ModalManager user={user} />

          {/* Центр уведомлений */}
          <NotificationCenter />

          {/* Плавающая кнопка WhatsApp-инбокса (ИИ-консультант убран) */}
          <WhatsAppWidget user={user} />





          {/* AI Chat Sidebar */}
          <AIChatSidebar
            isOpen={aiChatSidebarOpen}
            onClose={closeAiChatSidebar}
            badge={currentChatBadge}
            showMaterialForm={showMaterialForm}
            onMaterialSubmit={handleMaterialSubmit}
          />

          {/* Guide Tour Components */}
          <GuideTourModal />
          <GuideTour onNavigate={(tab, section) => {
            if (section) {
              setActiveSection(section);
            }
            handleTabChange(tab);
          }} />
        </div>
      </div>
    </div>
    </WarehouseModuleContext.Provider>
  );
}

// App Content Component
function AppContent() {
  const [isLogin, setIsLogin] = useState(true);
  const { user } = useAuth();
  const location = useLocation();
  const isHelp = /^\/help(?:\/|$)/.test(location.pathname);

  return <SessionGate>{user ? (isHelp ? <React.Suspense fallback={<AppLoading />}><HelpCenter user={user} /></React.Suspense> : <ClinicApp />) : isLogin ? (
      <LoginForm onSwitchToRegister={() => setIsLogin(false)} />
    ) : (
      <RegisterForm onSwitchToLogin={() => setIsLogin(true)} />
    )}</SessionGate>;
}

// Main App Component
function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <NotificationProvider>
          <LiveNotifications />
          <ModalProvider>
            <GuideProvider>
              <GlobalRefreshProvider>
                <AppContent />
              </GlobalRefreshProvider>
            </GuideProvider>
          </ModalProvider>
        </NotificationProvider>
      </AuthProvider>
    </ThemeProvider>
  );
}

export default App;
