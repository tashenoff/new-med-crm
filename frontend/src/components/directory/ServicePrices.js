import RowActions from '../common/RowActions';
import { LoadingSpinner } from '../common/LoadingIndicator';
import { canAction, permissionProps } from '../../utils/permissions.js';
import React, { useState, useEffect } from 'react';
import Modal from '../modals/Modal';
import PanelHeader from '../common/PanelHeader';
import PagePanel from '../common/PagePanel';
import { inputClasses, selectClasses, buttonPrimaryClasses, buttonSecondaryClasses, buttonDangerClasses, tableClasses, tableHeaderClasses, tableRowClasses, labelClasses } from '../modals/modalUtils';
import { materialsApi } from '../../api/materials';
import { validateServicePrice, servicePriceSaveError } from './servicePriceForm';
import PriceImportHistory from './PriceImportHistory';
import { canImportPreview, importErrorText, previewErrors } from './priceImport';

const API = import.meta.env.VITE_BACKEND_URL;
const SERVICE_UNITS = ['процедура', 'зуб', 'услуга', 'сеанс', 'час', 'шт'];

const ServicePrices = ({ user }) => {
  const [servicePrices, setServicePrices] = useState([]);
  const [categories, setCategories] = useState([]);
  const [materials, setMaterials] = useState([]);
  const [filteredMaterials, setFilteredMaterials] = useState([]);
  const [materialSearch, setMaterialSearch] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [priceError, setPriceError] = useState('');
  
  // Import Excel states
  const [showImportModal, setShowImportModal] = useState(false);
  const [importFile, setImportFile] = useState(null);
  const [importPreview, setImportPreview] = useState(null);
  const [importLoading, setImportLoading] = useState(false);
  const [importError, setImportError] = useState('');
  const [importResult, setImportResult] = useState(null);
  const [importHistoryVersion, setImportHistoryVersion] = useState(0);
  const [importOptions, setImportOptions] = useState({
    update_existing: false,
    skip_duplicates: true
  });

  // Clear price modal state
  const [showClearModal, setShowClearModal] = useState(false);
  const [clearLoading, setClearLoading] = useState(false);
  const [priceStats, setPriceStats] = useState(null);

  // Pagination and filtering states
  const [currentPage, setCurrentPage] = useState(1);
  const [itemsPerPage, setItemsPerPage] = useState(25);
  const [searchQuery, setSearchQuery] = useState('');
  const [packagesOnly, setPackagesOnly] = useState(false);
  const [selectedCategory, setSelectedCategory] = useState('');
  const [selectedPriceIds, setSelectedPriceIds] = useState(() => new Set());
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [bulkNotice, setBulkNotice] = useState('');
  const canBulkDelete = ['admin', 'super_admin', 'marketer'].includes(user?.role)
    && canAction(user, 'directory_view', 'directory_delete');

  // Modal states
  const [showModal, setShowModal] = useState(false);
  const [showCategoryModal, setShowCategoryModal] = useState(false);
  const [editingPrice, setEditingPrice] = useState(null);
  const [editingCategory, setEditingCategory] = useState(null);
  const [formData, setFormData] = useState({
    service_name: '',
    service_name_kz: '',
    service_code: '',
    category: '',
    unit: 'процедура',
    price: '',
    description: '',
    disable_discount: false,
    service_type: 'regular',
    materials: [],
    components: []
  });
  const [categoryFormData, setCategoryFormData] = useState({
    name: ''
  });
  const [doctors, setDoctors] = useState([]);
  const [componentSearch, setComponentSearch] = useState('');
  const [expandId, setExpandId] = useState(null);

  useEffect(() => {
    fetchServicePrices();
    fetchCategories();
    fetchMaterials();
    fetchDoctors();
  }, []);

  const fetchServicePrices = async () => {
    try {
      setLoading(true);
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/service-prices`, {
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        const data = await response.json();
        setServicePrices(data);
        setSelectedPriceIds(new Set());
      } else {
        setError('Ошибка при получении списка услуг');
      }
    } catch (error) {
      console.error('Error fetching service prices:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setLoading(false);
    }
  };

  const fetchCategories = async () => {
    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/service-categories`, {
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        const data = await response.json();
        // API возвращает массив объектов ServiceCategory
        setCategories(data || []);
      }
    } catch (error) {
      console.error('Error fetching categories:', error);
    }
  };

  const fetchMaterials = async () => {
    try {
      const response = await materialsApi.list('', 'active');
      if (response.success) {
        console.log('Загружено материалов:', response.data.length);
        console.log('Материалы:', response.data);
        setMaterials(response.data || []);
      } else {
        console.error('Ошибка загрузки материалов:', response.error);
      }
    } catch (error) {
      console.error('Error fetching materials:', error);
    }
  };

  const fetchDoctors = async () => {
    try {
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/doctors`, {
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
      });
      if (response.ok) {
        const data = await response.json();
        setDoctors(data);
      }
    } catch (error) {
      console.error('Error fetching doctors:', error);
    }
  };

  const handleMaterialSearch = (searchValue) => {
    console.log('Поиск материала:', searchValue);
    console.log('Всего материалов в памяти:', materials.length);
    setMaterialSearch(searchValue);
    if (!searchValue.trim()) {
      console.log('Пустой поиск - очищаем список');
      setFilteredMaterials([]);
    } else {
      const filtered = materials.filter(m => 
        m.name.toLowerCase().includes(searchValue.toLowerCase())
      );
      console.log('Найдено материалов:', filtered.length);
      console.log('Отфильтрованные материалы:', filtered);
      setFilteredMaterials(filtered);
    }
  };

  const addMaterial = (material) => {
    const exists = formData.materials.find(m => m.material_id === material.id);
    if (exists) {
      setError('Этот материал уже добавлен');
      setTimeout(() => setError(''), 3000);
      return;
    }

    console.log('Добавляем материал:', material.name);
    setFormData(prev => ({
      ...prev,
      materials: [...prev.materials, {
        material_id: material.id,
        material_name: material.name,
        quantity: 1,
        unit: material.unit || '',
        available_balance: material.balance || 0
      }]
    }));
    setMaterialSearch('');
    setFilteredMaterials([]);
  };

  const removeMaterial = (materialId) => {
    setFormData(prev => ({
      ...prev,
      materials: prev.materials.filter(m => m.material_id !== materialId)
    }));
  };

  const updateMaterialQuantity = (materialId, quantity) => {
    setFormData(prev => ({
      ...prev,
      materials: prev.materials.map(m =>
        m.material_id === materialId ? { ...m, quantity: parseFloat(quantity) || 0 } : m
      )
    }));
  };

  const regularServices = () => servicePrices.filter(s => s.service_type !== 'complex');

  const doctorProvidesService = (doctor, service) => {
    const svcs = doctor.services || [];
    if (svcs.some(s => (typeof s === 'object' ? s.service_id : s) === service.id)) return true;
    // fallback: врачи подойдут и по специальности, совпадающей с категорией услуги
    const specs = doctor.specialties || (doctor.specialty ? [doctor.specialty] : []);
    const cat = (service.category || '').toLowerCase();
    return specs.some(sp => sp && sp.toLowerCase() === cat);
  };

  const handleComponentSearch = (value) => {
    setComponentSearch(value);
  };

  const filteredComponents = componentSearch
    ? regularServices().filter(s => (s.service_name || '').toLowerCase().includes(componentSearch.toLowerCase()))
    : [];

  const addComponent = (service) => {
    if (service.service_type === 'complex') {
      setError('Нельзя добавить комплексную услугу в состав другого комплекса');
      setTimeout(() => setError(''), 3000);
      return;
    }
    if (formData.components.find(c => c.service_id === service.id)) {
      setError('Эта услуга уже добавлена в состав');
      setTimeout(() => setError(''), 3000);
      return;
    }
    const specialist = doctors.find(d => doctorProvidesService(d, service));
    setFormData(prev => ({
      ...prev,
      components: [...prev.components, {
        service_id: service.id,
        service_name: service.service_name,
        category: service.category || '',
        quantity: 1,
        price: service.price || 0,
        discount: 0,
        doctor_id: specialist ? specialist.id : ''
      }]
    }));
    setComponentSearch('');
  };

  const removeComponent = (serviceId) => {
    setFormData(prev => ({ ...prev, components: prev.components.filter(c => c.service_id !== serviceId) }));
  };

  const updateComponent = (serviceId, field, value) => {
    setFormData(prev => ({
      ...prev,
      components: prev.components.map(c => c.service_id === serviceId ? { ...c, [field]: value } : c)
    }));
  };

  const specialistsFor = (serviceId) => {
    const svc = servicePrices.find(sp => sp.id === serviceId);
    return svc ? doctors.filter(d => doctorProvidesService(d, svc)) : [];
  };

  // Доли услуг комплекса для оплаты: коэффициент k = цена/сумма прайса,
  // доля каждой услуги = прайс×кол-во×k×(1-скидка/100). Производно от данных.
  const componentShares = () => {
    const packagePrice = parseFloat(formData.price || '0');
    const items = (formData.components || []).map((c) => {
      const live = servicePrices.find(sp => sp.id === c.service_id);
      const defaultUnit = live ? (live.price || 0) : (c.price || 0);
      return { service_id: c.service_id, default: defaultUnit * (c.quantity || 1), discount: c.discount || 0 };
    });
    const sumDefault = items.reduce((a, x) => a + x.default, 0);
    const coeff = sumDefault > 0 ? packagePrice / sumDefault : 0;
    const raw = items.map((x) => ({ ...x, raw: x.default * coeff * (1 - (x.discount || 0) / 100) }));
    // целые доли: остаток на самую дорогую, сумма = round(цена пакета)
    const floors = raw.map((x) => Math.floor(x.raw));
    let deficit = Math.round(packagePrice) - floors.reduce((a, b) => a + b, 0);
    if (raw.length && deficit) {
      const largest = raw.reduce((bi, x, i, arr) => (x.raw > arr[bi].raw ? i : bi), 0);
      floors[largest] += deficit;
    }
    const mapped = raw.map((x, i) => ({ ...x, share: floors[i] || 0 }));
    return { coefficient: coeff, sumDefault, sumShares: mapped.reduce((a, x) => a + x.share, 0), items: mapped };
  };

  // Live retail sum of the composition (from directory prices) + economy vs the package price.
  const complexSummary = () => {
    const sum = (formData.components || []).reduce((acc, c) => {
      const live = servicePrices.find(sp => sp.id === c.service_id);
      const unit = live ? (live.price || 0) : (c.price || 0);
      return acc + unit * (c.quantity || 1);
    }, 0);
    const packagePrice = parseFloat(formData.price || '0');
    return { sum, packagePrice, economy: sum - packagePrice };
  };

  // Specialties available to a service: from the service_categories collection PLUS
  // the real category values already present in the price list (the collection may
  // be empty while services carry their categories). Derived from data, deduped.
  const categoryOptions = () => {
    const fromCollection = categories.map(c => ({ id: c.id, name: c.name }));
    const fromServices = [...new Set(servicePrices.map(s => (s.category || '')).filter(Boolean))]
      .map((name) => ({ id: name, name }));
    const seen = new Set();
    const merged = [];
    for (const o of [...fromCollection, ...fromServices]) {
      if (!seen.has(o.name)) { seen.add(o.name); merged.push(o); }
    }
    return merged;
  };

  const handleCreate = () => {
    setError('');
    setPriceError('');
    setEditingPrice(null);
    setFormData({
      service_name: '',
      service_name_kz: '',
      service_code: '',
      category: '',
      unit: 'процедура',
      price: '',
      description: '',
      disable_discount: false,
      service_type: 'regular',
      materials: [],
      components: []
    });
    setMaterialSearch('');
    setFilteredMaterials([]);
    setShowModal(true);
  };

  const handleEdit = (price) => {
    setError('');
    setPriceError('');
    setEditingPrice(price);
    setFormData({
      service_name: price.service_name,
      service_name_kz: price.service_name_kz || '',
      service_code: price.service_code || '',
      category: price.category || '',
      unit: price.unit || 'процедура',
      price: price.price ?? '',
      description: price.description || '',
      disable_discount: price.disable_discount || false,
      service_type: price.service_type || 'regular',
      materials: price.materials || [],
      components: price.components || []
    });
    setShowModal(true);
  };

  const handleSave = async () => {
    const validationError = validateServicePrice(formData.price);
    setPriceError(validationError);
    setError('');
    if (validationError) return;

    try {
      setLoading(true);
      const token = localStorage.getItem('token');

      const url = editingPrice
        ? `${API}/api/service-prices/${editingPrice.id}`
        : `${API}/api/service-prices`;

      const method = editingPrice ? 'PUT' : 'POST';

      const response = await fetch(url, {
        method,
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ ...formData, price: Number(formData.price) })
      });

      if (response.ok) {
        await fetchServicePrices();
        await fetchCategories();
        setShowModal(false);
        setError('');
      } else {
        const errorData = await response.json();
        const saveError = servicePriceSaveError(errorData.detail);
        setError(saveError.message);
        setPriceError(saveError.priceError);
      }
    } catch (error) {
      console.error('Error saving service price:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (priceId) => {
    if (!window.confirm('Вы уверены, что хотите удалить эту услугу?')) {
      return;
    }

    try {
      setLoading(true);
      const token = localStorage.getItem('token');

      const response = await fetch(`${API}/api/service-prices/${priceId}`, {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        await fetchServicePrices();
        await fetchCategories();
        setError('');
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка при удалении услуги');
      }
    } catch (error) {
      console.error('Error deleting service price:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setLoading(false);
    }
  };

  // Category management functions
  const handleCreateCategory = () => {
    setEditingCategory(null);
    setCategoryFormData({ name: '' });
    setShowCategoryModal(true);
  };

  const handleSaveCategory = async () => {
    try {
      setLoading(true);
      const token = localStorage.getItem('token');

      const response = await fetch(`${API}/api/service-categories`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ name: categoryFormData.name })
      });

      if (response.ok) {
        await fetchCategories();
        setShowCategoryModal(false);
        setCategoryFormData({ name: '' });
        setError('');
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка при сохранении категории');
      }
    } catch (error) {
      console.error('Error saving category:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteCategory = async (categoryId) => {
    const category = categories.find(c => c.id === categoryId);
    if (!category) return;
    
    if (!window.confirm(`Вы уверены, что хотите удалить категорию "${category.name}"?`)) {
      return;
    }

    try {
      setLoading(true);
      const token = localStorage.getItem('token');

      const response = await fetch(`${API}/api/service-categories/${categoryId}`, {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        await fetchCategories();
        await fetchServicePrices();
        setError('');
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка при удалении категории');
      }
    } catch (error) {
      console.error('Error deleting category:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setLoading(false);
    }
  };

  // ===== Import Excel functions =====
  const handleImportClick = () => {
    setShowImportModal(true);
    setImportFile(null);
    setImportPreview(null);
    setImportError('');
    setImportResult(null);
  };

  const handleFileSelect = async (e) => {
    const file = e.target.files[0];
    setImportFile(null);
    setImportPreview(null);
    if (!file) return;
    
    const allowedTypes = ['.xls', '.xlsx'];
    const fileExt = '.' + file.name.split('.').pop().toLowerCase();
    
    if (!allowedTypes.includes(fileExt)) {
      setImportError('Разрешены только файлы .xls и .xlsx');
      return;
    }
    
    setImportFile(file);
    setImportError('');
    setImportResult(null);
    
    // Preview file
    try {
      setImportLoading(true);
      const token = localStorage.getItem('token');
      const formData = new FormData();
      formData.append('file', file);
      
      const response = await fetch(`${API}/api/price-import/preview`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
        body: formData
      });
      
      if (response.ok) {
        const data = await response.json();
        setImportPreview(data);
      } else {
        const errorData = await response.json();
        setImportError(importErrorText(errorData.detail));
      }
    } catch (error) {
      console.error('Preview error:', error);
      setImportError('Ошибка подключения к серверу');
    } finally {
      setImportLoading(false);
    }
  };

  const handleImportConfirm = async () => {
    if (!importFile || !canImportPreview(importPreview)) return;
    
    try {
      setImportLoading(true);
      setImportError('');
      
      const token = localStorage.getItem('token');
      const formData = new FormData();
      formData.append('file', importFile);
      
      const params = new URLSearchParams({
        update_existing: importOptions.update_existing,
        skip_duplicates: importOptions.skip_duplicates
      });
      
      const response = await fetch(`${API}/api/price-import/upload?${params}`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
        body: formData
      });
      
      if (response.ok) {
        const data = await response.json();
        setImportResult(data);
        // Refresh data
        await fetchServicePrices();
        await fetchCategories();
      } else {
        const errorData = await response.json();
        setImportError(importErrorText(errorData.detail));
      }
    } catch (error) {
      console.error('Import error:', error);
      setImportError('Ошибка подключения к серверу');
    } finally {
      setImportLoading(false);
      setImportHistoryVersion(version => version + 1);
    }
  };

  const closeImportModal = () => {
    setShowImportModal(false);
    setImportFile(null);
    setImportPreview(null);
    setImportError('');
    setImportResult(null);
  };

  // ===== Clear Price functions =====
  const handleClearClick = async () => {
    // Fetch stats first
    try {
      setClearLoading(true);
      const token = localStorage.getItem('token');
      const response = await fetch(`${API}/api/price-import/stats`, {
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });
      
      if (response.ok) {
        const data = await response.json();
        setPriceStats(data);
      }
    } catch (error) {
      console.error('Error fetching stats:', error);
    } finally {
      setClearLoading(false);
    }
    setShowClearModal(true);
  };

  const handleClearPrices = async (clearSpecialties = false) => {
    try {
      setClearLoading(true);
      const token = localStorage.getItem('token');
      
      // Clear service prices and categories
      const response = await fetch(`${API}/api/price-import/clear-all?clear_categories=true`, {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        }
      });
      
      if (!response.ok) {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка при очистке прайса');
        return;
      }

      // Optionally clear specialties imported from price
      if (clearSpecialties) {
        const specResponse = await fetch(`${API}/api/price-import/clear-specialties?only_imported=true`, {
          method: 'DELETE',
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          }
        });
        
        if (!specResponse.ok) {
          console.error('Error clearing specialties');
        }
      }
      
      // Refresh data
      await fetchServicePrices();
      await fetchCategories();
      setShowClearModal(false);
      setError('');
    } catch (error) {
      console.error('Error clearing prices:', error);
      setError('Ошибка подключения к серверу');
    } finally {
      setClearLoading(false);
    }
  };

  // Filter and paginate services
  const filteredServices = servicePrices.filter(price => {
    const matchesSearch = !searchQuery || 
      price.service_name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
      price.service_code?.toLowerCase().includes(searchQuery.toLowerCase()) ||
      price.description?.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesCategory = !selectedCategory || price.category === selectedCategory;
    const matchesPackages = !packagesOnly || price.service_type === 'complex';
    return matchesSearch && matchesCategory && matchesPackages;
  });

  const totalPages = Math.ceil(filteredServices.length / itemsPerPage);
  const startIndex = (currentPage - 1) * itemsPerPage;
  const paginatedServices = filteredServices.slice(startIndex, startIndex + itemsPerPage);
  const selectedPrices = filteredServices.filter(price => selectedPriceIds.has(price.id));
  const allPageSelected = paginatedServices.length > 0 && paginatedServices.every(price => selectedPriceIds.has(price.id));
  const selectionDisabled = loading || bulkDeleting;

  const togglePriceSelection = (rows, checked) => {
    setSelectedPriceIds(previous => {
      const next = new Set(previous);
      rows.forEach(price => checked ? next.add(price.id) : next.delete(price.id));
      return next;
    });
    setBulkNotice('');
  };

  // Use the concrete IDs present in the current filtered list, never a broad
  // specialty-delete predicate. A changed filter starts a fresh selection.
  const handleBulkDelete = async () => {
    if (!canBulkDelete || selectionDisabled || !selectedPrices.length) return;
    if (selectedPrices.length > 5000) {
      setError('За один раз можно удалить не более 5000 услуг. Уточните фильтр или выбор.');
      return;
    }
    const ids = selectedPrices.map(price => price.id);
    const preview = selectedPrices.slice(0, 10).map(price => '• ' + price.service_name).join('\n');
    const rest = ids.length > 10 ? '\n… и ещё ' + (ids.length - 10) : '';
    if (!window.confirm('Удалить из активного прайса выбранные услуги (' + ids.length + ')?'
      + (selectedCategory ? '\nСпециальность: ' + selectedCategory : '')
      + '\n\n' + preview + rest + '\n\nИстория лечения и оплат сохранится.')) return;
    setBulkDeleting(true);
    setError('');
    setBulkNotice('');
    try {
      const response = await fetch(API + '/api/service-prices/bulk', {
        method: 'DELETE',
        headers: {
          'Authorization': 'Bearer ' + localStorage.getItem('token'),
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ ids, category: selectedCategory || null })
      });
      const result = await response.json();
      if (!response.ok) {
        setError(typeof result.detail === 'string' ? result.detail : 'Не удалось удалить выбранные услуги.');
        if (response.status === 409) {
          await fetchServicePrices();
        }
        return;
      }
      setSelectedPriceIds(new Set());
      setCurrentPage(1);
      await fetchServicePrices();
      setBulkNotice('Удалено из прайса: ' + result.deleted_count + ' из ' + ids.length + '.');
    } catch (error) {
      setError('Не удалось подтвердить удаление. Обновите прайс перед повторной попыткой.');
      await fetchServicePrices();
    } finally {
      setBulkDeleting(false);
    }
  };

  // Reset to first page when filters change
  const handleSearchChange = (value) => {
    setSearchQuery(value);
    setSelectedPriceIds(new Set());
    setBulkNotice('');
    setCurrentPage(1);
  };

  const handleCategoryFilter = (value) => {
    setSelectedCategory(value);
    setSelectedPriceIds(new Set());
    setBulkNotice('');
    setCurrentPage(1);
  };

  return (
    <div className="space-y-6">
      <PagePanel>
        <PanelHeader
          title="Прайс-лист услуг"
          subtitle="Управление ценами и категориями медицинских услуг"
          onAction={canAction(user, "directory_view", "directory_edit") ? ((user?.role === 'admin' || user?.role === 'super_admin' || user?.role === 'marketer') ? handleCreate : undefined) : undefined}
          actionLabel="+ Добавить услугу"
        />

        <div className="curai-page-panel-body p-6 space-y-4">
          <PriceImportHistory refreshKey={importHistoryVersion} />
          
          {/* Category Management Section */}
          {(user?.role === 'admin' || user?.role === 'super_admin' || user?.role === 'marketer') && (
            <div className="bg-curai-subtle p-4 rounded-md">
              <div className="flex flex-wrap items-center justify-between gap-4 mb-3">
                <h3 className="text-lg font-semibold text-curai-ink ">
                  Категории услуг
                </h3>
                <div className="flex flex-wrap gap-2">
                  <button
                                      onClick={handleClearClick}
                                      className={`${buttonDangerClasses} h-10 inline-flex items-center justify-center gap-2 whitespace-nowrap px-4`}
                                      title="Очистить прайс и категории"
                                     {...permissionProps(user, "directory_view", "directory_delete")}>
                                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                                      Очистить прайс
                                    </button>
                                    <button
                                      onClick={handleImportClick}
                                      className={`${buttonSecondaryClasses} h-10 inline-flex items-center justify-center gap-2 whitespace-nowrap px-4`}
                                      title="Импортировать прайс из Excel файла"
                                     {...permissionProps(user, "directory_view", "directory_edit")}>
                                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>
                                      Импорт Excel
                                    </button>
                                    <button
                                      onClick={handleCreateCategory}
                                      className={`${buttonPrimaryClasses} h-10 inline-flex items-center justify-center gap-2 whitespace-nowrap px-4`}
                                     {...permissionProps(user, "directory_view", "directory_edit")}>
                                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4"/></svg>
                                      Добавить категорию
                                    </button>
                </div>
              </div>
              <div className="flex flex-wrap gap-2 max-h-64 overflow-y-auto">
                {categories.length > 0 ? (
                  categories.map((category) => (
                    <div
                      key={category.id}
                      className="inline-flex items-center bg-curai-surface px-3 py-1.5 rounded-full border border-curai-control "
                    >
                      <span className="text-sm text-curai-ink ">
                        {category.name}
                      </span>
                      <button
                        onClick={() => handleDeleteCategory(category.id)}
                        className="ml-2 text-curai-negative hover:text-curai-negative "
                        title="Удалить категорию"
                       {...permissionProps(user, "directory_view", "directory_delete")}>
                        ×
                      </button>
                    </div>
                  ))
                ) : (
                  <p className="text-sm text-curai-muted ">
                    Категории не добавлены
                  </p>
                )}
              </div>
            </div>
          )}

      {error && (
        <div className="mb-4 p-4 bg-curai-negativeBg border border-curai-negative text-curai-negative rounded ">
          {error}
        </div>
      )}

      {/* Search and Filter */}
      <div className="flex flex-wrap gap-4 items-center">
        <div className="flex-1 min-w-[200px]">
          <input
            type="text"
            placeholder="Поиск по названию, коду..."
            value={searchQuery}
            disabled={bulkDeleting}
            onChange={(e) => handleSearchChange(e.target.value)}
            className={inputClasses}
          />
        </div>
        <div className="w-48">
          <select
            value={selectedCategory}
            aria-label="Специальность"
            disabled={bulkDeleting}
            onChange={(e) => handleCategoryFilter(e.target.value)}
            className={selectClasses}
          >
            <option value="">Все категории</option>
            {categoryOptions().map(cat => (
              <option key={cat.id} value={cat.name}>{cat.name}</option>
            ))}
          </select>
        </div>
        <label className="flex items-center gap-2 text-sm text-curai-ink cursor-pointer select-none">
          <input type="checkbox" checked={packagesOnly}
            onChange={(e) => { setPackagesOnly(e.target.checked); setSelectedPriceIds(new Set()); setBulkNotice(''); setCurrentPage(1); }}
            disabled={bulkDeleting}
            className="accent-blue-600" />
          Показать только пакеты услуг
        </label>
        <div className="text-sm text-curai-muted ">
          Найдено: {filteredServices.length} из {servicePrices.length}
        </div>
      </div>

      {canBulkDelete && (
        <div className="flex flex-wrap items-center gap-3 rounded-md bg-curai-subtle p-3">
          <span className="text-sm font-medium" aria-live="polite">Выбрано услуг: {selectedPrices.length}</span>
          <button type="button" className={buttonSecondaryClasses}
            disabled={selectionDisabled || !filteredServices.length || selectedPrices.length === filteredServices.length}
            onClick={() => togglePriceSelection(filteredServices, true)}>
            Выбрать все по фильтру ({filteredServices.length})
          </button>
          <button type="button" className={buttonSecondaryClasses}
            disabled={selectionDisabled || !selectedPrices.length} onClick={() => setSelectedPriceIds(new Set())}>
            Снять выбор
          </button>
          <button type="button" className={buttonDangerClasses}
            disabled={selectionDisabled || !selectedPrices.length} onClick={handleBulkDelete}
            {...permissionProps(user, 'directory_view', 'directory_delete')}>
            {bulkDeleting ? 'Удаление…' : 'Удалить выбранные'}
          </button>
        </div>
      )}
      {bulkNotice && <p className="text-sm text-curai-ink" role="status">{bulkNotice}</p>}

      {loading && (
        <div className="text-center py-4">
          <LoadingSpinner />
        </div>
      )}

      <div className="overflow-x-auto">
        <table className={tableClasses}>
          <thead>
            <tr className={tableHeaderClasses}>
              {canBulkDelete && <th className="w-12 px-4 py-3">
                <input type="checkbox" aria-label="Выбрать услуги на странице" checked={allPageSelected}
                  disabled={selectionDisabled || !paginatedServices.length}
                  onChange={event => togglePriceSelection(paginatedServices, event.target.checked)}
                  className="accent-blue-600" />
              </th>}
              <th className="px-6 py-3 text-left">Название услуги</th>
              <th className="px-6 py-3 text-left">Категория</th>
              <th className="px-6 py-3 text-left">Цена</th>
              <th className="px-6 py-3 text-left">Описание</th>
              <th className="px-6 py-3 text-right">Действия</th>
            </tr>
          </thead>
          <tbody>
            {paginatedServices.map((price) => (
              <React.Fragment key={price.id}>
              <tr className={tableRowClasses}>
                {canBulkDelete && <td className="w-12 px-4 py-4">
                  <input type="checkbox" aria-label={'Выбрать услугу: ' + price.service_name}
                    checked={selectedPriceIds.has(price.id)} disabled={selectionDisabled}
                    onChange={event => togglePriceSelection([price], event.target.checked)}
                    className="accent-blue-600" />
                </td>}
                <td className="px-6 py-4 font-medium">
                  {price.service_name}
                  {price.service_type === 'complex' && (
                    <span className="ml-2 inline-block bg-curai-selected text-curai-blue text-xs font-semibold px-2 py-0.5 rounded">Комплекс</span>
                  )}
                  {price.service_type === 'complex' && (
                    <button type="button" onClick={() => setExpandId(expandId === price.id ? null : price.id)}
                      className="ml-2 text-xs text-curai-blue hover:text-curai-blue " title="Показать состав">
                      {expandId === price.id ? '▲ скрыть состав' : '▼ что входит'}
                    </button>
                  )}
                </td>
                <td className="px-6 py-4">{price.category || '-'}</td>
                <td className="px-6 py-4">{price.price ? `${price.price.toLocaleString()} ₸` : '-'}</td>
                <td className="px-6 py-4 max-w-xs truncate">{price.description || '-'}</td>
                <td className="px-6 py-4">
                  <RowActions>
                    <>
                      {(user?.role === 'admin' || user?.role === 'super_admin' || user?.role === 'marketer') && (
                        <>
                          <RowActions.Item action="edit"
                            onClick={() => handleEdit(price)}
                            title="Редактировать"
                            {...permissionProps(user, "directory_view", "directory_edit")}
                          />
                          <RowActions.Item action="delete"
                            onClick={() => handleDelete(price.id)}
                            title="Удалить"
                            {...permissionProps(user, "directory_view", "directory_delete")}
                          />
                        </>
                      )}
                    </>
                  </RowActions>
                </td>
              </tr>
              {price.service_type === 'complex' && expandId === price.id && (
                <tr>
                  <td colSpan={canBulkDelete ? 6 : 5} className="px-6 py-3 bg-curai-subtle ">
                    <div className="text-xs text-curai-muted ">
                      <b>Что входит:</b> {price.components && price.components.length
                        ? price.components.map(c => `${c.service_name}${(c.quantity || 1) > 1 ? ' ×' + c.quantity : ''}`).join('; ')
                        : '—'}
                    </div>
                  </td>
                </tr>
              )}
              </React.Fragment>
            ))}
            {paginatedServices.length === 0 && !loading && (
              <tr>
                <td colSpan={canBulkDelete ? 6 : 5} className="px-6 py-4 text-center text-curai-muted">
                  {searchQuery || selectedCategory ? 'Ничего не найдено' : 'Услуги не добавлены'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex flex-wrap items-center justify-between gap-4 pt-4">
          <div className="flex items-center gap-2">
            <span className="text-sm text-curai-muted ">Показать:</span>
            <select
              value={itemsPerPage}
              onChange={(e) => { setItemsPerPage(Number(e.target.value)); setCurrentPage(1); }}
              className="border border-curai-control rounded px-2 py-1 text-sm bg-curai-surface "
            >
              <option value={25}>25</option>
              <option value={50}>50</option>
              <option value={100}>100</option>
              <option value={200}>200</option>
            </select>
          </div>
          
          <div className="flex items-center gap-1">
            <button
              onClick={() => setCurrentPage(1)}
              disabled={currentPage === 1}
              className="px-2 py-1 text-sm border rounded disabled:opacity-50 disabled:cursor-not-allowed hover:bg-curai-subtle "
            >
              ««
            </button>
            <button
              onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
              disabled={currentPage === 1}
              className="px-2 py-1 text-sm border rounded disabled:opacity-50 disabled:cursor-not-allowed hover:bg-curai-subtle "
            >
              «
            </button>
            
            <span className="px-3 py-1 text-sm">
              {currentPage} из {totalPages}
            </span>
            
            <button
              onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
              disabled={currentPage === totalPages}
              className="px-2 py-1 text-sm border rounded disabled:opacity-50 disabled:cursor-not-allowed hover:bg-curai-subtle "
            >
              »
            </button>
            <button
              onClick={() => setCurrentPage(totalPages)}
              disabled={currentPage === totalPages}
              className="px-2 py-1 text-sm border rounded disabled:opacity-50 disabled:cursor-not-allowed hover:bg-curai-subtle "
            >
              »»
            </button>
          </div>
          
          <div className="text-sm text-curai-muted ">
            {startIndex + 1}-{Math.min(startIndex + itemsPerPage, filteredServices.length)} из {filteredServices.length}
          </div>
        </div>
      )}

      {/* Service Price Modal */}
      <Modal
        show={showModal}
        onClose={() => {
          setShowModal(false);
          setMaterialSearch('');
          setFilteredMaterials([]);
        }}
        title={editingPrice ? 'Редактировать услугу' : 'Новая услуга'}
        errorMessage={error}
      >
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className={labelClasses}>Название услуги *</label>
              <input
                type="text"
                value={formData.service_name}
                onChange={(e) => setFormData(prev => ({ ...prev, service_name: e.target.value }))}
                className={inputClasses}
                placeholder="Консультация терапевта"
                required
              />
            </div>

            <div>
              <label className={labelClasses}>Название на казахском языке</label>
              <input
                type="text"
                value={formData.service_name_kz}
                onChange={(e) => setFormData(prev => ({ ...prev, service_name_kz: e.target.value }))}
                className={inputClasses}
                placeholder="Терапевт консультациясы"
              />
              <p className="text-xs text-curai-muted mt-1">
                Не обязательно к заполнению, только в случае если есть документы с шаблоном с казахским языком
              </p>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className={labelClasses}>Код услуги</label>
              <input
                type="text"
                value={formData.service_code}
                onChange={(e) => setFormData(prev => ({ ...prev, service_code: e.target.value }))}
                className={inputClasses}
                placeholder="001"
              />
              <p className="text-xs text-curai-muted mt-1">
                Используется для внутреннего учета
              </p>
            </div>
            <div>
              <label htmlFor="service-unit" className={labelClasses}>Единица измерения</label>
              <select id="service-unit" value={formData.unit}
                onChange={event => setFormData(previous => ({ ...previous, unit: event.target.value }))}
                className={selectClasses}>
                {!SERVICE_UNITS.includes(formData.unit) && <option value={formData.unit}>{formData.unit}</option>}
                {SERVICE_UNITS.map(unit => <option key={unit} value={unit}>{unit}</option>)}
              </select>
              <p className="text-xs text-curai-muted mt-1">Для единицы «зуб» номера выбираются в консультационном листе.</p>
            </div>
          </div>

          <div>
            <label className={labelClasses}>Специальность</label>
            <select
              value={formData.category}
              onChange={(e) => setFormData(prev => ({ ...prev, category: e.target.value }))}
              className={selectClasses}
            >
              <option value="">Выберите специальность</option>
              {categoryOptions().map((category) => (
                <option key={category.id} value={category.name}>
                  {category.name}
                </option>
              ))}
            </select>
          </div>
          <div className="mb-3 flex items-center gap-2">
            <input
              id="is-complex"
              type="checkbox"
              checked={formData.service_type === 'complex'}
              onChange={(e) => setFormData(prev => ({ ...prev, service_type: e.target.checked ? 'complex' : 'regular' }))}
              className="w-4 h-4 accent-blue-600"
            />
            <label htmlFor="is-complex" className="text-sm font-medium text-curai-ink ">
              Комплексная услуга (пакет из нескольких услуг прайса)
            </label>
          </div>

          {formData.service_type === 'complex' && (
            <div className="mt-3 border border-curai-control rounded-md p-3 bg-curai-selected ">
              <div className="text-sm font-semibold text-curai-ink mb-2">Состав комплекса</div>

              <div className="relative">
                <input
                  type="text"
                  value={componentSearch}
                  onChange={(e) => handleComponentSearch(e.target.value)}
                  className={inputClasses}
                  placeholder="Найдите услугу, чтобы добавить в состав"
                />
                {componentSearch && filteredComponents.length > 0 && (
                  <div className="absolute z-50 w-full mt-1 bg-curai-surface border-2 border-curai-control rounded-md shadow-none max-h-60 overflow-y-auto">
                    <div className="px-3 py-2 bg-curai-selected text-xs font-semibold text-curai-blue ">
                      Услуг найдено: {filteredComponents.length}
                    </div>
                    {filteredComponents.slice(0, 10).map((service) => (
                      <div key={service.id} onClick={() => addComponent(service)}
                        className="px-4 py-2 hover:bg-curai-selected cursor-pointer border-b border-curai-border ">
                        <div className="font-medium text-curai-ink ">{service.service_name}</div>
                        <div className="text-xs text-curai-muted ">
                          {(service.category || 'Без категории')} · {(service.price || 0).toLocaleString()} ₸
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {componentSearch && filteredComponents.length === 0 && (
                  <div className="absolute z-50 w-full mt-1 bg-curai-surface border border-curai-control rounded-md shadow-none p-3">
                    <p className="text-sm text-curai-muted text-center">Услуги по запросу не найдены</p>
                  </div>
                )}
              </div>

              <div className="mt-3 border border-curai-control rounded-md p-3 bg-curai-subtle ">
                <div className="mb-2 text-sm font-semibold text-curai-ink ">Состав комплекса</div>
                {formData.components.length === 0 ? (
                  <p className="text-sm text-curai-muted text-center py-4">Состав пуст. Добавьте услуги поиском выше.</p>
                ) : (
                  <div className="space-y-2">
                    {formData.components.map((c) => {
                      const live = servicePrices.find(sp => sp.id === c.service_id);
                      const unitPrice = live ? (live.price || 0) : (c.price || 0);
                      const specialists = specialistsFor(c.service_id);
                      const sh = componentShares().items.find(i => i.service_id === c.service_id);
                      return (
                        <div key={c.service_id} className="bg-curai-surface rounded-md p-3 border border-curai-border ">
                          <div className="flex items-center justify-between">
                            <span className="text-sm font-medium text-curai-ink truncate flex-1 min-w-0">{c.service_name}</span>
                            <button type="button" onClick={() => removeComponent(c.service_id)}
                              className="text-curai-negative hover:text-curai-negative text-lg leading-none" title="Убрать">×</button>
                          </div>
                          <div className="grid grid-cols-3 gap-2 mt-1">
                            <div>
                              <label className="block text-[10px] text-curai-muted">Кол-во</label>
                              <input type="number" min="1" value={c.quantity}
                                onChange={(e) => updateComponent(c.service_id, 'quantity', e.target.value)}
                                className="w-full px-2 py-1 border border-curai-control rounded text-sm" />
                            </div>
                            <div>
                              <label className="block text-[10px] text-curai-muted">Прайс (за шт)</label>
                              <div className="w-full px-2 py-1 bg-curai-subtle border border-curai-control rounded text-sm text-right">
                                {unitPrice.toLocaleString()} ₸
                              </div>
                            </div>
                            <div>
                              <label className="block text-[10px] text-curai-muted">Доля</label>
                              <div className="w-full px-2 py-1 bg-curai-subtle border border-curai-control rounded text-sm text-right">
                                {(sh?.share || 0).toLocaleString()} ₸
                              </div>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {formData.components.length > 0 && (
                <div className="mt-2 text-xs text-curai-muted ">
                  {(() => { const s = complexSummary(); const sh = componentShares(); return (
                    <div>
                      <span>По отдельности: <b>{s.sum.toLocaleString()} ₸</b></span>
                      {' '}· Пакетом: <b>{s.packagePrice.toLocaleString()} ₸</b>
                      {' '}· Экономия: <b className={s.economy >= 0 ? "text-curai-positive" : "text-curai-negative"}>{s.economy.toLocaleString()} ₸</b>
                      <div className="mt-1">
                        Коэффициент комплекса: <b>{sh.coefficient.toFixed(4)}</b>
                        {' '}· Сумма долей: <b>{sh.sumShares.toLocaleString()} ₸</b>
                      </div>
                    </div>
                  ); })()}
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="service-price" className={labelClasses}>Цена, ₸ *</label>
              <input
                id="service-price"
                type="number"
                value={formData.price}
                onChange={(e) => {
                  setFormData(prev => ({ ...prev, price: e.target.value }));
                  setPriceError('');
                }}
                className={`${inputClasses} ${priceError ? "border-curai-negative ring-1 ring-curai-negative" : ''}`}
                aria-invalid={Boolean(priceError)}
                aria-describedby={priceError ? 'service-price-error' : undefined}
                placeholder="1500"
                min="0"
                step="0.01"
                required
              />
              {priceError && (
                <p id="service-price-error" role="alert" className="mt-1 text-sm text-curai-negative ">
                  {priceError}
                </p>
              )}
            </div>

            <div>
              <label className={labelClasses}>Скидка</label>
              <select
                value={formData.disable_discount ? "no" : "yes"}
                onChange={(e) => setFormData(prev => ({ ...prev, disable_discount: e.target.value === "no" }))}
                className={selectClasses}
              >
                <option value="yes">Разрешена</option>
                <option value="no">Запрещена</option>
              </select>
            </div>
          </div>



          <div>
            <label className={labelClasses}>Описание</label>
            <textarea
              value={formData.description}
              onChange={(e) => setFormData(prev => ({ ...prev, description: e.target.value }))}
              className={inputClasses}
              rows="3"
              placeholder="Описание услуги"
            />
          </div>

          <div>
            <label className={labelClasses}>Материалы:</label>
            <div className="relative">
              <input
                type="text"
                value={materialSearch}
                onChange={(e) => handleMaterialSearch(e.target.value)}
                className={inputClasses}
                placeholder="Введите название материала для поиска"
              />
              
              {/* Выпадающий список материалов при поиске */}
              {materialSearch && filteredMaterials.length > 0 && (
                <div className="absolute z-50 w-full mt-1 bg-curai-surface border-2 border-curai-control rounded-md shadow-none max-h-60 overflow-y-auto">
                  <div className="px-3 py-2 bg-curai-selected text-xs font-semibold text-curai-blue ">
                    Найдено материалов: {filteredMaterials.length}
                  </div>
                  {filteredMaterials.slice(0, 10).map((material) => (
                    <div
                      key={material.id}
                      onClick={() => addMaterial(material)}
                      className="px-4 py-2 hover:bg-curai-selected cursor-pointer border-b border-curai-border last:border-0"
                    >
                      <div className="font-medium text-curai-ink ">{material.name}</div>
                      <div className="text-xs text-curai-muted ">
                        Остаток: <span className="font-semibold">{material.balance}</span> {material.unit || 'шт'}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              
              {/* Сообщение если материалы не найдены */}
              {materialSearch && filteredMaterials.length === 0 && materials.length > 0 && (
                <div className="absolute z-50 w-full mt-1 bg-curai-surface border border-curai-control rounded-md shadow-none p-3">
                  <p className="text-sm text-curai-muted text-center">
                    Материалы не найдены. Попробуйте другой запрос.
                  </p>
                </div>
              )}
              
              {/* Показать если материалы вообще не загружены */}
              {materialSearch && materials.length === 0 && (
                <div className="absolute z-50 w-full mt-1 bg-curai-surface border border-curai-control rounded-md shadow-none p-3">
                  <p className="text-sm text-curai-negative text-center">
                    Материалы не загружены. Проверьте подключение к серверу.
                  </p>
                </div>
              )}
            </div>

            <div className="mt-3 border border-curai-control rounded-md p-3 bg-curai-subtle ">
              <div className="grid grid-cols-12 gap-2 mb-2 text-xs font-semibold text-curai-ink ">
                <div className="col-span-5">Материал</div>
                <div className="col-span-2">Остаток</div>
                <div className="col-span-2">Количество</div>
                <div className="col-span-2">Ед. изм.</div>
                <div className="col-span-1"></div>
              </div>
              
              {formData.materials.length === 0 ? (
                <p className="text-sm text-curai-muted text-center py-4">
                  Материалы не добавлены. Используйте поиск выше для добавления.
                </p>
              ) : (
                <div className="space-y-2">
                  {formData.materials.map((material) => (
                    <div key={material.material_id} className="grid grid-cols-12 gap-2 items-center bg-curai-surface p-2 rounded">
                      <div className="col-span-5 text-sm font-medium text-curai-ink ">
                        {material.material_name}
                      </div>
                      <div className="col-span-2 text-sm text-curai-muted ">
                        {material.available_balance}
                      </div>
                      <div className="col-span-2">
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          value={material.quantity}
                          onChange={(e) => updateMaterialQuantity(material.material_id, e.target.value)}
                          className="w-full px-2 py-1 border border-curai-control rounded text-sm"
                        />
                      </div>
                      <div className="col-span-2 text-sm text-curai-muted ">
                        {material.unit}
                      </div>
                      <div className="col-span-1 text-center">
                        <button
                          type="button"
                          onClick={() => removeMaterial(material.material_id)}
                          className="text-curai-negative hover:text-curai-negative "
                          title="Удалить"
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="flex justify-end space-x-3 pt-4">
            <button
                          onClick={() => setShowModal(false)}
                          className={`${buttonSecondaryClasses} h-10 inline-flex items-center justify-center gap-2 px-5`}
                        >
                          Отмена
                        </button>
                        <button
                          onClick={handleSave}
                          className={`${buttonPrimaryClasses} h-10 inline-flex items-center justify-center gap-2 px-5`}
                          disabled={!formData.service_name || loading}
                         {...permissionProps(user, "directory_view", "directory_edit")}>
              {loading ? 'Сохранение...' : 'Сохранить'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Category Modal */}
      <Modal
        show={showCategoryModal}
        onClose={() => setShowCategoryModal(false)}
        title="Новая категория"
      >
        <div className="space-y-4">
          <div>
            <label className={labelClasses}>Название категории *</label>
            <input
              type="text"
              value={categoryFormData.name}
              onChange={(e) => setCategoryFormData({ name: e.target.value })}
              className={inputClasses}
              placeholder="Консультации"
              required
            />
          </div>

          <div className="flex justify-end space-x-3 pt-4">
            <button
                          onClick={() => setShowCategoryModal(false)}
                          className={`${buttonSecondaryClasses} h-10 inline-flex items-center justify-center gap-2 px-5`}
                        >
                          Отмена
                        </button>
                        <button
                          onClick={handleSaveCategory}
                          className={`${buttonPrimaryClasses} h-10 inline-flex items-center justify-center gap-2 px-5`}
                          disabled={!categoryFormData.name || loading}
                         {...permissionProps(user, "directory_view", "directory_edit")}>
              {loading ? 'Сохранение...' : 'Сохранить'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Import Excel Modal */}
      <Modal
        show={showImportModal}
        onClose={closeImportModal}
        title="Импорт прайса из Excel"
      >
        <div className="space-y-4">
          {!importResult && (
            <>
              <div>
                <label className={labelClasses}>Выберите файл Excel (.xls, .xlsx)</label>
                <input
                  type="file"
                  accept=".xls,.xlsx"
                  onChange={handleFileSelect}
                  className="block w-full text-sm text-curai-muted file:mr-4 file:py-2 file:px-4 file:rounded-md file:border-0 file:text-sm file:font-semibold file:bg-curai-selected file:text-curai-blue hover:file:bg-curai-selected "
                />
                <p className="mt-1 text-xs text-curai-muted">Колонки: Название, Цена (обязательные), Специальность, Код, Скидка, Статус</p>
              </div>

              {importLoading && (
                <div className="text-center py-4">
                  <LoadingSpinner size="sm" />
                  <p className="mt-2 text-sm text-curai-muted ">Анализ файла...</p>
                </div>
              )}

              {importError && (
                <div role="alert" className="p-3 bg-curai-negativeBg border border-curai-negative text-curai-negative rounded text-sm whitespace-pre-wrap">
                  {importError}
                </div>
              )}

              {importPreview && !importLoading && (
                <div className="space-y-3">
                  {previewErrors(importPreview).length > 0 && <div role="alert" className="bg-curai-warningBg p-3 rounded-md text-sm">
                    <p>{canImportPreview(importPreview) ? 'Импортируются только корректные строки. Ошибки файла:' : 'Импорт недоступен. Ошибки файла:'}</p>
                    <ul className="list-disc pl-5">{previewErrors(importPreview).map((message, index) => <li key={index}>{message}</li>)}</ul>
                  </div>}
                  <div className="bg-curai-selected p-3 rounded-md">
                    <h4 className="font-medium text-curai-blue mb-2">Предпросмотр</h4>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                      <div>Корректных строк: <b>{importPreview.total_services}</b></div>
                      <div>Новых: <b className="text-curai-positive">{importPreview.services_preview?.new_count || 0}</b></div>
                      <div>Дубликатов: <b className="text-curai-warning">{importPreview.services_preview?.duplicate_count || 0}</b></div>
                      <div>Категорий: <b>{importPreview.categories?.total || 0}</b></div>
                    </div>
                    {importPreview.categories?.new?.length > 0 && (
                      <p className="mt-2 pt-2 border-t border-curai-control text-sm text-curai-blue ">
                        Новые категории: {importPreview.categories.new.join(', ')}
                      </p>
                    )}
                  </div>
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={importOptions.update_existing} onChange={(e) => setImportOptions({...importOptions, update_existing: e.target.checked})} className="rounded"/>
                      <span className="text-curai-ink ">Обновлять существующие услуги</span>
                    </label>
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={importOptions.skip_duplicates} onChange={(e) => setImportOptions({...importOptions, skip_duplicates: e.target.checked})} className="rounded"/>
                      <span className="text-curai-ink ">Пропускать дубликаты</span>
                    </label>
                  </div>
                </div>
              )}
            </>
          )}

          {importResult && (
            <div role="status" className={`p-4 rounded-md ${importResult.status === 'partial' ? 'bg-curai-warningBg' : importResult.status === 'failed' ? 'bg-curai-negativeBg' : 'bg-curai-positiveBg'}`}>
              <h4 className="font-medium mb-2">{importResult.status === 'partial' ? 'Импорт выполнен частично' : importResult.status === 'failed' ? 'Импорт не выполнен' : 'Импорт завершён'}</h4>
              <div className="grid grid-cols-2 gap-2 text-sm text-curai-positive ">
                <div>Создано: <b>{importResult.services?.created || 0}</b></div>
                <div>Обновлено: <b>{importResult.services?.updated || 0}</b></div>
                <div>Пропущено: <b>{importResult.services?.skipped || 0}</b></div>
                <div>Новых категорий: <b>{importResult.categories?.created || 0}</b></div>
              </div>
              {[...(importResult.errors?.parse || []), ...(importResult.errors?.import || [])].length > 0 && <ul className="list-disc pl-5 text-sm mt-2">
                {[...(importResult.errors?.parse || []), ...(importResult.errors?.import || [])].map((message, index) => <li key={index}>{message}</li>)}
              </ul>}
            </div>
          )}

          <div className="flex justify-end space-x-3 pt-4 border-t">
            <button onClick={closeImportModal} className={buttonSecondaryClasses}>
              {importResult ? 'Закрыть' : 'Отмена'}
            </button>
            {!importResult && importPreview && (
              <button onClick={handleImportConfirm} className={buttonPrimaryClasses} disabled={importLoading || !canImportPreview(importPreview)} {...permissionProps(user, "directory_view", "directory_edit")}>
                {importLoading ? 'Импорт...' : `Импортировать (${importPreview.total_services || 0})`}
              </button>
            )}
          </div>
        </div>
      </Modal>

      {/* Clear Price Modal */}
      <Modal
        show={showClearModal}
        onClose={() => setShowClearModal(false)}
        title="🗑️ Очистка прайса"
        size="max-w-md"
      >
        <div className="space-y-4">
          {priceStats && (
            <div className="bg-curai-warningBg p-4 rounded-md border border-curai-warning ">
              <h4 className="font-medium text-curai-warning mb-2">Текущая статистика:</h4>
              <div className="text-sm space-y-1 text-curai-warning ">
                <div>• Услуг в прайсе: <b>{priceStats.service_prices?.active || 0}</b></div>
                <div>• Категорий услуг: <b>{priceStats.service_categories?.active || 0}</b></div>
                <div>• Специальностей врачей: <b>{priceStats.specialties?.active || 0}</b></div>
                {priceStats.service_prices?.categories_list?.length > 0 && (
                  <div className="mt-2 pt-2 border-t border-curai-warning">
                    <span className="text-xs">Категории: {priceStats.service_prices.categories_list.slice(0, 5).join(', ')}{priceStats.service_prices.categories_list.length > 5 ? '...' : ''}</span>
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="bg-curai-negativeBg p-4 rounded-md border border-curai-negative ">
            <p className="text-curai-negative text-sm">
              ⚠️ <b>Внимание!</b> Будут удалены все услуги из прайса и категории услуг.
            </p>
            <p className="text-curai-negative text-xs mt-2">
              Специальности врачей по умолчанию НЕ удаляются (они могут быть привязаны к врачам).
            </p>
          </div>

          <div className="flex flex-col gap-3 pt-4 border-t">
            <button
              onClick={() => handleClearPrices(false)}
              disabled={clearLoading}
              className={`w-full ${buttonDangerClasses}`}
             {...permissionProps(user, "directory_view", "directory_delete")}>
              {clearLoading ? 'Удаление...' : '🗑️ Очистить прайс'}
            </button>
            <button
              onClick={() => handleClearPrices(true)}
              disabled={clearLoading}
              className="w-full px-4 py-2 text-sm border-2 border-curai-negative text-curai-negative hover:bg-curai-negativeBg rounded-md transition"
             {...permissionProps(user, "directory_view", "directory_delete")}>
              🗑️ Очистить прайс + импортированные специальности
            </button>
            <button
              onClick={() => setShowClearModal(false)}
              className={`w-full ${buttonSecondaryClasses}`}
            >
              Отмена
            </button>
          </div>
        </div>
      </Modal>

        </div>
      </PagePanel>
    </div>
  );
};

export default ServicePrices;
