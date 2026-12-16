from __future__ import annotations

import contextlib
import os
import struct
import sys
from typing import Protocol

from . import addrs


class MemoryBackend(Protocol):
    @property
    def fd(self) -> int | None: ...

    def attach(self) -> str: ...

    def alive(self) -> bool: ...

    def close(self) -> None: ...

    def read(self, addr: int, n: int) -> bytes | None: ...

    def u32(self, addr: int) -> int | None: ...

    def u8(self, addr: int) -> int | None: ...

    def check_game(self) -> str: ...


def _find_pids() -> list[int]:
    pids: list[int] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return pids
    for entry in entries:
        if not entry.isdigit():
            continue
        with contextlib.suppress(OSError), open(f"/proc/{entry}/comm") as f:
            if "PPSSPP" in f.read():
                pids.append(int(entry))
    return pids


def _find_ram_fds(pid: int) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return out
    for fd_name in fds:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd_name}")
        except OSError:
            continue
        if "ppsspp_" in target and ".ram" in target:
            out.append((int(fd_name), target))
    return out


def same_file(path: str, fd: int) -> bool:
    try:
        by_path, by_fd = os.stat(path), os.fstat(fd)
    except OSError:
        return False
    return (by_path.st_dev, by_path.st_ino) == (by_fd.st_dev, by_fd.st_ino)


def _ram_offset(pid: int, target: str) -> int:
    name = target.replace(" (deleted)", "")
    try:
        with open(f"/proc/{pid}/maps") as f:
            for line in f:
                parts = line.split(None, 5)
                if len(parts) < 6 or name not in parts[5]:
                    continue
                start, end = (int(x, 16) for x in parts[0].split("-"))
                if end - start >= addrs.RAM_MIN_MAP_SIZE:
                    return int(parts[2], 16)
    except (OSError, ValueError):
        pass
    return addrs.RAM_FILE_OFFSET_FALLBACK


class MemoryBase:
    def read(self, addr: int, n: int) -> bytes | None:
        raise NotImplementedError

    def u32(self, addr: int) -> int | None:
        data = self.read(addr, 4)
        return int(struct.unpack("<I", data)[0]) if data else None

    def u8(self, addr: int) -> int | None:
        data = self.read(addr, 1)
        return data[0] if data else None

    def check_game(self) -> str:
        data = self.read(addrs.GAME_ID_ADDR, len(addrs.GAME_ID))
        if data is None:
            return "no_game"
        if data == addrs.GAME_ID:
            return "ok"
        return "no_game" if not any(data) else "unsupported"


class PSPMemory(MemoryBase):
    def __init__(self) -> None:
        self.pid: int | None = None
        self.fd: int | None = None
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
            fd_num, target = found[0]
            try:
                fd = os.open(f"/proc/{pid}/fd/{fd_num}", os.O_RDONLY)
            except OSError:
                continue
            self.pid, self.fd = pid, fd
            self.ram_off = _ram_offset(pid, target)
            return self.check_game()
        return "no_game"

    def alive(self) -> bool:
        if self.pid is None or self.fd is None:
            return False
        try:
            with open(f"/proc/{self.pid}/comm") as f:
                if "PPSSPP" not in f.read():
                    return False
        except OSError:
            return False
        return any(same_file(f"/proc/{self.pid}/fd/{fd_num}", self.fd) for fd_num, _ in _find_ram_fds(self.pid))

    def close(self) -> None:
        if self.fd is not None:
            with contextlib.suppress(OSError):
                os.close(self.fd)
        self.fd = self.pid = None

    def read(self, addr: int, n: int) -> bytes | None:
        if self.fd is None or n <= 0:
            return None
        off = (addr & 0x3FFFFFFF) - addrs.RAM_BASE
        if off < 0:
            return None
        try:
            data = os.pread(self.fd, n, self.ram_off + off)
        except OSError:
            return None
        return data if len(data) == n else None


LinuxShmMemory = PSPMemory


def make_memory(platform: str | None = None) -> MemoryBackend:
    if (platform or sys.platform).startswith("win"):
        from .mem_win import WindowsMemory

        return WindowsMemory()
    return PSPMemory()
