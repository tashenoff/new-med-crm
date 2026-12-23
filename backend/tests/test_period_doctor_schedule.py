"""Synthetic Mongo/API tests for date-specific schedule overrides."""
from datetime import datetime
from types import SimpleNamespace
import pytest
from fastapi import FastAPI,HTTPException
from httpx import ASGITransport,AsyncClient
from mongomock_motor import AsyncMongoMockClient
from routers import doctors
from models.auth import UserRole
from services.period_schedule import SchedulePeriodWrite,save_period_schedule,get_period_schedule,range_days,period_snapshot
from services.monthly_schedule import MonthlyScheduleWrite,save_monthly_plan,effective_doctor_schedule,effective_room_schedule,ensure_weekly_room_not_conflicting
from services.appointment_scheduling import validate_booking,resolve_booking_time
from services.room_service import RoomService

pytestmark=pytest.mark.asyncio
async def fixture():
 db=AsyncMongoMockClient()["period_test_memory"]
 now=datetime(2026,12,23)
 await db.doctors.insert_many([{"id":d,"full_name":d,"is_active":True} for d in ("d1","d2")])
 await db.rooms.insert_many([{"id":r,"name":r,"is_active":True,"number":None,"description":None,"created_at":now,"updated_at":now} for r in ("a","b")])
 weekly={"id":"weekly","doctor_id":"d1","day_of_week":2,"room_id":"a","start_time":"09:00","end_time":"12:00","is_active":True}
 await db.doctor_schedules.insert_one(dict(weekly))
 await db.room_schedules.insert_one(dict(weekly))
 return db

def shift(room="b",start="10:00",end="15:00"):
 return {"room_id":room,"start_time":start,"end_time":end}

def body(start="2027-01-20",end="2027-02-10",revision=0,edit=None):
 dates=range_days(start,end)
 return SchedulePeriodWrite(date_from=start,date_to=end,revision=revision,days=[{"date":day,"shifts":edit(day) if edit else [shift()]} for day in dates])

def appt(day,room="a",start="09:30",end="10:00",doctor="d1",**extra):
 return {"appointment_date":day,"doctor_id":doctor,"room_id":room,"appointment_time":start,"end_time":end,"status":"confirmed",**extra}

async def test_arbitrary_period_preserves_both_partial_months_and_legacy_complex():
 db=await fixture()
 # January 13 is a Wednesday outside range, February 17 outside as well.
 before=await effective_doctor_schedule(db,"d1","2027-01-13")
 after=await effective_doctor_schedule(db,"d1","2027-02-17")
 # Complex manual booking outside shifts uses historical exception, even with a partial override in that month.
 manual=appt("2027-01-13",room="a",start="17:00",end="18:00",complex_id="complex",id="legacy")
 await validate_booking(db,manual)
 await db.appointments.insert_one(dict(manual))
 existing=await db.appointments.find_one({"id":"legacy"},{"_id":0})
 result=await save_period_schedule(db,"d1",body(edit=lambda day: [] if day=="2027-01-21" else [shift()]))
 assert result["revision"]==1
 assert await effective_doctor_schedule(db,"d1","2027-01-13")==before
 assert await effective_doctor_schedule(db,"d1","2027-02-17")==after
 assert await db.appointments.find_one({"id":"legacy"},{"_id":0})==existing
 # Outside range retains the legacy complex exception on another date with no patient yet.
 await validate_booking(db,appt("2027-02-17",room="a",start="17:00",end="18:00",complex_id="complex"))
 assert (await effective_doctor_schedule(db,"d1","2027-01-20"))[0]["room_id"]=="b"
 assert await effective_doctor_schedule(db,"d1","2027-01-21")==[]
 assert (await resolve_booking_time(db,appt("2027-01-20",room=None,start="10:00",end="10:30")))["room_id"]=="b"
 with pytest.raises(HTTPException):
  await validate_booking(db,appt("2027-01-21",room="b",complex_id="complex",start="10:00",end="10:30"))
 assert await db.doctor_schedules.count_documents({})==1

async def test_period_patches_existing_monthly_plan_only_inside_range_and_multiple_shifts():
 db=await fixture()
 old=[dict(date="2027-01-13",**shift("a")),dict(date="2027-01-27",**shift("a"))]
 await save_monthly_plan(db,"d1",MonthlyScheduleWrite(month="2027-01",revision=0,shifts=old))
 await save_period_schedule(db,"d1",body("2027-01-20","2027-01-22",edit=lambda d:[shift("b","09:00","12:00"),shift("a","13:00","15:00")] if d.endswith("20") else []))
 assert (await effective_doctor_schedule(db,"d1","2027-01-13"))[0]["room_id"]=="a"
 assert (await effective_doctor_schedule(db,"d1","2027-01-27"))[0]["room_id"]=="a"
 result=await effective_doctor_schedule(db,"d1","2027-01-20")
 assert len(result)==2 and {r["room_id"] for r in result}=={"a","b"}
 assert await effective_doctor_schedule(db,"d1","2027-01-21")==[]
 base=await db.doctor_monthly_schedules.find_one({"_id":"2027-01"})
 assert base["plans"][0]["shifts"]==old

