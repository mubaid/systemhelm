import subprocess
import re
from backend.app.schemas import UserInfo, GroupInfo, UsersAndGroups

_SHELL_RE = re.compile(r"^[a-zA-Z0-9_.\-]+$")
_SHELL_WHITELIST = {"/bin/bash", "/bin/sh", "/usr/sbin/nologin", "/bin/false", "/bin/zsh", "/bin/fish"}
_GROUP_RE = re.compile(r"^[a-z_][a-z0-9_-]*[$]?$")


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required"
    if not _SHELL_RE.match(username):
        return f"Invalid username: {username}"
    if len(username) > 32:
        return "Username too long (max 32 characters)"
    return None


def _validate_shell(shell: str) -> str | None:
    if shell and shell not in _SHELL_WHITELIST:
        return f"Shell not allowed: {shell}"
    return None


def _validate_group_name(name: str) -> str | None:
    if not name:
        return "Group name is required"
    if not _GROUP_RE.match(name):
        return f"Invalid group name: {name}"
    if len(name) > 32:
        return "Group name too long (max 32 characters)"
    return None


def _validate_password(password: str) -> str | None:
    if "\n" in password or "\r" in password:
        return "Password must not contain newline characters"
    return None


SHELLS = ["/bin/bash", "/bin/sh", "/usr/sbin/nologin", "/bin/false", "/bin/zsh", "/bin/fish"]
SYSTEM_UID_MAX = 999


def _get_user_groups(username: str) -> list[str]:
    try:
        result = subprocess.run(["groups", username], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            parts = result.stdout.strip().split(": ", 1)
            if len(parts) == 2:
                return parts[1].split()
    except (FileNotFoundError, OSError):
        pass
    return []


def _get_last_login(username: str) -> str:
    try:
        result = subprocess.run(["lastlog", "-u", username], capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and "Never" not in result.stdout:
            lines = result.stdout.strip().splitlines()
            if len(lines) > 1:
                return " ".join(lines[1].split()[2:])
    except (FileNotFoundError, OSError):
        pass
    return "Never"


def list_users() -> list[UserInfo]:
    users = []
    with open("/etc/passwd") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) < 7:
                continue
            username, _, uid_s, gid_s, _gecos, home, shell = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5], parts[6]
            uid = int(uid_s)
            gid = int(gid_s)
            groups = _get_user_groups(username)
            is_sudo = "sudo" in groups or "root" in groups
            last_login = _get_last_login(username)
            users.append(UserInfo(
                username=username, uid=uid, gid=gid, home=home, shell=shell,
                groups=groups, is_sudo=is_sudo, last_login=last_login,
            ))
    return users


def list_groups() -> list[GroupInfo]:
    groups = []
    with open("/etc/group") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) < 4:
                continue
            name = parts[0]
            gid = int(parts[2])
            members = [m for m in parts[3].split(",") if m]
            groups.append(GroupInfo(name=name, gid=gid, members=members))
    return groups


def get_users_and_groups() -> UsersAndGroups:
    return UsersAndGroups(users=list_users(), groups=list_groups())


