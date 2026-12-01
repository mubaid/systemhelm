from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import UsersAndGroups, UserCreateRequest, UserUpdateRequest, GroupCreateRequest
from backend.app.services.users import (
    get_users_and_groups, create_user, delete_user, update_user,
    add_user_to_sudo, remove_user_from_sudo, create_group, delete_group,
)
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=UsersAndGroups)
def get_users_and_groups_endpoint(_username: str = Depends(get_current_user)):
    return get_users_and_groups()


@router.post("/users")
def create_user_endpoint(body: UserCreateRequest, _admin: str = Depends(requires_admin)):
    result = create_user(body.username, body.password, body.uid, body.shell, body.home, body.groups)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/users/{username}")
def delete_user_endpoint(username: str, remove_home: bool = False, _admin: str = Depends(requires_admin)):
    result = delete_user(username, remove_home)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.put("/users/{username}")
def update_user_endpoint(username: str, body: UserUpdateRequest, _admin: str = Depends(requires_admin)):
    result = update_user(username, body.shell, body.home, body.groups, body.password)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/users/{username}/sudo")
def add_sudo(username: str, _admin: str = Depends(requires_admin)):
    result = add_user_to_sudo(username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/users/{username}/sudo")
def remove_sudo(username: str, _admin: str = Depends(requires_admin)):
    result = remove_user_from_sudo(username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/groups")
def create_group_endpoint(body: GroupCreateRequest, _admin: str = Depends(requires_admin)):
    result = create_group(body.name, body.gid)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/groups/{name}")
def delete_group_endpoint(name: str, _admin: str = Depends(requires_admin)):
    result = delete_group(name)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
