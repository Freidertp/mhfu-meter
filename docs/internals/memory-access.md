# Reading PSP memory (read-only)

The meter never writes to the emulator, never pauses it and never sends it anything that changes state. It only
reads the emulated PSP RAM of a running PPSSPP, through whatever read-only channel the OS offers. The backends live in
`mhfu_meter/mem.py` (Linux), `mhfu_meter/mem_win.py` (Windows) and `mhfu_meter/mem_replay.py` (recordings).

Target: Monster Hunter Freedom Unite, US release, game id `ULUS10391`, running in PPSSPP 1.20.x. Every address in
`memory-map.md` is a PSP address; all values are little-endian.

## Rules

- Read-only: never write emulator memory, never signal, start, stop or kill PPSSPP.
- Rejected channels, and why:

| Channel | Why it is not used |
|---|---|
| `/proc/<pid>/mem` or ptrace | Blocked without root when `kernel.yama.ptrace_scope` is not 0 (the usual default). |
| PPSSPP WebSocket debugger (`RemoteDebuggerOnStartup`) | In 1.20.x every `memory.read` pauses the CPU (per the source). Tried once: PPSSPP aborted with an internal error on the first request and the debugger stopped answering afterwards. |
| CWCheat cheats | They modify the game; risky online. (Public CWCheat "HP Display" codes were used only as a source of addresses.) |
| Savestates | Not live. |

## Address translation

PSP addresses carry mirror/cache bits. Every backend masks them: `off = (addr & 0x3FFFFFFF) - 0x08000000`
(`addrs.RAM_BASE`). RAM is 32 MB (`0x08000000..0x0A000000`). `0x08800000..0x0A000000` is user memory (`addrs.PTR_MIN`/`PTR_MAX`);
the meter accepts a pointer only inside that range and 4-byte aligned.

## Linux: the shared-memory fd

PPSSPP maps emulated memory from a shared-memory file (`/dev/shm/ppsspp_0.ram`, already deleted from disk) and keeps
the descriptor open. The same user can open that descriptor read-only through `/proc`.

1. Find the process: scan `/proc/*/comm` for a name containing `PPSSPP`.
2. Find the descriptor: `readlink /proc/<pid>/fd/<n>` containing `ppsspp_` and `.ram`
   (e.g. `/dev/shm/ppsspp_0.ram (deleted)`). No such fd means no game is loaded (`no_game`).
3. Open it: `os.open("/proc/<pid>/fd/<n>", os.O_RDONLY)`.
4. File offset of RAM: in `/proc/<pid>/maps`, the mapping whose path matches that file and whose size is at least
   `0x1800000` (`addrs.RAM_MIN_MAP_SIZE`) gives it as its offset column. Fallback `0x204000`
   (`addrs.RAM_FILE_OFFSET_FALLBACK`).
5. Read: `os.pread(fd, n, ram_off + ((addr & 0x3FFFFFFF) - 0x08000000))`. A read outside the file, a short read or
   an error returns `None` (never raises).

Arena file layout observed in PPSSPP 1.20.x (from `maps`):

| File offset | PSP address | Size |
|---|---|---|
| `0x000000` | `0x00010000` (scratchpad) | 16 KB |
| `0x004000` | `0x04000000` (VRAM) | 2 MB |
| `0x204000` | `0x08000000` (RAM) | 32 MB (user memory `0x08800000` is at `0xA04000`) |

A `pread` of a few hundred bytes costs about 1 microsecond, so polling at hundreds of Hz is cheap.
It needs no root, does not pause the game and sends nothing to PPSSPP. It works only if `/proc/<pid>/fd` is visible
to the meter (sandboxed Flatpak/AppImage builds are untested).

### Lifecycle

`MemoryBase` (in `mem.py`) defines the backend contract used by the `Poller`:

| Method | Meaning |
|---|---|
| `attach()` | Returns `"ok"`, `"no_emulator"`, `"no_game"` or `"unsupported"`; closes any previous attachment first. |
| `alive()` | False once the emulator exited or the game's RAM changed; the Poller then re-attaches. |
| `close()` | Release everything; idempotent. |
| `read(addr, n)` | `n` bytes or `None` (not attached, short read, address outside PSP RAM). |
| `fd` | `None` while detached, anything else (fd or process handle) while attached. |

- Game check (`check_game`): read 9 bytes at `0x0899A2A8`. `b"ULUS10391"` is `ok`; all zeros is `no_game`;
  anything else is `unsupported`.
- Linux `alive()`: the shm file stays readable through our fd after PPSSPP exits, so it checks that the process
  `comm` still contains `PPSSPP` and that one of the process's `ppsspp_*.ram` fds is the same file (device and inode)
  as ours. PPSSPP creates a new shm file when a game is reloaded; our fd would silently stay on the old one.
- The Poller retries `attach()` every 2 s (`RETRY_S`) while detached, checks `alive()` every 25th poll and the game
  id every 125th poll; on any failure it drops its caches and goes back to retrying. It must never crash on
  PPSSPP not running, no game, or PPSSPP restarting (pid and fd change).

## Windows: window message plus ReadProcessMemory

There is no shm fd on Windows, so `WindowsMemory` (`mem_win.py`, plain `ctypes`, no pywin32) does this:

