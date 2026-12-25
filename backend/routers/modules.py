from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict
from typing import Literal
from database import db
from models.auth import UserInDB,UserRole
from routers.auth import get_current_active_user
from services.module_control import module_mode,marketplace_status,transition

modules_router=APIRouter(tags=["Marketplace"])

class TransitionRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action:Literal["connect_empty","prepare","cancel_preparation","activate","pause","resume"]
    revision:int
    confirmed:bool
    reconciled:bool=False

@modules_router.get("/modules/status")
async def status(user:UserInDB=Depends(get_current_active_user)):
    return {"warehouse_mode":await module_mode(db)}

@modules_router.get("/modules/marketplace")
async def catalog(user:UserInDB=Depends(get_current_active_user)):
    if user.role!=UserRole.SUPER_ADMIN:
        raise HTTPException(403,"Доступно только суперадминистратору")
    return await marketplace_status(db)

@modules_router.post("/modules/warehouse/transition")
async def change(request:TransitionRequest,user:UserInDB=Depends(get_current_active_user)):
    return await transition(db,user,request.action,request.revision,request.confirmed,request.reconciled)
