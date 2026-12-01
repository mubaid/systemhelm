import os
import glob
import re
import psutil
from backend.app.schemas import MountInfo, UsbDeviceInfo, StorageInfo


_SKIP_FSTYPES = {"tmpfs", "devtmpfs", "devpts", "sysfs", "proc", "squashfs", "overlay", "cgroup", "cgroup2", "pstore", "debugfs", "tracefs", "hugetlbfs", "mqueue", "fusectl", "securityfs", "bpf", "ramfs"}
_SKIP_MOUNTPOINTS = {"/", "/boot", "/boot/firmware", "/boot/efi"}


def _is_usb_device(device: str) -> bool:
    dev_name = os.path.basename(device)
    try:
        dev_path = f"/sys/class/block/{dev_name}"
        if os.path.islink(dev_path):
            real = os.readlink(dev_path)
            if "usb" in real.lower():
                return True
    except (OSError, FileNotFoundError):
        pass
    return False


def _get_mount_usage(mountpoint: str) -> tuple[int, int, int, float]:
    try:
        usage = psutil.disk_usage(mountpoint)
        return usage.total, usage.used, usage.free, usage.percent
    except (PermissionError, OSError):
        return 0, 0, 0, 0.0


def get_storage_info() -> StorageInfo:
    mounts = []
    seen_devices = set()
    for partition in psutil.disk_partitions(all=False):
        if partition.fstype in _SKIP_FSTYPES:
            continue
        if partition.mountpoint in _SKIP_MOUNTPOINTS:
            continue
        if partition.device in seen_devices:
            continue
        seen_devices.add(partition.device)
        total, used, free, percent = _get_mount_usage(partition.mountpoint)
        opts = partition.opts
        is_usb = _is_usb_device(partition.device)
        mounts.append(MountInfo(
            device=partition.device,
            mountpoint=partition.mountpoint,
            fstype=partition.fstype,
            opts=opts,
            total=total,
            used=used,
            free=free,
            percent=round(percent, 1),
            is_usb=is_usb,
        ))
    usb_devices = _get_usb_devices()
    return StorageInfo(mounts=mounts, usb_devices=usb_devices)


def _get_usb_devices() -> list[UsbDeviceInfo]:
    devices = []
    try:
        result = __import__("subprocess").run(["lsusb"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                parts = line.split(":", 2)
                if len(parts) >= 3:
                    bus_dev = parts[0].strip()
                    vendor_dev = parts[1].strip()
                    desc = parts[2].strip()
                    vendor = ""
                    product = desc
                    if " " in desc:
                        vendor = desc.split()[0]
                        product = " ".join(desc.split()[1:])
                    serial = _get_usb_serial(bus_dev, vendor_dev)
                    devices.append(UsbDeviceInfo(name=f"{vendor} {product}".strip(), vendor=vendor, product=product, serial=serial))
    except (FileNotFoundError, OSError):
        pass
    return devices


_LSUSB_BUS_DEV_RE = re.compile(r"Bus\s+(\d+)\s+Device\s+(\d+)", re.IGNORECASE)


def _get_usb_serial(bus_dev: str, vendor_dev: str) -> str:
    """Return the serial of the USB device named by an lsusb bus/device string.

    The bus/device numbers (e.g. "Bus 001 Device 002") are matched against
    each candidate's sysfs `busnum`/`devnum` files, and the `serial` file is
    read only from the matching device directory. Returns "" when nothing
    matches. (Previously this returned the first readable serial regardless
    of device — every USB entry reported the same serial.)
    """
    match = _LSUSB_BUS_DEV_RE.search(bus_dev or "")
    if not match:
        return ""
    try:
        want = (int(match.group(1)), int(match.group(2)))
    except ValueError:
        return ""
    try:
        serial_paths = glob.glob("/sys/bus/usb/devices/*/serial")
    except (OSError, FileNotFoundError):
        return ""
    for serial_path in serial_paths:
        dev_dir = os.path.dirname(serial_path)
        try:
            with open(os.path.join(dev_dir, "busnum")) as f:
                busnum = int(f.read().strip())
            with open(os.path.join(dev_dir, "devnum")) as f:
                devnum = int(f.read().strip())
        except (OSError, ValueError, FileNotFoundError):
            continue
        if (busnum, devnum) != want:
            continue
        try:
            with open(serial_path) as f:
                return f.read().strip()
        except (OSError, FileNotFoundError):
            return ""
    return ""
