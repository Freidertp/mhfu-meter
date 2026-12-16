from __future__ import annotations

import os
import struct
import sys

from . import addrs


def _find_pids():
    pids = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return pids
    for e in entries:
        if not e.isdigit():
            continue
        try:
            with open(f"/proc/{e}/comm") as f:
                if "PPSSPP" in f.read():
                    pids.append(int(e))
        except OSError:
            pass
    return pids


def _find_ram_fds(pid):
    out = []
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return out
    for n in fds:
        try:
            tgt = os.readlink(f"/proc/{pid}/fd/{n}")
        except OSError:
            continue
        if "ppsspp_" in tgt and ".ram" in tgt:
            out.append((int(n), tgt))
    return out


def same_file(path, fd):
    try:
        a, b = os.stat(path), os.fstat(fd)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _ram_offset(pid, target):
    name = target.replace(" (deleted)", "")
    try:
        with open(f"/proc/{pid}/maps") as f:
            for line in f:
                parts = line.split(None, 5)
                if len(parts) < 6 or name not in parts[5]:
                    continue
                a, b = (int(x, 16) for x in parts[0].split("-"))
                if b - a >= addrs.RAM_MIN_MAP_SIZE:
                    return int(parts[2], 16)
    except (OSError, ValueError):
        pass
    return addrs.RAM_FILE_OFFSET_FALLBACK


class MemoryBase:
    def u32(self, addr):
        b = self.read(addr, 4)
        return struct.unpack("<I", b)[0] if b else None

    def u8(self, addr):
        b = self.read(addr, 1)
        return b[0] if b else None

    def check_game(self) -> str:
        b = self.read(addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        if b is None:
            return "no_game"
        if b == addrs.GAME_ID:
            return "ok"
        return "no_game" if not any(b) else "unsupported"


class PSPMemory(MemoryBase):
    def __init__(self):
        self.pid = None
        self.fd = None
        self.ram_off = addrs.RAM_FILE_OFFSET_FALLBACK

    def attach(self) -> str:
        self.close()
        pids = _find_pids()
        if not pids:
            return "no_emulator"
        for pid in pids:
            found = _find_ram_fds(pid)
            if not found:
                continue
            n, target = found[0]
            try:
                fd = os.open(f"/proc/{pid}/fd/{n}", os.O_RDONLY)
            except OSError:
                continue
            self.pid, self.fd = pid, fd
            self.ram_off = _ram_offset(pid, target)
            return self.check_game()
        return "no_game"

    def alive(self) -> bool:
        if self.pid is None:
            return False
        try:
            with open(f"/proc/{self.pid}/comm") as f:
                if "PPSSPP" not in f.read():
                    return False
        except OSError:
            return False
        return any(same_file(f"/proc/{self.pid}/fd/{n}", self.fd) for n, _ in _find_ram_fds(self.pid))

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = self.pid = None

    def read(self, addr, n):
        if self.fd is None or n <= 0:
            return None
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        if off < 0:
            return None
        try:
            b = os.pread(self.fd, n, self.ram_off + off)
        except OSError:
            return None
        return b if len(b) == n else None


LinuxShmMemory = PSPMemory


def make_memory(platform=None):
    if (platform or sys.platform).startswith("win"):
        from .mem_win import WindowsMemory

        return WindowsMemory()
    return PSPMemory()
