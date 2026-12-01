import subprocess
import json
import re
from backend.app.schemas import ContainerInfo, ContainerStats, ContainerInspect, ImageInfo, NetworkInfo, VolumeInfo
from backend.app.services import job_supervisor
from backend.app.services.observability import emit_event, metrics

_DOCKER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._\-/:@]*$")


def _validate_docker_name(name: str) -> bool:
    return bool(_DOCKER_NAME_RE.match(name)) and len(name) < 256


def list_containers() -> list[ContainerInfo]:
    result = subprocess.run(
        ["docker", "ps", "-a", "--format", "{{json .}}"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    containers = []
    for line in result.stdout.strip().splitlines():
        try:
            data = json.loads(line)
            containers.append(ContainerInfo(
                id=data.get("ID", "")[:12],
                name=data.get("Names", ""),
                image=data.get("Image", ""),
                state=data.get("State", ""),
                status=data.get("Status", ""),
                created=data.get("CreatedSince", ""),
                ports=data.get("Ports", "")
            ))
        except json.JSONDecodeError:
            continue
    return containers


_CONTAINER_ACTIONS = {"start", "stop", "restart", "pause", "unpause"}


def control_container(name: str, action: str) -> dict:
    if action not in _CONTAINER_ACTIONS:
        return {"status": "error", "message": f"Invalid container action: {action}"}
    if not _validate_docker_name(name):
        return {"status": "error", "message": f"Invalid container name: {name}"}
    result = subprocess.run(
        ["docker", action, name],
        capture_output=True, text=True, timeout=30
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip()}
    return {"status": "ok", "message": f"Container '{name}' {action}ed"}


def get_container_logs_stream(container_name: str, lines: int = 100):
    if not _validate_docker_name(container_name):
        def error_stream():
            yield f"data: {json.dumps({'line': f'Invalid container name: {container_name}', 'error': True})}\n\n"
        return error_stream()
    def event_stream():
        proc = subprocess.Popen(
            ["docker", "logs", "--tail", str(lines), "-f", container_name],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        try:
            while True:
                line = proc.stdout.readline()
                if not line:
                    break
                yield f"data: {json.dumps({'line': line.rstrip()})}\n\n"
        except GeneratorExit:
            # Client disconnected while the generator was suspended on yield:
            # terminate the Popen and re-raise so the generator actually closes
            # (a bare return here would leave `yield from` in the API wrapper
            # unable to finish the close handshake).
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            raise
        finally:
            # Normal EOF path (readline returned "") also terminates the
            # follow-mode Popen; terminate() is idempotent if already dead.
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    return event_stream()


def get_container_stats() -> list[ContainerStats]:
    result = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    stats = []
    for line in result.stdout.strip().splitlines():
        try:
            data = json.loads(line)
            stats.append(ContainerStats(
                id=data.get("ID", "")[:12],
                name=data.get("Name", ""),
                cpu_percent=data.get("CPUPerc", ""),
                memory_usage=data.get("MemUsage", ""),
                memory_percent=data.get("MemPerc", ""),
                net_io=data.get("NetIO", ""),
                block_io=data.get("BlockIO", ""),
                pids=data.get("PIDs", "")
            ))
        except json.JSONDecodeError:
            continue
    return stats


def get_container_inspect(name: str) -> ContainerInspect | None:
    if not _validate_docker_name(name):
        return None
    result = subprocess.run(
        ["docker", "inspect", name],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return None
    data = json.loads(result.stdout)
    if not data:
        return None
    info = data[0]
    return ContainerInspect(
        id=info.get("Id", "")[:12],
        name=info.get("Name", "").lstrip("/"),
        image=info.get("Config", {}).get("Image", ""),
        state=info.get("State", {}),
        config=info.get("Config", {}),
        network_settings=info.get("NetworkSettings", {}),
        mounts=info.get("Mounts", [])
    )


def list_images() -> list[ImageInfo]:
    result = subprocess.run(
        ["docker", "images", "--format", "{{json .}}"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    images = []
    for line in result.stdout.strip().splitlines():
        try:
            data = json.loads(line)
            images.append(ImageInfo(
                id=data.get("ID", "")[7:19] if data.get("ID", "").startswith("sha256:") else data.get("ID", "")[:12],
                repository=data.get("Repository", ""),
                tag=data.get("Tag", ""),
                size=data.get("Size", ""),
                created=data.get("CreatedSince", "")
            ))
        except json.JSONDecodeError:
            continue
    return images


def pull_image(image: str, tag: str = "latest") -> dict:
    if not _validate_docker_name(image) or not _validate_docker_name(tag):
        return {"status": "error", "message": "Invalid image or tag name"}
    ref = f"{image}:{tag}"
    job_id = job_supervisor.start_job("docker_pull", detail=ref)
    try:
        result = subprocess.run(
            ["docker", "pull", ref],
            capture_output=True, text=True, timeout=300
        )
    except subprocess.TimeoutExpired:
        job_supervisor.finish_job(job_id, status="timeout", detail=f"docker pull {ref} timed out after 300s")
        return {"status": "error", "message": f"Pulling '{ref}' timed out after 300s"}
    if result.returncode != 0:
        err = result.stderr.strip() or f"docker pull {ref} failed"
        job_supervisor.finish_job(job_id, status="failed", detail=err)
        return {"status": "error", "message": err}
    job_supervisor.finish_job(job_id, status="ok", detail=ref)
    return {"status": "ok", "message": f"Image '{ref}' pulled"}


def remove_image(name: str) -> dict:
    if not _validate_docker_name(name):
        return {"status": "error", "message": "Invalid image name"}
    try:
        result = subprocess.run(
            ["docker", "rmi", name],
            capture_output=True, text=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        metrics.record_subprocess_timeout("docker_rmi")
        emit_event("subprocess_timeout", level="ERROR", subsystem="docker_rmi", target=name)
        return {"status": "error", "message": f"Removing image '{name}' timed out after 60s"}
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip()}
    return {"status": "ok", "message": f"Image '{name}' removed"}


def list_networks() -> list[NetworkInfo]:
    result = subprocess.run(
        ["docker", "network", "ls", "--format", "{{json .}}"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    networks = []
    for line in result.stdout.strip().splitlines():
        try:
            data = json.loads(line)
            networks.append(NetworkInfo(
                id=data.get("ID", "")[:12],
                name=data.get("Name", ""),
                driver=data.get("Driver", ""),
                scope=data.get("Scope", ""),
                internal=data.get("Internal", "") == "true"
            ))
        except json.JSONDecodeError:
            continue
    return networks


def list_volumes() -> list[VolumeInfo]:
    result = subprocess.run(
        ["docker", "volume", "ls", "--format", "{{json .}}"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    volumes = []
    for line in result.stdout.strip().splitlines():
        try:
            data = json.loads(line)
            volumes.append(VolumeInfo(
                name=data.get("Name", ""),
                driver=data.get("Driver", ""),
                mountpoint=data.get("Mountpoint", ""),
                scope=data.get("Scope", "")
            ))
        except json.JSONDecodeError:
            continue
    return volumes
