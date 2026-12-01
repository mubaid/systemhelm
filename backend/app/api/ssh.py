from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import SSHKey, SSHKeyAddRequest, SSHKeyDeleteRequest
from backend.app.services.ssh import list_keys, add_key, delete_key, generate_keypair
from backend.app.dependencies import get_current_user

router = APIRouter(prefix="/api/ssh", tags=["ssh"])


@router.get("/keys", response_model=list[SSHKey])
def get_ssh_keys(username: str = Depends(get_current_user)):
    return list_keys(username)


@router.post("/keys")
def add_ssh_key(
    body: SSHKeyAddRequest,
    username: str = Depends(get_current_user),
):
    result = add_key(username, body.public_key)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/keys")
def delete_ssh_key(
    body: SSHKeyDeleteRequest,
    username: str = Depends(get_current_user),
):
    result = delete_key(username, body.key_string)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/keys/generate")
def generate_ssh_keypair(username: str = Depends(get_current_user)):
    result = generate_keypair(username)
    if result["status"] == "error":
        raise HTTPException(status_code=500, detail=result["message"])
    return result