1. Find processes whose exe name starts with `ppsspp` (case-insensitive; covers `PPSSPPWindows64.exe`) with a
   Toolhelp snapshot.
2. Find that process's top-level windows of class `PPSSPPWnd` (visible ones first). Only that class gets the
   message below: other windows (debugger, IME) could give an app-defined message another meaning.
3. Ask for the host address of PSP address 0. PPSSPP's own external-tool message
   `WM_USER_GET_BASE_POINTER = WM_APP + 0x3118` (`0xB118`) returns the low 32 bits of `Memory::base` for
   `lParam = 0` and the high 32 bits for `lParam = 1`; `wParam` is ignored. Sent with `SendMessageTimeoutW`
   (`SMTO_ABORTIFHUNG`, 200 ms) so a frozen emulator cannot block the meter. `base == 0` means no game
   (`no_game`). Related ids in the same block of PPSSPP (declared in `mem_win.py` but not used):
   `WM_USER_GET_EMULATION_STATE = WM_APP + 0x3119`, `WM_USER_GET_CURRENT_GAMEID = WM_APP + 0x311A`.
4. Open the process with exactly `PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION`. Never
   `PROCESS_VM_WRITE`. The handle is `WindowsMemory.fd`.
5. Read PSP address `a` at host address `base + (a & 0x3FFFFFFF)` with `ReadProcessMemory`. Reads are rejected
   (`None`) outside `0x08000000 .. 0x08000000 + 0x04000000` (`RAM_SPAN`, 64 MB of masked address space).

Details and failure handling:

- `alive()`: the process exit code must be `STILL_ACTIVE` (259); at most once per second (`BASE_RECHECK_S`) it also
  checks the window still exists and re-asks the base pointer, which must be non-zero and unchanged (it changes on
  every game start). If the window is busy and the query times out, it keeps going.
- Python must be 64-bit (a 32-bit Python cannot address a 64-bit process's high base; the backend reports
  "PPSSPP memory is above 4 GB; use 64-bit Python").
- `ERROR_ACCESS_DENIED` (5) on `OpenProcess` means PPSSPP runs elevated; the meter then reports
  "PPSSPP runs as administrator; run the meter as administrator too". A same-user, non-elevated PPSSPP needs no
  admin rights. The reason string is `WindowsMemory.detail`; the Poller logs it once when it changes.
- `window_rect()` returns PPSSPP's window rectangle (used by the UI for placement); it only calls `GetWindowRect`.
- The anti-cheat concern does not apply (offline emulator). macOS has no supported path (no shm fd; `task_for_pid`
  needs root or special entitlements).

## Poll cadence (what the Poller reads)

The loop runs at `poll_hz` (default 250 Hz) inside a quest, about 8 Hz in the village and 1 Hz with no emulator or
game. Per iteration inside a quest:

| Read | How often |
|---|---|
| Overlay header, quest timer, reward, quest state bytes, local hunter index, hunter list and per-hunter fields, per-monster "slow block" (`+0x4BC..0x63C`) | every 25th iteration (about 0.1 s at 250 Hz), and on every iteration while not in a quest |
| Monster pointer table | every 10th iteration |
| Per live monster, one bulk read `+0x280..+0x4A0` plus `+0x6DB` and the attack node | every iteration |
| Each hunter's `+0x2F0` (attack node pointer) and a gunner's ammo byte | every iteration |
| Game id and `alive()` | every 125th / 25th iteration |

Bulk-reading one contiguous window per monster per iteration matters because hits often land in consecutive frames
(33 ms); a hit is visible for about one game frame in the monster's pending fields.

## Replay and synthetic backends

All test and analysis code reuses the real Poller by swapping the backend:

- `ramrec.py` records exactly the bytes the Poller read (`RecordingMemory`), one frame per poll, delta-coded and
  gzip-compressed: a recording directory has `meta.json` (format `mhfu-ramrec`, version 1) and `frames.bin.gz`. A
  `SparseImage` accumulates every byte seen so far; `read()` returns `None` unless every requested byte was
  recorded. `tools/record_ram.py` records live quests (it keeps a rolling candidate recording in the village and
  commits it when the quest overlay appears, so each recording starts with an attach).
- `mem_replay.ReplayMemory` feeds the Poller those bytes: each `clock()` call advances one recorded frame, `read()`
  answers from that frame's recorded reads, then falls back to the sparse image. It also replays attach and alive
  results so reconnect handling is exercised. `replay(rec_dir)` runs Poller, Tracker and the store over a recording.
- `ramsynth.SynthMemory` lays a `model.Sample` out as raw RAM at the real addresses so the real Poller can decode
  it (used to turn Sample-level captures and synthetic quests into recordings). It uses made-up addresses for
  things the game does not need to place exactly: manager `0x09E00100`, local block `0x09E00000`, attack nodes from
  `0x09E10000`, hit latch nodes from `0x09E40000`, a monster vtable `0x089BC000`; the species limp ratio is written
  as `2.0` when unknown because the Poller accepts only `0.0..1.0`.
- `selfcheck.py` runs the live pipeline next to the game and compares it to an independent decoder
  (see `damage-attribution.md`).
