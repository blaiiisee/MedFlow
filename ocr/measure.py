"""Sample whole-workstation dedicated GPU memory and physical RAM until Ctrl+C."""

import csv
import ctypes
from ctypes import wintypes
import sys
import time


class GpuMemory(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("total", "free", "used")]


class Ram(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
        (n, ctypes.c_ulonglong) for n in
        ("total", "available", "pagefile", "free_pagefile", "virtual", "free_virtual", "extended")]


def sample():
    nvml = ctypes.CDLL("nvml.dll")
    handle = ctypes.c_void_p()
    if nvml.nvmlInit_v2() or nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
        raise RuntimeError("NVML device 0 unavailable")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["unix_s", "gpu_used_mib", "ram_used_mib"])
    gpu, ram = GpuMemory(), Ram()
    ram.length = ctypes.sizeof(ram)
    try:
        while True:
            if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(gpu)):
                raise RuntimeError("NVML memory query failed")
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ram)):
                raise ctypes.WinError()
            writer.writerow([round(time.time(), 3), gpu.used // 2**20,
                             (ram.total - ram.available) // 2**20])
            sys.stdout.flush()
            time.sleep(.2)
    finally:
        nvml.nvmlShutdown()


if __name__ == "__main__":
    sample()
