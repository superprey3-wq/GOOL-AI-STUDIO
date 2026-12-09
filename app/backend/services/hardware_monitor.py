"""Hardware detection and monitoring."""
import subprocess
import platform
from dataclasses import dataclass


@dataclass
class HardwareInfo:
    gpu_name: str = "Unknown"
    vram_total_mb: int = 0
    vram_free_mb: int = 0
    vram_tier: str = "unknown"  # low / mid / high / ultra
    cpu_cores: int = 0
    ram_total_gb: float = 0.0
    platform: str = ""
    ram_available_gb: float = 0.0

    @property
    def vram_total_gb(self) -> float:
        return self.vram_total_mb / 1024


def detect_hardware() -> HardwareInfo:
    info = HardwareInfo(platform=platform.system())
    try:
        import psutil
        info.cpu_cores = psutil.cpu_count(logical=False) or 0
        memory = psutil.virtual_memory()
        info.ram_total_gb = round(memory.total / (1024**3), 1)
        info.ram_available_gb = round(memory.available / (1024**3), 1)
    except ImportError:
        pass

    gpu = query_gpu()
    if gpu is not None:
        info.gpu_name, info.vram_total_mb, info.vram_free_mb = gpu
        vram_gb = info.vram_total_gb
        info.vram_tier = ("ultra" if vram_gb >= 24 else "high" if vram_gb >= 16
                          else "mid" if vram_gb >= 12 else "low")
    return info


def parse_gpu_memory(output: str) -> list[tuple[str, int, int]]:
    devices = []
    for line in output.splitlines():
        parts = line.rsplit(",", 2)
        if len(parts) != 3 or not parts[0].strip():
            continue
        try:
            total, free = int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if total > 0 and 0 <= free <= total:
            devices.append((parts[0].strip(), total, free))
    return devices


def query_gpu() -> tuple[str, int, int] | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            devices = parse_gpu_memory(result.stdout)
            if devices:
                return max(devices, key=lambda device: device[1])
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def get_free_vram_mb() -> int:
    gpu = query_gpu()
    return gpu[2] if gpu is not None else 0
