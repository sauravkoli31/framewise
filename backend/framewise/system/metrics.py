"""Best-effort live hardware metrics for the System/Hardware panel.

Everything here degrades gracefully: a metric that isn't obtainable on the
current host/privileges is simply omitted (the UI shows only what's available).
No metric requires elevated privileges:

- CPU load / RAM / load-average  -> psutil (cross-platform).
- Apple GPU utilization + memory -> `ioreg` PerformanceStatistics (macOS, no sudo).
- NVIDIA GPU util / mem / temp    -> `nvidia-smi` (when present).

Temperature on Apple Silicon needs root (`powermetrics`) and is intentionally
NOT collected here, so this module never needs elevated privileges.
"""
import platform
import re
import shutil
import subprocess


def _system_metrics() -> dict:
    """CPU utilization, core count, RAM, and load average via psutil."""
    try:
        import psutil
    except Exception:
        return {}
    out: dict = {}
    try:
        out["cpu_percent"] = psutil.cpu_percent(interval=0.1)
        out["cpu_count"] = psutil.cpu_count(logical=True)
    except Exception:
        pass
    try:
        vm = psutil.virtual_memory()
        out["ram_used_bytes"] = int(vm.used)
        out["ram_total_bytes"] = int(vm.total)
        out["ram_percent"] = float(vm.percent)
    except Exception:
        pass
    try:
        out["load_avg"] = [round(x, 2) for x in psutil.getloadavg()]
    except (AttributeError, OSError):
        pass
    return out


def _apple_gpu() -> dict | None:
    """Apple Silicon GPU utilization + memory via ioreg (no sudo). Returns None
    off macOS or if the IOAccelerator stats can't be read/parsed."""
    if platform.system() != "Darwin":
        return None
    try:
        proc = subprocess.run(
            ["ioreg", "-r", "-d", "1", "-c", "IOAccelerator"],
            capture_output=True, text=True, timeout=3,
        )
    except Exception:
        return None
    text = proc.stdout
    util = re.search(r'"Device Utilization %"=(\d+)', text)
    if util is None:
        return None
    gpu: dict = {"vendor": "apple", "utilization_percent": int(util.group(1))}
    mem = re.search(r'"In use system memory"=(\d+)', text)
    if mem is not None:
        gpu["memory_in_use_bytes"] = int(mem.group(1))
    return gpu


def _nvidia_gpu() -> dict | None:
    """NVIDIA GPU util / memory / temperature via nvidia-smi (no sudo). Returns
    None when nvidia-smi is absent or fails."""
    if shutil.which("nvidia-smi") is None:
        return None
    try:
        proc = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
        )
        first = proc.stdout.strip().splitlines()[0]
        util, used, total, temp = (p.strip() for p in first.split(","))
        return {
            "vendor": "nvidia",
            "utilization_percent": int(util),
            "memory_used_bytes": int(used) * 1024 * 1024,
            "memory_total_bytes": int(total) * 1024 * 1024,
            "temperature_c": int(temp),
        }
    except Exception:
        return None


def hardware_metrics() -> dict:
    """Snapshot of currently-available hardware metrics. Keys present only when
    the corresponding metric could be read on this host."""
    metrics: dict = {"system": _system_metrics()}
    gpu = _nvidia_gpu() or _apple_gpu()
    if gpu is not None:
        metrics["gpu"] = gpu
    # whether a temperature reading is available without elevated privileges
    metrics["temperature_available"] = bool(gpu and gpu.get("temperature_c") is not None)
    return metrics
