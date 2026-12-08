"""Authenticated local API for selecting and managing the hosted model."""

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StrictBool

from . import Login, RechargeInput, RechargeOrder, RunCharges, Wallet, read_login
from .client import CloudStatus

router = APIRouter(prefix="/api/cloud-model", tags=["cloud-model"])


class CloudSelection(BaseModel):
    active: StrictBool


class CloudModelChoice(BaseModel):
    model: str = Field(min_length=1, max_length=200)


@router.get("", response_model=CloudStatus)
async def cloud_model_status(request: Request, refresh: bool = False):
    cloud = request.app.state.services.settings.cloud
    if refresh and cloud.status().signed_in:
        await cloud.wallet()
    return cloud.status()


@router.post("/session", response_model=CloudStatus, openapi_extra={
    "requestBody": {"required": True, "content": {"application/json": {"schema": Login.model_json_schema()}}},
})
async def cloud_model_login(request: Request):
    return await request.app.state.services.settings.cloud.sign_in(await read_login(request))


@router.delete("/session", response_model=CloudStatus)
async def cloud_model_logout(request: Request):
    return await request.app.state.services.settings.cloud.sign_out()


@router.put("/active", response_model=CloudStatus)
async def choose_cloud_model(body: CloudSelection, request: Request):
    return await request.app.state.services.settings.cloud.set_active(body.active)


@router.put("/model", response_model=CloudStatus)
async def select_cloud_model(body: CloudModelChoice, request: Request):
    return await request.app.state.services.settings.cloud.select_model(body.model)


@router.get("/wallet", response_model=Wallet)
async def cloud_model_wallet(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.services.settings.cloud.wallet()


@router.get("/runs/{run_id}/charges", response_model=RunCharges)
async def cloud_model_run_charges(run_id: str, request: Request, response: Response,
                                  offset: int = Query(0, ge=0, le=2_000_000_000), limit: int = Query(30, ge=1, le=100)):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.services.settings.cloud.run_charges(run_id, offset, limit)


@router.post("/recharges", response_model=RechargeOrder)
async def create_recharge(body: RechargeInput, request: Request):
    return await request.app.state.services.settings.cloud.recharge(package=body.package)


@router.post("/recharges/{order_id}/refresh", response_model=RechargeOrder)
async def refresh_recharge(order_id: str, request: Request):
    return await request.app.state.services.settings.cloud.recharge(order_id=order_id)