async def test_room_api_date_overrides_and_other_doctors_conflict():
 db=await fixture()
 await save_period_schedule(db,"d1",body("2027-01-20","2027-01-20"))
 room_rows=await RoomService(db).get_rooms_with_schedule("2027-01-13","2027-01-27")
 rooms={r.id:r for r in room_rows}
 assert any(o.date=="2027-01-20" and o.doctor_ids==["d1"] for o in rooms["a"].calendar_overrides)
 assert [r.date for r in rooms["b"].calendar_shifts]==["2027-01-20"]
 weekly=[r.model_dump() for r in rooms["a"].schedule]
 assert await effective_room_schedule(db,"a","2027-01-20",weekly)==[]
 assert len(await effective_room_schedule(db,"a","2027-01-13",weekly))==1
 with pytest.raises(HTTPException) as e:
  await save_period_schedule(db,"d2",body("2027-01-20","2027-01-20",revision=1))
 assert e.value.status_code==409
 with pytest.raises(HTTPException):
  await ensure_weekly_room_not_conflicting(db,"b","d2",2,"11:00","12:00")
 assert (await period_snapshot(db))["revision"]==1

async def test_visit_conflict_prevalidates_entire_range_and_cancelled_allows_save():
 db=await fixture()
 visit=appt("2027-02-10",id="inside")
 await db.appointments.insert_one(dict(visit))
 with pytest.raises(HTTPException) as e:
  await save_period_schedule(db,"d1",body())
 assert e.value.status_code==409 and "2027-02-10" in e.value.detail
 assert await db.doctor_monthly_schedules.count_documents({})==0
 assert await db.appointments.find_one({"id":"inside"},{"_id":0})==visit
 await db.appointments.update_one({"id":"inside"},{"$set":{"status":"cancelled"}})
 result=await save_period_schedule(db,"d1",body())
 assert result["revision"]==1
 with pytest.raises(HTTPException) as e:
  await save_period_schedule(db,"d1",body(revision=0))
 assert e.value.status_code==409

async def test_year_range_and_partial_reedit_through_http_api(monkeypatch):
 db=await fixture()
 monkeypatch.setattr(doctors,"db",db)
 app=FastAPI();app.include_router(doctors.doctors_router,prefix="/api")
 who=SimpleNamespace(role=UserRole.SUPER_ADMIN,is_active=True,id="fixture")
 app.dependency_overrides[doctors.get_current_active_user]=lambda:who
 async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
  url="/api/doctors/d1/schedule-period"
  r=await http.get(url,params={"date_from":"2027-01-01","date_to":"2027-12-31"})
  assert r.status_code==200,r.text
  assert len(r.json()["days"])==365
  payload=body("2027-01-01","2027-12-31",edit=lambda d: [shift()] if datetime.fromisoformat(d).weekday()<5 else []).model_dump()
  r=await http.put(url,json=payload);assert r.status_code==200,r.text
  revision=r.json()["revision"]
  assert (await effective_doctor_schedule(db,"d1","2027-12-31"))[0]["room_id"]=="b"
  r=await http.put(url,json=body("2027-03-02","2027-03-02",revision,lambda day:[shift("a")]).model_dump())
  assert r.status_code==200,r.text
  assert (await effective_doctor_schedule(db,"d1","2027-03-02"))[0]["room_id"]=="a"
  assert (await effective_doctor_schedule(db,"d1","2027-03-03"))[0]["room_id"]=="b"

async def test_reserve_booking_can_remain_on_day_off_and_new_shifts_must_fit():
 db=await fixture()
 reserve=appt("2027-01-21",room="b",start="11:00",end="11:30",reserve_booking=True,id="reserved")
 await db.appointments.insert_one(dict(reserve))
 result=await save_period_schedule(db,"d1",body("2027-01-21","2027-01-21",edit=lambda d:[]))
 assert result["revision"]==1
 assert await db.appointments.find_one({"id":"reserved"},{"_id":0})==reserve
 with pytest.raises(HTTPException):
  await save_period_schedule(db,"d1",body("2027-01-21","2027-01-21",revision=1,edit=lambda d:[shift("b","14:00","15:00")]))
 assert (await period_snapshot(db))["revision"]==1
 result=await save_period_schedule(db,"d1",body("2027-01-21","2027-01-21",revision=1,edit=lambda d:[shift("b","10:00","12:00")]))
 assert result["revision"]==2

async def test_multi_shift_selects_correct_room_by_requested_time():
 db=await fixture()
 await save_period_schedule(db,"d1",body("2027-01-20","2027-01-20",edit=lambda day:[shift("a","09:00","12:00"),shift("b","13:00","16:00")]))
 result=await resolve_booking_time(db,appt("2027-01-20",room=None,start="14:00",end="14:30"))
 assert result["room_id"]=="b"
