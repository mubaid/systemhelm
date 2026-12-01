import subprocess
import os
import re
import time
from backend.app.schemas import SecurityScanReport, SecurityIssue
from backend.app.services.apt import check_updates
from backend.app.services.firewall import get_ufw_status


def _is_lynis_available() -> bool:
    try:
        result = subprocess.run(
            ["which", "lynis"], capture_output=True, text=True, timeout=5
        )
        return result.returncode == 0
    except Exception:
        return False


def _run_lynis_scan() -> list[SecurityIssue]:
    issues = []
    report_path = "/var/log/lynis-report.dat"

    # Only run lynis if no recent report exists (within last 6 hours)
    should_run = not os.path.exists(report_path) or (
        (os.path.getmtime(report_path) + 21600) < time.time()
    )

    if should_run:
        try:
            subprocess.run(
                ["lynis", "audit", "system", "--quick", "--cronjob"],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception:
            pass  # Continue to parse existing report if run fails

    if not os.path.exists(report_path):
        return issues

    with open(report_path, "r") as f:
        report_content = f.read()

    for match in re.finditer(r'warning\[\]=([^|]+)\|([^|]*)\|([^|]*)\|([^|]*)\|', report_content):
        test_id = match.group(1).strip()
        message = match.group(2).strip()
        details = match.group(3).strip()
        solution = match.group(4).strip()

        # Use message as the main content (it contains the issue description)
        # details and solution are often "-" placeholders
        content = message
        if details and details != "-":
            content = f"{message}. {details}"
        if solution and solution != "-":
            content = f"{content}. {solution}"

        severity = "medium"
        if any(kw in test_id.lower() for kw in ["auth", "ssh", "firewall", "priv"]):
            severity = "high"

        issues.append(
            SecurityIssue(
                id=f"lynis_{test_id}",
                type="Lynis",
                severity=severity,
                description=message or test_id,
                details=content,
            )
        )

    for match in re.finditer(r'suggestion\[\]=([^|]+)\|([^|]*)\|([^|]*)\|([^|]*)\|', report_content):
        test_id = match.group(1).strip()
        message = match.group(2).strip()
        details = match.group(3).strip()
        solution = match.group(4).strip()

        # Build content from available fields (ignore "-" placeholders)
        content = message
        if details and details != "-":
            content = f"{content}. {details}"
        if solution and solution != "-":
            content = f"{content}. {solution}"

        issues.append(
            SecurityIssue(
                id=f"lynis_suggestion_{test_id}",
                type="Lynis",
                severity="low",
                description=message or test_id,
                details=content,
            )
        )

    return issues


def run_security_scan() -> SecurityScanReport:
    issues = []

    if _is_lynis_available():
        lynis_issues = _run_lynis_scan()
        issues.extend(lynis_issues)

    # Check 1: Root password status
    try:
        passwd_out = subprocess.run(
            ["passwd", "-S", "root"], capture_output=True, text=True, timeout=5
        )
        if passwd_out.returncode == 0:
            if " L " not in passwd_out.stdout and " LK " not in passwd_out.stdout:
                issues.append(
                    SecurityIssue(
                        id="root_password_not_locked",
                        type="Authentication",
                        severity="medium",
                        description="Root account is not locked",
                        details="It is recommended to lock the root account and use sudo for administrative tasks.",
                    )
                )
    except Exception:
        pass

    # Check 2: SSH Root Login
    try:
        if os.path.exists("/etc/ssh/sshd_config"):
            with open("/etc/ssh/sshd_config", "r") as f:
                sshd_config = f.read()
            for line in sshd_config.split("\n"):
                line = line.strip()
                if line.startswith("PermitRootLogin") and "yes" in line.lower():
                    issues.append(
                        SecurityIssue(
                            id="ssh_root_login_enabled",
                            type="SSH",
                            severity="high",
                            description="SSH Root Login is enabled",
                            details="PermitRootLogin is set to yes in /etc/ssh/sshd_config. This is a security risk.",
                        )
                    )
    except Exception:
        pass

    # Check 3: Firewall status
    try:
        fw_status = get_ufw_status()
        if not fw_status.enabled:
            issues.append(
                SecurityIssue(
                    id="firewall_disabled",
                    type="Network",
                    severity="high",
                    description="UFW Firewall is disabled",
                    details="It is highly recommended to enable the firewall to restrict incoming traffic.",
                )
            )
    except Exception:
        pass

    # Check 4: Open Ports (Listening on 0.0.0.0 or ::)
    try:
        ss_out = subprocess.run(
            ["ss", "-tunlp"], capture_output=True, text=True, timeout=10
        )
        if ss_out.returncode == 0:
            open_ports = []
            for line in ss_out.stdout.split("\n")[1:]:
                if not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 5:
                    local_addr = parts[4]
                    if (
                        local_addr.startswith("0.0.0.0:")
                        or local_addr.startswith("[::]:")
                        or local_addr.startswith("*")
                    ):
                        port = local_addr.split(":")[-1]
                        open_ports.append(port)
            if open_ports:
                unique_ports = sorted(list(set(open_ports)))
                issues.append(
                    SecurityIssue(
                        id="open_public_ports",
                        type="Network",
                        severity="info",
                        description=f"Found {len(unique_ports)} publicly accessible listening ports",
                        details=f"Ports: {', '.join(unique_ports)}. Ensure these services are intended to be public and are secured.",
                    )
                )
    except Exception:
        pass

    # Check 5: Pending Updates
    try:
        updates = check_updates()
        if updates.update_available > 0:
            issues.append(
                SecurityIssue(
                    id="pending_updates",
                    type="System",
                    severity="medium" if updates.update_available < 20 else "high",
                    description=f"{updates.update_available} system updates available",
                    details="Running outdated software can expose the system to known vulnerabilities.",
                )
            )
    except Exception:
        pass

    # Check 6: Password Authentication in SSH
    try:
        if os.path.exists("/etc/ssh/sshd_config"):
            with open("/etc/ssh/sshd_config", "r") as f:
                sshd_config = f.read()
            password_auth_enabled = True
            for line in sshd_config.split("\n"):
                line = line.strip()
                if line.startswith("PasswordAuthentication"):
                    if "no" in line.lower():
                        password_auth_enabled = False
            if password_auth_enabled:
                 issues.append(
                    SecurityIssue(
                        id="ssh_password_auth_enabled",
                        type="SSH",
                        severity="medium",
                        description="SSH Password Authentication is enabled",
                        details="Consider disabling password authentication and using SSH keys instead for better security.",
                    )
                )
    except Exception:
        pass

    # Check 7: Sudo without password
    try:
        if os.path.exists("/etc/sudoers"):
            sudoers_out = subprocess.run(
                ["bash", "-c", "grep -r NOPASSWD /etc/sudoers /etc/sudoers.d/"], 
                capture_output=True, text=True, timeout=5
            )
            if sudoers_out.returncode == 0 and sudoers_out.stdout.strip():
                issues.append(
                    SecurityIssue(
                        id="sudo_nopasswd",
                        type="Authentication",
                        severity="low",
                        description="NOPASSWD directive found in sudoers",
                        details="Some users can execute commands as root without a password. Review sudoers configuration.",
                    )
                )
    except Exception:
        pass


    # Summarize
    severity_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    for issue in issues:
        severity_counts[issue.severity] += 1

    if severity_counts["critical"] > 0 or severity_counts["high"] > 0:
        status = "fail"
    elif severity_counts["medium"] > 0:
        status = "warning"
    else:
        status = "pass"

    summary = {
        "total_issues": len(issues),
        "severity_counts": severity_counts,
        "status": status,
    }

    return SecurityScanReport(issues=issues, summary=summary)
