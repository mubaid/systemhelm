from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import UFWRuleCreate
from backend.app.services.firewall import (
    get_ufw_status, get_ufw_rules, enable_ufw, disable_ufw,
    add_ufw_rule, delete_ufw_rule, reset_ufw
)
from backend.app.dependencies import requires_admin

router = APIRouter(prefix="/api/firewall", tags=["firewall"])


@router.get("", response_model=dict)
def get_firewall_status(_admin: str = Depends(requires_admin)):
    status = get_ufw_status()
    rules = get_ufw_rules()
    return {"status": status.model_dump(), "rules": [r.model_dump() for r in rules]}


@router.post("/enable")
def enable_firewall(_admin: str = Depends(requires_admin)):
    result = enable_ufw()
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/disable")
def disable_firewall(_admin: str = Depends(requires_admin)):
    result = disable_ufw()
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/rules")
def create_firewall_rule(body: UFWRuleCreate, _admin: str = Depends(requires_admin)):
    result = add_ufw_rule(port=body.port, protocol=body.protocol, action=body.action, from_=body.from_)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/rules/{rule_number}")
def delete_firewall_rule(rule_number: int, _admin: str = Depends(requires_admin)):
    result = delete_ufw_rule(rule_number)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/reset")
def reset_firewall(_admin: str = Depends(requires_admin)):
    result = reset_ufw()
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
