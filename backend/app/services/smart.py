import subprocess
import json
import os
import glob
from backend.app.schemas import SmartDeviceInfo, SmartAttribute


def _get_mmc_devices() -> list[str]:
    devices = []
    for path in glob.glob("/sys/block/*/device/type"):
        try:
            with open(path) as f:
                if f.read().strip() == "MMC":
                    dev = path.split("/")[3]
                    devices.append(f"/dev/{dev}")
        except OSError:
            pass
    return devices


def _get_mmc_lifetime(dev_path: str) -> dict:
    info = {"lifetime_typical": None, "lifetime_best": None, "pre_eol_info": None}
    try:
        result = subprocess.run(
            ["mmc", "extcsd", "read", dev_path],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return info
        for line in result.stdout.splitlines():
            line = line.strip()
            if "PRE_EOL_INFO" in line:
                parts = line.split()
                if len(parts) >= 3:
                    raw = parts[0].strip("0x")
                    val = int(raw, 16)
                    labels = {0: "Not defined", 1: "Normal", 2: "Warning (consumed 80%)", 3: "Urgent (consumed 90%)"}
                    info["pre_eol_info"] = labels.get(val, f"Unknown ({val})")
            elif "DEVICE_LIFE_TIME_EST_TYPICAL" in line:
                parts = line.split()
                if len(parts) >= 3:
                    raw = parts[0].strip("0x")
                    val = int(raw, 16)
                    labels = {0: "Not defined", 1: "0-10%", 2: "10-20%", 3: "20-30%", 4: "30-40%",
                              5: "40-50%", 6: "50-60%", 7: "60-70%", 8: "70-80%", 9: "80-90%", 10: "90-100%"}
                    info["lifetime_typical"] = labels.get(val, f"Unknown ({val})")
            elif "DEVICE_LIFE_TIME_EST_BEST" in line:
                parts = line.split()
                if len(parts) >= 3:
                    raw = parts[0].strip("0x")
                    val = int(raw, 16)
                    labels = {0: "Not defined", 1: "0-10%", 2: "10-20%", 3: "20-30%", 4: "30-40%",
                              5: "40-50%", 6: "50-60%", 7: "60-70%", 8: "70-80%", 9: "80-90%", 10: "90-100%"}
                    info["lifetime_best"] = labels.get(val, f"Unknown ({val})")
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return info


def _get_mdraid_arrays() -> list[SmartDeviceInfo]:
    results = []
    md_glob = "/sys/block/md*/md"
    for md_path in glob.glob(md_glob):
        md_name = os.path.basename(os.path.dirname(md_path))
        dev_path = f"/dev/{md_name}"
        try:
            with open(os.path.join(md_path, "array_state")) as f:
                array_state = f.read().strip()
            raid_disks = 0
            try:
                with open(os.path.join(md_path, "raid_disks")) as f:
                    raid_disks = int(f.read().strip())
            except (OSError, ValueError):
                pass
            degraded = 0
            try:
                with open(os.path.join(md_path, "degraded")) as f:
                    degraded = int(f.read().strip())
            except (OSError, ValueError):
                pass
            raid_level = ""
            try:
                with open(os.path.join(md_path, "level")) as f:
                    raid_level = f.read().strip().lstrip("raid")
            except OSError:
                pass
            sync_action = ""
            try:
                with open(os.path.join(md_path, "sync_action")) as f:
                    sync_action = f.read().strip()
            except OSError:
                pass
            sync_progress = 0.0
            try:
                sync_completed = os.path.join(md_path, "sync_completed")
                if os.path.exists(sync_completed):
                    with open(sync_completed) as f:
                        parts = f.read().strip().split(" ")
                        if len(parts) == 2:
                            done, total = parts
                            if total != "0":
                                sync_progress = round(int(done) / int(total) * 100, 1)
            except (OSError, ValueError):
                pass
            components = []
            for disk_link in glob.glob(os.path.join(md_path, "rd*")):
                try:
                    targets = os.readlink(disk_link)
                    if "../../" in targets:
                        comp = targets.split("../../")[1]
                        components.append(comp)
                except OSError:
                    pass
            capacity_bytes = 0
            try:
                size_path = f"/sys/block/{md_name}/size"
                with open(size_path) as f:
                    capacity_bytes = int(f.read().strip()) * 512
            except (OSError, ValueError):
                pass
            smart_status = "PASSED" if degraded == 0 else "DEGRADED"
            if array_state in ("inactive", "suspended"):
                smart_status = "FAILED"
            results.append(SmartDeviceInfo(
                name=dev_path,
                model=f"Linux MD RAID {raid_level}",
                serial="",
                firmware="",
                capacity_bytes=capacity_bytes,
                smart_status=smart_status,
                attributes=[],
                device_type="mdraid",
                raid_level=raid_level,
                raid_disks=raid_disks,
                degraded=degraded,
                sync_action=sync_action,
                sync_progress=sync_progress,
                array_state=array_state,
                md_components=components,
            ))
        except OSError:
            pass
    return results


def get_smart_info() -> list[SmartDeviceInfo]:
    results = []
    seen_names = set()

    devices = []
    try:
        scan_proc = subprocess.run(["smartctl", "--scan", "-j"], capture_output=True, text=True, timeout=5)
        if scan_proc.stdout.strip():
            scan_data = json.loads(scan_proc.stdout)
            devices = [d.get("name") for d in scan_data.get("devices", []) if d.get("name")]
        else:
            raise ValueError("No JSON output")
    except Exception:
        try:
            lsblk = subprocess.run(["lsblk", "-d", "-n", "-o", "NAME,TYPE"], capture_output=True, text=True, timeout=5)
            devices = [f"/dev/{line.split()[0]}" for line in lsblk.stdout.strip().splitlines() if "disk" in line]
        except Exception:
            devices = []

    for dev_name in devices:
        seen_names.add(os.path.basename(dev_name))
        dev_info = SmartDeviceInfo(
            name=dev_name,
            model="Unknown",
            serial="Unknown",
            firmware="Unknown",
            capacity_bytes=0,
            attributes=[],
            error_message=None
        )

        try:
            info_proc = subprocess.run(["sudo", "smartctl", "-a", "-j", dev_name], capture_output=True, text=True, timeout=10)
            if info_proc.stdout.strip():
                try:
                    info_data = json.loads(info_proc.stdout)
                    dev_info.model = info_data.get("model_name", "Unknown")
                    dev_info.serial = info_data.get("serial_number", "Unknown")
                    dev_info.firmware = info_data.get("firmware_version", "Unknown")
                    user_cap = info_data.get("user_capacity", {})
                    dev_info.capacity_bytes = user_cap.get("bytes", 0)
                    smart_status = info_data.get("smart_status", {})
                    if "passed" in smart_status:
                        dev_info.smart_status = "PASSED" if smart_status["passed"] else "FAILED"
                    else:
                        dev_info.smart_status = "UNKNOWN"
                    temp = info_data.get("temperature", {})
                    dev_info.temperature_c = temp.get("current")
                    poh = info_data.get("power_on_time", {})
                    dev_info.power_on_hours = poh.get("hours")
                    attrs = []
                    ata_smart = info_data.get("ata_smart_attributes", {})
                    table = ata_smart.get("table", [])
                    for row in table:
                        attrs.append(SmartAttribute(
                            id=row.get("id", 0),
                            name=row.get("name", "Unknown"),
                            value=row.get("value", 0),
                            worst=row.get("worst", 0),
                            thresh=row.get("thresh", 0),
                            raw_string=row.get("raw", {}).get("string", ""),
                            failed=row.get("when_failed", "") != ""
                        ))
                    dev_info.attributes = attrs
                    if not attrs and "nvme_smart_health_information_log" in info_data:
                        nvme = info_data["nvme_smart_health_information_log"]
                        if dev_info.temperature_c is None:
                            dev_info.temperature_c = nvme.get("temperature")
                        if dev_info.power_on_hours is None:
                            dev_info.power_on_hours = nvme.get("power_on_hours")
                        if "percentage_used" in nvme:
                            attrs.append(SmartAttribute(id=0, name="Percentage Used", value=nvme["percentage_used"], worst=0, thresh=0, raw_string=str(nvme["percentage_used"]), failed=False))
                        if "critical_warning" in nvme:
                            attrs.append(SmartAttribute(id=0, name="Critical Warning", value=nvme["critical_warning"], worst=0, thresh=0, raw_string=str(nvme["critical_warning"]), failed=nvme["critical_warning"] > 0))
                        dev_info.attributes = attrs
                        dev_info.device_type = "nvme"
                except json.JSONDecodeError:
                    dev_info.error_message = "Failed to parse SMART JSON data"
            else:
                dev_info.error_message = "No SMART data returned"
        except subprocess.TimeoutExpired:
            dev_info.error_message = "SMART query timed out"
        except FileNotFoundError:
            dev_info.error_message = "smartctl not found"

        results.append(dev_info)

    mmc_devices = _get_mmc_devices()
    for mmc_path in mmc_devices:
        dev_basename = os.path.basename(mmc_path)
        if dev_basename in seen_names:
            continue
        seen_names.add(dev_basename)
        lifetime = _get_mmc_lifetime(mmc_path)
        try:
            capacity_bytes = 0
            size_path = f"/sys/block/{dev_basename}/size"
            if os.path.exists(size_path):
                with open(size_path) as f:
                    capacity_bytes = int(f.read().strip()) * 512
        except (OSError, ValueError):
            pass
        results.append(SmartDeviceInfo(
            name=mmc_path,
            model="eMMC Device",
            serial="",
            firmware="",
            capacity_bytes=capacity_bytes,
            smart_status=lifetime["pre_eol_info"],
            temperature_c=None,
            power_on_hours=None,
            attributes=[],
            device_type="mmc",
            lifetime_typical=lifetime["lifetime_typical"],
            lifetime_best=lifetime["lifetime_best"],
            pre_eol_info=lifetime["pre_eol_info"],
        ))

    mdraid_results = _get_mdraid_arrays()
    for md in mdraid_results:
        dev_basename = os.path.basename(md.name)
        if dev_basename in seen_names:
            continue
        seen_names.add(dev_basename)
        results.append(md)

    return results
