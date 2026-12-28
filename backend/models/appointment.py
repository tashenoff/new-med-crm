"""
Appointment Models Module

This module contains all Pydantic models related to appointments,
appointment scheduling, and appointment management.
"""

from pydantic import BaseModel, Field, validator
from typing import Optional
from datetime import datetime
from enum import Enum
import uuid
from .attribution import AttributionDimensions


class AppointmentStatus(str, Enum):
    """Appointment status enum"""
    UNCONFIRMED = "unconfirmed"       # Не подтверждено - желтый
    CONFIRMED = "confirmed"           # Подтверждено - зеленый
    ARRIVED = "arrived"              # Пациент пришел - синий
    IN_PROGRESS = "in_progress"      # На приеме - оранжевый
    COMPLETED = "completed"          # Завершен - темно-зеленый
    CANCELLED = "cancelled"          # Отменено - красный
    NO_SHOW = "no_show"             # Не явился - серый


class Appointment(AttributionDimensions):
    """Main appointment model"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    patient_id: str
    doctor_id: str
    reserve_booking: bool = False
    room_id: Optional[str] = None  # ID кабинета
    appointment_date: str  # Store as string in ISO format (YYYY-MM-DD)
    appointment_time: str  # Format: "HH:MM"
    end_time: Optional[str] = None  # Format: "HH:MM"
    price: Optional[float] = None  # Price of the appointment
    deposit_type: Optional[str] = None  # 'percent' или 'fixed'
    deposit: Optional[float] = None  # Deposit amount (предоплата/депозит) - процент или сумма
    payment_type_id: Optional[str] = None  # Способ оплаты депозита из справочника
    deposit_refunded_kzt: float = 0
    payment_type_name: Optional[str] = None  # Сохранённое название при внесении
    source: Optional[str] = None  # Тип источника (канал привлечения)
    source_id: Optional[str] = None  # ID источника из CRM
    status: AppointmentStatus = AppointmentStatus.UNCONFIRMED
    reason: Optional[str] = None
    service_id: Optional[str] = None  # Компонент комплекса, на который запись (для комплексов)
    complex_id: Optional[str] = None  # Родительская комплексная услуга
    complex_name: Optional[str] = None  # Название комплекса (для отображения)
    notes: Optional[str] = None
    patient_notes: Optional[str] = None  # Notes about the patient (separate from appointment notes)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    
    @validator('appointment_date')
    def validate_appointment_date(cls, v):
        """Validate appointment date is in YYYY-MM-DD format"""
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise ValueError('Date must be in YYYY-MM-DD format')
        return v
    
    @validator('appointment_time', 'end_time')
    def validate_time_format(cls, v):
        """Validate and normalize time format to HH:MM"""
        if v is not None and v != "":
            # Try different time formats
            for fmt in ["%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p"]:
                try:
                    time_obj = datetime.strptime(v, fmt)
                    # Always return in HH:MM format
                    return time_obj.strftime("%H:%M")
                except ValueError:
                    continue
            # If none of the formats matched, raise error
            raise ValueError('Time must be in HH:MM, HH:MM:SS, or 12-hour format')
        return v
    
    @validator('price')
    def validate_price(cls, v):
        """Validate price is positive"""
        if v is not None and v < 0:
            raise ValueError('Price must be positive')
        return v


class AppointmentCreate(AttributionDimensions):
    """Model for creating appointment"""
    patient_id: str
    doctor_id: str
    reserve_booking: bool = False
    room_id: Optional[str] = None
    appointment_date: str  # Accept as string in ISO format (YYYY-MM-DD)
    appointment_time: str
    end_time: Optional[str] = None
    price: Optional[float] = None
    service_id: Optional[str] = None  # Компонент комплекса (для комплексов)
    complex_id: Optional[str] = None
    complex_name: Optional[str] = None
    deposit_type: Optional[str] = None  # 'percent' или 'fixed'
    deposit: Optional[float] = None  # Deposit amount (предоплата/депозит) - процент или сумма
    payment_type_id: Optional[str] = None  # ID типа оплаты
    source: Optional[str] = None  # Тип источника (канал привлечения)
    source_id: Optional[str] = None  # ID источника из CRM
    status: Optional[AppointmentStatus] = AppointmentStatus.UNCONFIRMED
    reason: Optional[str] = None
    notes: Optional[str] = None
    patient_notes: Optional[str] = None
    
    @validator('appointment_date')
    def validate_appointment_date(cls, v):
        """Validate appointment date is in YYYY-MM-DD format"""
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise ValueError('Date must be in YYYY-MM-DD format')
        return v
    
    @validator('appointment_time', 'end_time')
    def validate_time_format(cls, v):
        """Validate time format is HH:MM"""
        if v is not None:
            try:
                datetime.strptime(v, "%H:%M")
            except ValueError:
                raise ValueError('Time must be in HH:MM format')
        return v
    
    @validator('price', 'deposit')
    def validate_price(cls, v):
        """Validate price is positive"""
        if v is not None and v < 0:
            raise ValueError('Price must be positive')
        return v


class AppointmentUpdate(AttributionDimensions):
    """Model for updating appointment"""
    patient_id: Optional[str] = None
    doctor_id: Optional[str] = None
    reserve_booking: Optional[bool] = None
    room_id: Optional[str] = None
    appointment_date: Optional[str] = None  # Accept as string in ISO format (YYYY-MM-DD)
    appointment_time: Optional[str] = None
    end_time: Optional[str] = None
    price: Optional[float] = None
    deposit_type: Optional[str] = None  # 'percent' или 'fixed'
    deposit: Optional[float] = None  # Deposit amount (предоплата/депозит) - процент или сумма
    payment_type_id: Optional[str] = None  # ID типа оплаты
    source: Optional[str] = None  # Тип источника (канал привлечения)
    source_id: Optional[str] = None  # ID источника из CRM
    status: Optional[AppointmentStatus] = None
    reason: Optional[str] = None
    notes: Optional[str] = None
    patient_notes: Optional[str] = None
    
    @validator('appointment_date')
    def validate_appointment_date(cls, v):
        """Validate appointment date is in YYYY-MM-DD format"""
        if v is not None:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise ValueError('Date must be in YYYY-MM-DD format')
        return v
    
    @validator('appointment_time', 'end_time')
    def validate_time_format(cls, v):
        """Validate time format is HH:MM"""
        if v is not None:
            try:
                datetime.strptime(v, "%H:%M")
            except ValueError:
                raise ValueError('Time must be in HH:MM format')
        return v
    
    @validator('price', 'deposit')
    def validate_price(cls, v):
        """Validate price is positive"""
        if v is not None and v < 0:
            raise ValueError('Price must be positive')
        return v


class AppointmentWithDetails(AttributionDimensions):
    """Appointment model with detailed information (for API responses)"""
    created_by: Optional[str] = None
    created_by_role: Optional[str] = None
    creation_source: str = "unknown"
    id: str
    patient_id: str
    doctor_id: str
    reserve_booking: bool = False
    room_id: Optional[str] = None
    appointment_date: str  # Return as string in ISO format (YYYY-MM-DD)
    appointment_time: str
    end_time: Optional[str]
    price: Optional[float]
    deposit_type: Optional[str] = None  # 'percent' или 'fixed'
    deposit: Optional[float]  # Deposit amount (предоплата/депозит) - процент или сумма
    payment_type_id: Optional[str] = None
    deposit_refunded_kzt: float = 0
    payment_type_name: Optional[str] = None  # Название типа оплаты
    source: Optional[str] = None  # Тип источника (канал привлечения)
    source_id: Optional[str] = None  # ID источника из CRM
    status: AppointmentStatus
    reason: Optional[str]
    service_id: Optional[str] = None
    complex_id: Optional[str] = None
    complex_name: Optional[str] = None
    notes: Optional[str]
    patient_notes: Optional[str]
    patient_name: str
    doctor_name: str
    doctor_specialty: str
    doctor_color: str
    created_at: datetime
    updated_at: datetime
