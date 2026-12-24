from datetime import datetime
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport
from mongomock_motor import AsyncMongoMockClient
from crm.routes.tasks import router
from dependencies import get_current_user
from database import get_database

pytestmark=pytest.mark.asyncio

async def test_summary_period_patient_identity_counts_and_permissions():
    db=AsyncMongoMockClient()['task_summary_test']
    await db.patients.insert_many([{'id':'p1','full_name':'Current patient'}, {'id':'p2','full_name':'Current patient'}])
    start=datetime(2026,12,22,19)
    base=dict(title='Follow-up',kind='task',type='call',created_at=start,updated_at=start,assigned_to='a',status='new')
    docs=[dict(base,id=str(i),client_id='p1',contact_name='Old patient name') for i in range(52)]
    docs += [
        dict(base,id='complete',client_id='p1',contact_name='Old patient name',status='completed'),
        dict(base,id='in-progress',client_id='p2',contact_name='Another patient',status='in_progress',due_date=datetime(2000,1,1)),
        dict(base,id='cancelled',client_id='p2',status='cancelled'),
        dict(base,id='unlinked',status='new',due_date=datetime(2000,1,1)),
        dict(base,id='note',kind='note'),
        dict(base,id='comment',kind='comment'),
        dict(base,id='old-note',kind=None,type='note'),
        dict(base,id='before',created_at=datetime(2026,12,22,18,59,59)),
        dict(base,id='after',created_at=datetime(2026,12,23,19)),
        dict(base,id='other-assignee',assigned_to='b'),
    ]
    await db.crm_tasks.insert_many(docs)
    permissions=['crm_tasks_view']
    app=FastAPI();app.include_router(router,prefix='/api/crm')
    app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(id='u',role='admin',is_active=True,permissions=permissions)
    app.dependency_overrides[get_database]=lambda:db
    params=dict(date_from='2026-12-23',date_to='2026-12-23',assigned_to='a')
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
        response=await client.get('/api/crm/tasks/summary',params=params)
        assert response.status_code==200,response.text
        report=response.json()
        assert report['totals']==dict(total=56,in_progress=1,completed=1,not_completed=54,overdue=2,cancelled=1)
        assert len(report['patients'])==2
        assert sum(x['total'] for x in report['patients'])+report['unlinked']['total']==report['totals']['total']
        assert report['patients'][0]['patient_id']=='p1' and report['patients'][0]['total']==53
        assert report['patients'][0]['name']=='Old patient name'
        assert report['patients'][1]['not_completed']==1
        assert report['patients'][1]['name']=='Another patient'
        searched=await client.get('/api/crm/tasks/summary',params=dict(params,search='Old patient name'))
        assert searched.json()['totals']['total']==53
        assert report['unlinked']['total']==1
        permissions.append('patients_view')
        report2=(await client.get('/api/crm/tasks/summary',params=params)).json()
        assert len(report2['patients'])==2
        assert {r['name'] for r in report2['patients']}=={'Current patient'}
        r=await client.get('/api/crm/tasks',params=dict(params,kind='task',limit=200,client_id='p1'))
        assert r.status_code==200,r.text
        assert len(r.json())==53
        bad=await client.get('/api/crm/tasks/summary',params={'date_from':'2026-12-24','date_to':'2026-12-23'})
        assert bad.status_code==422
        permissions.clear()
        assert (await client.get('/api/crm/tasks/summary')).status_code==403
