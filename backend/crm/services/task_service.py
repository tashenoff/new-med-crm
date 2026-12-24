"""Task persistence shared by CRM lists and WhatsApp activity composer."""
import re
import uuid
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from ..models.task import Task, TaskStatus
from ..schemas.task_schemas import TaskCreate, TaskUpdate, TaskSearchFilters
from services.wazzup_chat_service import WazzupChatService
from .task_contact_service import TaskContactService
from permission_policy import has_permission

class TaskService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
        self.collection = db.crm_tasks

    async def _prepare(self, values, existing=None, current_user=None):
        existing = existing or {}
        # Authorize source access before probing whether an identity exists.
        if current_user is not None:
            for field, permission in (('chat_phone','crm_view'),('lead_id','crm_view'),('client_id','patients_view')):
                if values.get(field) and (not existing or values[field] != existing.get(field) or values.get('chat_phone')):
                    if not has_permission(current_user,permission):
                        raise HTTPException(403, 'Contact source access denied')
        for required in ('title', 'kind', 'type', 'status', 'priority'):
            if required in values and values[required] is None:
                raise HTTPException(422, f'{required} cannot be null')
        if values.get('lead_id') and values.get('lead_id') != existing.get('lead_id'):
            if not await self.db.crm_leads.find_one({'id': values['lead_id']}):
                raise HTTPException(422, 'Заявка не найдена')
        if 'title_id' in values and values['title_id']:
            title = await self.db.crm_task_titles.find_one({'id': values['title_id']})
            if not title or (not title.get('is_active', True) and values['title_id'] != existing.get('title_id')):
                raise HTTPException(422, 'Название задачи отсутствует в активном справочнике')
            values['title'] = title['name']
        if 'assigned_to' in values:
            if values['assigned_to']:
                choices = await self.assignees()
                assignee = next((item for item in choices if item['id'] == values['assigned_to']), None)
                if not assignee:
                    raise HTTPException(422, 'Responsible employee not found or inactive')
                values['assigned_to_name'] = assignee['name']
            else:
                values['assigned_to_name'] = None
        if 'chat_phone' in values:
            if values['chat_phone']:
                phone = WazzupChatService._norm_phone(values['chat_phone'])
                if not re.fullmatch(r'\+\d{7,15}', phone):
                    raise HTTPException(422, 'Некорректный телефон чата')
                chat = await self._task_chat_identity(phone)
                if not chat:
                    raise HTTPException(404, 'Чат не найден')
                values.update(chat_phone=phone, chat_name=chat.get('contact_name') or chat.get('patient_name') or phone)
                # Link only from the verified chat, never from a client supplied name.
                values['lead_id'] = chat.get('linked_lead_id') or chat.get('lead_id')
                values['client_id'] = chat.get('linked_patient_id') or chat.get('patient_id')
            else:
                values['chat_name'] = None
        contacts = TaskContactService(self.db)
        supplied_contact = values.get('contact_id')
        if supplied_contact:
            if values.get('chat_phone') or values.get('lead_id') or values.get('client_id'):
                raise HTTPException(422, 'Use one contact context')
            contact = await contacts.resolve(supplied_contact, current_user)
            source, raw_id = contact['id'].split(':', 1)
            values.update(lead_id=raw_id if source == 'lead' else None,
                          client_id=raw_id if source == 'patient' else None,
                          contact_name=contact['name'], chat_phone=None, chat_name=None)
        elif 'contact_id' in values and values['contact_id'] is None and existing and not any(values.get(k) for k in ('lead_id','client_id','chat_phone')):
            values.update(lead_id=None,client_id=None,contact_name=None,chat_phone=None,chat_name=None)
        # Legacy kanban/chat payloads still resolve against canonical sources.
        if not supplied_contact:
            bound = []
            for field, source in (('lead_id','lead'),('client_id','patient')):
                if values.get(field) and (not existing or values[field] != existing.get(field) or values.get('chat_phone')):
                    bound.append(await contacts.resolve(source + ':' + values[field],current_user))
            if bound:
                contact = bound[-1]
                values.update(contact_id=contact['id'],contact_name=contact['name'])
        if values.get('kind', existing.get('kind', 'task')) != 'task':
            values.update(due_date=None, due_time=None)
        return values

    async def _task_chat_identity(self, phone):
        """Read-only identity resolution, including leads with no messages yet.

        Do not use get_chat: its enrichment writes to the chat collection.
        Never choose an arbitrary person when a shared number is ambiguous.
        """
        chat = await self.db.wazzup_chats.find_one({'phone': phone})
        if chat and (chat.get('linked_lead_id') or chat.get('linked_patient_id')):
            return chat
        leads = await self.db.crm_leads.find({}, {
            'id': 1, 'phone': 1, 'first_name': 1, 'last_name': 1,
            'middle_name': 1, 'name': 1, 'converted_to_client_id': 1,
        }).to_list(length=None)
        patients = await self.db.patients.find({}, {
            'id': 1, 'phone': 1, 'full_name': 1,
        }).to_list(length=None)
        matching_leads = [d for d in leads if d.get('id') and not d.get('converted_to_client_id')
                          and WazzupChatService._norm_phone(d.get('phone') or '') == phone]
        matching_patients = [d for d in patients if d.get('id')
                             and WazzupChatService._norm_phone(d.get('phone') or '') == phone]
        if len(matching_leads) + len(matching_patients) > 1:
            raise HTTPException(409, 'Several clients share this phone; link the conversation to one client first')
        result = dict(chat or {})
        if matching_leads:
            lead = matching_leads[0]
            name = ' '.join(filter(None, [lead.get('first_name'), lead.get('last_name'), lead.get('middle_name')])) or lead.get('name')
            result.update(linked_lead_id=lead['id'], contact_name=name or phone)
        elif matching_patients:
            patient = matching_patients[0]
            result.update(linked_patient_id=patient['id'], contact_name=patient.get('full_name') or phone)
        return result or None

    async def create_task(self, task_data: TaskCreate, created_by=None, current_user=None) -> Task:
        values = await self._prepare(task_data.model_dump(), current_user=current_user)
        now = datetime.utcnow()
        task = Task(**dict(values, id=str(uuid.uuid4()), created_by=created_by, created_at=now, updated_at=now))
        if task.is_overdue():
            task.status = TaskStatus.OVERDUE
        await self.collection.insert_one(task.model_dump())
        return task

    async def get_task_by_id(self, task_id) -> Optional[Task]:
        document = await self.collection.find_one({'id': task_id})
        return Task(**document) if document else None

    async def update_task(self, task_id, update_data: TaskUpdate, current_user=None) -> Optional[Task]:
        existing = await self.get_task_by_id(task_id)
        if not existing:
            return None
        values = await self._prepare(update_data.model_dump(exclude_unset=True), existing.model_dump(),current_user=current_user)
        values['updated_at'] = datetime.utcnow()
        if values.get('status') == TaskStatus.COMPLETED:
            values['completed_at'] = datetime.utcnow()
        elif 'status' in values:
            values['completed_at'] = None
        await self.collection.update_one({'id': task_id}, {'$set': values})
        return await self.get_task_by_id(task_id)

    async def delete_task(self, task_id):
        result = await self.collection.delete_one({'id': task_id})
        return result.deleted_count > 0

    @staticmethod
    def _query(filters=None):
        if not filters:
            return {}
        query = {}
        for field in ('status', 'type', 'priority'):
            if getattr(filters, field):
                query[field] = {'$in': getattr(filters, field)}
        for field in ('assigned_to', 'created_by', 'lead_id', 'client_id', 'deal_id', 'doctor_id'):
            if getattr(filters, field):
                query[field] = getattr(filters, field)
        if filters.chat_phone:
            query['chat_phone'] = WazzupChatService._norm_phone(filters.chat_phone)
        if filters.kind:
            if filters.kind == 'note':
                query['$and'] = [{'$or': [{'kind': 'note'}, {'kind': None, 'type': 'note'}]}]
            else:
                query['kind'] = {'$in': ['task', None]} if filters.kind == 'task' else filters.kind
                if filters.kind == 'task':
                    query.setdefault('type', {})['$ne'] = 'note'
        for field, start, end in [('due_date', filters.due_from, filters.due_to), ('created_at', filters.created_from, filters.created_to)]:
            if start or end:
                query[field] = {}
                if start: query[field]['$gte'] = start
                if end: query[field]['$lte'] = end
        if filters.search:
            query['$or'] = [{field: {'$regex': re.escape(filters.search), '$options': 'i'}} for field in ('title', 'description', 'comment', 'chat_name', 'contact_name')]
        if filters.show_overdue:
            query.setdefault('due_date', {})['$lt'] = datetime.utcnow()
            query.setdefault('status', {})['$nin'] = [TaskStatus.COMPLETED, TaskStatus.CANCELLED]
            query['kind'] = {'$in': ['task', None]}
            query.setdefault('type', {})['$ne'] = 'note'
        if not filters.show_completed:
            query.setdefault('status', {})['$ne'] = TaskStatus.COMPLETED
        return query

    async def get_tasks(self, skip=0, limit=50, filters=None) -> List[Task]:
        documents = await self.collection.find(self._query(filters)).sort([('due_date', 1), ('created_at', -1), ('id', 1)]).skip(skip).limit(limit).to_list(length=limit)
        return [Task(**document) for document in documents]

    async def count_tasks(self, filters=None):
        return await self.collection.count_documents(self._query(filters))

    async def summary(self, filters, current_user):
        """Current task status for a creation-date cohort, across every list page."""
        query = self._query(filters)
        # Notes and comments share storage but are not actionable tasks.
        status = {'$ifNull': ['$status', TaskStatus.NEW.value]}
        active = {'$and': [{'$ne': [status, 'completed']}, {'$ne': [status, 'cancelled']}]}
        now = datetime.utcnow()
        overdue = {'$and': [active, {'$lt': [{'$ifNull': ['$due_date', now]}, now]}]}
        count = lambda condition: {'$sum': {'$cond': [condition, 1, 0]}}
        fields = ('total', 'in_progress', 'completed', 'not_completed', 'overdue', 'cancelled')
        pipeline = [
            {'$match': query},
            {'$group': {
                '_id': {'$ifNull': ['$client_id', None]},
                'name': {'$max': {'$ifNull': ['$contact_name', '$chat_name']}},
                'total': {'$sum': 1},
                'in_progress': count({'$eq': [status, 'in_progress']}),
                'completed': count({'$eq': [status, 'completed']}),
                'not_completed': count(active),
                'overdue': count(overdue),
                'cancelled': count({'$eq': [status, 'cancelled']}),
            }}
        ]
        groups = await self.collection.aggregate(pipeline, allowDiskUse=True).to_list(length=None)
        totals = {field: 0 for field in fields}
        unlinked = {field: 0 for field in fields}
        patients = []
        for row in groups:
            counts = {field: row[field] for field in fields}
            for field, amount in counts.items():
                totals[field] += amount
            if row['_id']:
                patients.append(dict(patient_id=row['_id'], name=row.get('name') or '', **counts))
            else:
                for field, amount in counts.items():
                    unlinked[field] += amount
        # Existing task snapshots are visible with task-view permission.
        # Only users with patient-view access may resolve current patient names.
        if patients and has_permission(current_user, 'patients_view'):
            ids = [row['patient_id'] for row in patients]
            names = {}
            for offset in range(0, len(ids), 500):
                batch = await self.db.patients.find({'id': {'$in': ids[offset:offset+500]}}, {'id':1, 'full_name':1, '_id':0}).to_list(length=None)
                names.update({row['id']: row.get('full_name') for row in batch if row.get('id')})
            for row in patients:
                row['name'] = names.get(row['patient_id']) or row['name']
        patients.sort(key=lambda row: (-row['not_completed'], -row['overdue'], row['name'].casefold(), str(row['patient_id'])))
        return {'totals': totals, 'patients': patients, 'unlinked': unlinked}

    async def complete_task(self, task_id):
        return await self.update_task(task_id, TaskUpdate(status=TaskStatus.COMPLETED))

    async def cancel_task(self, task_id):
        return await self.update_task(task_id, TaskUpdate(status=TaskStatus.CANCELLED))

    async def get_tasks_by_lead(self, lead_id):
        return await self.get_tasks(limit=200, filters=TaskSearchFilters(lead_id=lead_id))

    async def get_tasks_by_client(self, client_id):
        return await self.get_tasks(limit=200, filters=TaskSearchFilters(client_id=client_id))

    async def get_overdue_tasks(self, assigned_to=None):
        return await self.get_tasks(limit=200, filters=TaskSearchFilters(assigned_to=assigned_to, show_overdue=True))

    async def get_today_tasks(self, assigned_to=None):
        start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.get_tasks(limit=200, filters=TaskSearchFilters(assigned_to=assigned_to, due_from=start, due_to=start + timedelta(days=1, microseconds=-1), show_completed=False, kind='task'))

    async def update_overdue_tasks(self):
        result = await self.collection.update_many({'due_date': {'$lt': datetime.utcnow()}, 'kind': {'$in': ['task', None]}, 'type': {'$ne': 'note'}, 'status': {'$nin': [TaskStatus.COMPLETED, TaskStatus.CANCELLED, TaskStatus.OVERDUE]}}, {'$set': {'status': TaskStatus.OVERDUE, 'updated_at': datetime.utcnow()}})
        return result.modified_count

    async def assignees(self):
        # Staff is the personnel source of truth; users is its authentication
        # mirror and must not produce duplicate people. Preserve legacy CRM IDs.
        managers = await self.db.crm_managers.find({}, {
            'id': 1, 'first_name': 1, 'last_name': 1, 'middle_name': 1,
            'status': 1,
        }).to_list(length=None)
        staff = await self.db.staff.find({}, {
            '_id': 1, 'full_name': 1, 'is_active': 1,
        }).to_list(length=None)
        legacy_ids = {str(item['id']) for item in managers if item.get('id')}
        result = []
        for item in managers:
            identifier = item.get('id')
            if identifier and item.get('status', 'active') == 'active':
                # Reserved namespace collisions are ambiguous: do not reassign.
                if str(identifier).startswith('staff:'):
                    continue
                name = ' '.join(filter(None, [item.get('last_name'), item.get('first_name'), item.get('middle_name')]))
                result.append({'id': str(identifier), 'name': name or str(identifier)})
        for item in staff:
            if item.get('_id') is None or item.get('is_active') is not True:
                continue
            identifier = 'staff:' + str(item['_id'])
            name = (item.get('full_name') or '').strip()
            if name and identifier not in legacy_ids:
                result.append({'id': identifier, 'name': name})
        return sorted(result, key=lambda item: (item['name'].casefold(), item['id']))
