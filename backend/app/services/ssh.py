import pwd
import subprocess
import shutil
from pathlib import Path
from backend.app.schemas import SSHKey
from backend.app.services.file_manager import _run_as_user


def list_keys(username: str) -> list[SSHKey]:
    def _read():
        home_dir = Path(pwd.getpwnam(username).pw_dir)
        auth_keys = home_dir / ".ssh" / "authorized_keys"
        keys = []
        if not auth_keys.exists():
            return keys
        
        with open(auth_keys, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(" ", 2)
                if len(parts) >= 2:
                    k_type = parts[0]
                    k_key = parts[1]
                    k_comment = parts[2] if len(parts) > 2 else ""
                    keys.append(SSHKey(type=k_type, key=k_key, comment=k_comment, full_string=line))
        return keys
    return _run_as_user(username, _read)


def add_key(username: str, public_key: str) -> dict:
    def _add():
        home_dir = Path(pwd.getpwnam(username).pw_dir)
        ssh_dir = home_dir / ".ssh"
        auth_keys = ssh_dir / "authorized_keys"
        
        if not ssh_dir.exists():
            ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        else:
            ssh_dir.chmod(0o700)
            
        public_key_clean = public_key.strip()
        if not public_key_clean:
            return {"status": "error", "message": "Empty public key"}
            
        with open(auth_keys, "a", encoding="utf-8") as f:
            f.write(f"{public_key_clean}\n")
            
        auth_keys.chmod(0o600)
        return {"status": "ok", "message": "Key added successfully"}
    return _run_as_user(username, _add)


def delete_key(username: str, key_string: str) -> dict:
    def _delete():
        home_dir = Path(pwd.getpwnam(username).pw_dir)
        auth_keys = home_dir / ".ssh" / "authorized_keys"
        
        if not auth_keys.exists():
            return {"status": "error", "message": "No authorized_keys found"}
            
        with open(auth_keys, "r", encoding="utf-8") as f:
            lines = f.readlines()
            
        new_lines = []
        deleted = False
        for line in lines:
            if line.strip() == key_string.strip() and not deleted:
                # only delete the first exact match in case of duplicates
                deleted = True
                continue
            new_lines.append(line)
            
        if not deleted:
            return {"status": "error", "message": "Key not found in authorized_keys"}
            
        with open(auth_keys, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
            
        return {"status": "ok", "message": "Key deleted successfully"}
    return _run_as_user(username, _delete)


def generate_keypair(username: str) -> dict:
    def _generate():
        import tempfile
        temp_dir = Path(tempfile.mkdtemp())
        try:
            key_path = temp_dir / "id_ed25519"
            
            cmd = [
                "ssh-keygen",
                "-t", "ed25519",
                "-N", "",
                "-C", f"{username}@systemhelm",
                "-f", str(key_path)
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode != 0:
                return {"status": "error", "message": f"ssh-keygen failed: {result.stderr}"}
                
            with open(key_path, "r", encoding="utf-8") as f:
                private_key = f.read()
                
            with open(f"{key_path}.pub", "r", encoding="utf-8") as f:
                public_key = f.read().strip()
                
            home_dir = Path(pwd.getpwnam(username).pw_dir)
            ssh_dir = home_dir / ".ssh"
            auth_keys = ssh_dir / "authorized_keys"
            
            if not ssh_dir.exists():
                ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                ssh_dir.chmod(0o700)
                
            with open(auth_keys, "a", encoding="utf-8") as f:
                f.write(f"{public_key}\n")
                
            auth_keys.chmod(0o600)
            
            return {
                "status": "ok", 
                "private_key": private_key,
                "message": "Key pair generated and authorized successfully"
            }
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
    return _run_as_user(username, _generate)