def create_user(username: str, password: str, uid: int | None = None, shell: str = "/bin/bash", home: str | None = None, groups: list[str] | None = None) -> dict:
    if not username or not password:
        return {"status": "error", "message": "Username and password are required"}
    err = _validate_username(username)
    if err:
        return {"status": "error", "message": err}
    pw_err = _validate_password(password)
    if pw_err:
        return {"status": "error", "message": pw_err}
    if shell:
        shell_err = _validate_shell(shell)
        if shell_err:
            return {"status": "error", "message": shell_err}
    if uid is not None and uid <= SYSTEM_UID_MAX:
        return {"status": "error", "message": f"UID {uid} is in the system range (must be > {SYSTEM_UID_MAX})"}
    if home:
        if not home.startswith("/"):
            return {"status": "error", "message": f"Invalid home directory: {home}"}
        if ".." in home.split("/"):
            return {"status": "error", "message": f"Invalid home directory: {home}"}
    if groups:
        for group in groups:
            group_err = _validate_group_name(group)
            if group_err:
                return {"status": "error", "message": group_err}
    cmd = ["useradd", "-m"]
    if uid is not None:
        cmd += ["-u", str(uid)]
    if shell:
        cmd += ["-s", shell]
    if home:
        cmd += ["-d", home]
    if groups:
        cmd += ["-G", ",".join(groups)]
    result = subprocess.run(cmd + [username], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to create user {username}"}
    pw_result = subprocess.run(["chpasswd"], input=f"{username}:{password}", capture_output=True, text=True, timeout=10)
    if pw_result.returncode != 0:
        return {"status": "warning", "message": f"User created but password set failed: {pw_result.stderr.strip()}"}
    return {"status": "ok", "message": f"User {username} created"}


def delete_user(username: str, remove_home: bool = False) -> dict:
    err = _validate_username(username)
    if err:
        return {"status": "error", "message": err}
    if username == "root":
        return {"status": "error", "message": "Refusing to delete the root account"}
    # NOTE: refusing to delete the calling admin's own account is out of scope —
    # the service layer has no caller identity. The route stays admin-gated.
    cmd = ["userdel"]
    if remove_home:
        cmd.append("-r")
    result = subprocess.run(cmd + [username], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to delete user {username}"}
    return {"status": "ok", "message": f"User {username} deleted"}


def update_user(username: str, shell: str | None = None, home: str | None = None, groups: list[str] | None = None, password: str | None = None) -> dict:
    err = _validate_username(username)
    if err:
        return {"status": "error", "message": err}
    if password is not None:
        pw_err = _validate_password(password)
        if pw_err:
            return {"status": "error", "message": pw_err}
    if shell is not None:
        shell_err = _validate_shell(shell)
        if shell_err:
            return {"status": "error", "message": shell_err}
    cmd = ["usermod"]
    changes = []
    if shell is not None:
        cmd += ["-s", shell]
        changes.append("shell")
    if home is not None:
        cmd += ["-d", home, "-m"]
        changes.append("home")
    if groups is not None:
        cmd += ["-G", ",".join(groups)]
        changes.append("groups")
    if changes:
        result = subprocess.run(cmd + [username], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return {"status": "error", "message": result.stderr.strip() or f"Failed to update user {username}"}
    if password:
        pw_result = subprocess.run(["chpasswd"], input=f"{username}:{password}", capture_output=True, text=True, timeout=10)
        if pw_result.returncode != 0:
            return {"status": "error", "message": f"Password change failed: {pw_result.stderr.strip()}"}
    return {"status": "ok", "message": f"User {username} updated"}


def add_user_to_sudo(username: str) -> dict:
    err = _validate_username(username)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(["usermod", "-aG", "sudo", username], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to add to sudo"}
    return {"status": "ok", "message": f"{username} added to sudo group"}


def remove_user_from_sudo(username: str) -> dict:
    err = _validate_username(username)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(["deluser", username, "sudo"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        result2 = subprocess.run(["gpasswd", "-d", username, "sudo"], capture_output=True, text=True, timeout=10)
        if result2.returncode != 0:
            return {"status": "error", "message": result2.stderr.strip() or "Failed to remove from sudo"}
    return {"status": "ok", "message": f"{username} removed from sudo group"}


def create_group(name: str, gid: int | None = None) -> dict:
    err = _validate_group_name(name)
    if err:
        return {"status": "error", "message": err}
    cmd = ["groupadd"]
    if gid is not None:
        cmd += ["-g", str(gid)]
    result = subprocess.run(cmd + [name], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to create group {name}"}
    return {"status": "ok", "message": f"Group {name} created"}


def delete_group(name: str) -> dict:
    err = _validate_group_name(name)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(["groupdel", name], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to delete group {name}"}
    return {"status": "ok", "message": f"Group {name} deleted"}
