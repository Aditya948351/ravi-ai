"""Windows desktop automation, app/profile launcher, and live RTX 4050 telemetry."""

from __future__ import annotations

import shutil
import socket
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["chrome.exe"],
    "vscode": ["code"],
    "code": ["code"],
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "powershell": ["powershell.exe"],
}


def check_internet_online(timeout: float = 1.2) -> bool:
    """Fast TCP check to detect live internet connectivity."""
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _query_nvidia_gpu() -> dict[str, Any]:
    if not shutil.which("nvidia-smi"):
        return {}
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 5:
                return {
                    "gpu_name": parts[0],
                    "gpu_util": int(parts[1]),
                    "gpu_vram_used_mb": int(parts[2]),
                    "gpu_vram_total_mb": int(parts[3]),
                    "gpu_temp_c": int(parts[4]),
                }
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass
    return {}


def get_system_telemetry() -> dict[str, Any]:
    """Collect live CPU, RAM, Battery, RTX 4050 GPU, and Network telemetry."""
    stats: dict[str, Any] = {
        "cpu_percent": 0.0,
        "ram_percent": 0.0,
        "ram_used_gb": 0.0,
        "ram_total_gb": 0.0,
        "battery_percent": None,
        "battery_plugged": None,
        "net_online": check_internet_online(),
        "gpu_name": "N/A",
        "gpu_util": 0,
        "gpu_vram_used_mb": 0,
        "gpu_vram_total_mb": 0,
        "gpu_temp_c": 0,
    }
    try:
        import psutil

        vm = psutil.virtual_memory()
        stats["cpu_percent"] = psutil.cpu_percent(interval=None)
        stats["ram_percent"] = vm.percent
        stats["ram_used_gb"] = round(vm.used / (1024**3), 1)
        stats["ram_total_gb"] = round(vm.total / (1024**3), 1)
        bat = psutil.sensors_battery()
        if bat is not None:
            stats["battery_percent"] = round(bat.percent)
            stats["battery_plugged"] = bool(bat.power_plugged)
    except ImportError:
        pass

    stats.update(_query_nvidia_gpu())
    return stats


def open_application(target: str, profile: str = "") -> str:
    """Open a Windows app (supports Chrome profile/account), file, or URL."""
    clean = target.strip()
    if not clean:
        return "Error: target cannot be empty."

    if clean.startswith(("http://", "https://")):
        if profile.strip():
            chrome = shutil.which("chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if Path(chrome).is_file() or shutil.which("chrome"):
                subprocess.Popen([chrome, f"--profile-directory={profile.strip()}", clean])
                return f"Opened {clean} in Chrome profile '{profile.strip()}'."
        webbrowser.open(clean)
        return f"Opened URL: {clean}"

    lower = clean.lower()
    if lower == "chrome" and profile.strip():
        chrome = shutil.which("chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        subprocess.Popen([chrome, f"--profile-directory={profile.strip()}"])
        return f"Opened Chrome with profile '{profile.strip()}'."

    candidates = APP_ALIASES.get(lower, [clean])
    for exe in candidates:
        resolved = shutil.which(exe) or exe
        try:
            subprocess.Popen([resolved], shell=False)
            return f"Launched {clean}."
        except OSError:
            continue

    subprocess.Popen(["cmd", "/c", "start", "", clean], shell=False)
    return f"Requested Windows to open '{clean}'."


def control_volume(action: str) -> str:
    """Adjust Windows system volume ('up', 'down', or 'mute')."""
    key_map = {"up": 175, "down": 174, "mute": 173}
    code = key_map.get(action.strip().lower())
    if code is None:
        return "Invalid volume action. Use 'up', 'down', or 'mute'."
    ps = f"(New-Object -ComObject WScript.Shell).SendKeys([char]{code})"
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False, timeout=5)
    return f"Volume {action.lower()} executed."


def take_screenshot(save_dir: Path | None = None) -> str:
    """Capture the primary screen to a PNG file and return the saved path."""
    out_dir = save_dir or (Path.home() / "Pictures" / "RAVI_Screenshots")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"ravi_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
        f"$bmp.Save('{out_file}'); $g.Dispose(); $bmp.Dispose()"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if res.returncode == 0 and out_file.is_file():
        return f"Screenshot saved to {out_file}"
    return f"Screenshot failed: {res.stderr.strip()}"


def run_powershell(command: str, cwd: Path | None = None) -> str:
    """Run a PowerShell command and return exit code + output."""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        cwd=str(cwd) if cwd else None,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    out = res.stdout.strip()
    err = res.stderr.strip()
    parts = [f"exit_code={res.returncode}"]
    if out:
        parts.append(out[:2500])
    if err:
        parts.append(f"stderr: {err[:1500]}")
    return "\n".join(parts)


def speak_text(text: str) -> None:
    """Speak text asynchronously using Windows SpeechSynthesizer."""
    clean = text.replace('"', " ").replace("'", " ").replace("\n", " ")[:400].strip()
    if not clean:
        return
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{clean}')"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", ps],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
