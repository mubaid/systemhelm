from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse, PlainTextResponse
from backend.app.schemas import WGPeerCreate, WGPeerToggle
from backend.app.services.wireguard import (
    get_server_config, get_peers, get_peer_runtime_info, add_peer,
    remove_peer, toggle_peer, generate_qr_code, generate_client_config,
    get_interface_address, get_listen_port, get_dns_from_client_config,
    get_endpoint, control_service, _parse_wg_conf, WG_CONF,
    _detect_lan_subnets
)
from backend.app.dependencies import requires_admin
import subprocess
import os

router = APIRouter(prefix="/api/wireguard", tags=["wireguard"])


@router.get("/status")
def get_wg_status(_admin: str = Depends(requires_admin)):
    service = subprocess.run(
        ["systemctl", "is-active", "wg-quick@wg0"],
        capture_output=True, text=True, timeout=5
    )
    is_active = service.stdout.strip() == "active"
    address = get_interface_address()
    port = get_listen_port()
    dns = get_dns_from_client_config()
    endpoint = get_endpoint()
    server_config = get_server_config()
    runtime_info = get_peer_runtime_info()
    runtime_map = {p["public_key"]: p for p in runtime_info}
    peers = []
    for p in server_config.peers:
        rinfo = runtime_map.get(p.get("public_key", ""), {})
        merged = {**p}
        merged["connected"] = rinfo.get("connected", False)
        if rinfo.get("latest_handshake") and rinfo["latest_handshake"] != "0":
            merged["latest_handshake"] = rinfo["latest_handshake"]
        if rinfo.get("transfer_rx"):
            merged["transfer_rx"] = rinfo["transfer_rx"]
        if rinfo.get("transfer_tx"):
            merged["transfer_tx"] = rinfo["transfer_tx"]
        if rinfo.get("endpoint") and rinfo["endpoint"] != "(none)":
            merged["endpoint"] = rinfo["endpoint"]
        if rinfo.get("persistent_keepalive") and rinfo["persistent_keepalive"] != "0":
            merged["persistent_keepalive"] = rinfo["persistent_keepalive"]
        peers.append(merged)
    return {
        "active": is_active,
        "address": address,
        "port": port,
        "dns": dns,
        "endpoint": endpoint,
        "public_key": server_config.public_key,
        "peers": peers,
    }


@router.post("/service/control")
def service_control(action: str = Query(...), _admin: str = Depends(requires_admin)):
    result = control_service(action)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/peers")
def list_peers(_admin: str = Depends(requires_admin)):
    return get_peers()


@router.post("/peers")
def create_peer(body: WGPeerCreate, _admin: str = Depends(requires_admin)):
    result = add_peer(
        name=body.name,
        allowed_ips=body.allowed_ips,
        endpoint=body.endpoint,
        persistent_keepalive=body.persistent_keepalive,
        generate_keys=body.generate_keypair,
        private_key=body.private_key,
        public_key=body.public_key,
        dns=body.dns,
        client_endpoint=body.client_endpoint,
    )
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/peers")
def delete_peer(key: str = Query(...), _admin: str = Depends(requires_admin)):
    result = remove_peer(key)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/peers/toggle")
def toggle_peer_endpoint(body: WGPeerToggle, _admin: str = Depends(requires_admin)):
    result = toggle_peer(body.public_key, body.enabled)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/peers/config")
def peer_config(key: str = Query(...), _admin: str = Depends(requires_admin)):
    keys_dir = "/etc/wireguard"
    private_key = ""
    for fname in os.listdir(keys_dir):
        if fname.endswith("_private.key"):
            fpath = os.path.join(keys_dir, fname)
            with open(fpath) as f:
                key_file = f.read().strip()
            pub_result = subprocess.run(["wg", "pubkey"], input=key_file, capture_output=True, text=True, timeout=5)
            if pub_result.stdout.strip() == key:
                private_key = key_file
                break
    if not private_key:
        raise HTTPException(status_code=404, detail="Private key not found for peer")
    sections = _parse_wg_conf(WG_CONF)
    peer_section = None
    for section_name, section_data in sections.items():
        if section_name.startswith("Peer") and section_data.get("PublicKey") == key:
            peer_section = section_name
            break
    if not peer_section:
        raise HTTPException(status_code=404, detail="Peer not found")
    server_pubkey = subprocess.run(["wg", "show", "wg0", "public-key"], capture_output=True, text=True, timeout=5).stdout.strip()
    endpoint = get_endpoint()
    address = sections[peer_section].get("AllowedIPs", "")
    dns = get_dns_from_client_config()
    server_address = sections.get("Interface", {}).get("Address", "")
    server_subnet = server_address.rsplit(".", 1)[0] + ".0/24" if "/" in server_address else "10.9.0.0/24"
    lan_subnets = _detect_lan_subnets()
    routed_parts = [server_subnet] + [s for s in lan_subnets if s != server_subnet]
    config = generate_client_config(
        private_key=private_key,
        address=address,
        server_public_key=server_pubkey,
        endpoint=endpoint,
        dns=dns,
        allowed_ips=",".join(routed_parts),
    )
    return PlainTextResponse(content=config, media_type="text/plain")


@router.get("/peers/qr")
def peer_qr(key: str = Query(...), _admin: str = Depends(requires_admin)):
    keys_dir = "/etc/wireguard"
    private_key = ""
    for fname in os.listdir(keys_dir):
        if fname.endswith("_private.key"):
            fpath = os.path.join(keys_dir, fname)
            with open(fpath) as f:
                key_file = f.read().strip()
            pub_result = subprocess.run(["wg", "pubkey"], input=key_file, capture_output=True, text=True, timeout=5)
            if pub_result.stdout.strip() == key:
                private_key = key_file
                break
    if not private_key:
        raise HTTPException(status_code=404, detail="Private key not found for peer")
    sections = _parse_wg_conf(WG_CONF)
    peer_section = None
    for section_name, section_data in sections.items():
        if section_name.startswith("Peer") and section_data.get("PublicKey") == key:
            peer_section = section_name
            break
    if not peer_section:
        raise HTTPException(status_code=404, detail="Peer not found")
    server_pubkey = subprocess.run(["wg", "show", "wg0", "public-key"], capture_output=True, text=True, timeout=5).stdout.strip()
    endpoint = get_endpoint()
    address = sections[peer_section].get("AllowedIPs", "")
    dns = get_dns_from_client_config()
    server_address = sections.get("Interface", {}).get("Address", "")
    server_subnet = server_address.rsplit(".", 1)[0] + ".0/24" if "/" in server_address else "10.9.0.0/24"
    lan_subnets = _detect_lan_subnets()
    routed_parts = [server_subnet] + [s for s in lan_subnets if s != server_subnet]
    config = generate_client_config(
        private_key=private_key,
        address=address,
        server_public_key=server_pubkey,
        endpoint=endpoint,
        dns=dns,
        allowed_ips=",".join(routed_parts),
    )
    qr_data = generate_qr_code(config)
    is_png = qr_data[:4] == b"\x89PNG"
    return StreamingResponse(iter([qr_data]), media_type="image/png" if is_png else "text/plain")
