# Live link: several meters, one exact result

## What it does and why

When several people play a quest together, only the console that simulates a monster knows exactly who dealt each hit.
The other consoles only see the monster's HP going down and have to estimate who did it; those numbers are shown with a
`~`.

With the live link, the meters send each other what they read from their own PPSSPP (a few KB/s) and each one combines
all the consoles of your party. Everyone in the party then sees, and saves, the same exact result. Up to four players
fit in one quest.

* The meter only receives numbers from the game's memory and only uses them to display them. It never writes to the game
  and never runs anything that arrives over the network.
* All meters must use the same shared secret (`key`). Without the right key the other meter refuses the connection.
* If the link fails for any reason, the meter keeps working exactly as before (local result, estimates marked `~`).
* For exact results with three or four players, everyone should update to the latest release. Older meters (v10 to v18)
  still connect, but they only merge with the host, not with the other friends.

## Roles

The meters are symmetric in the code; you only decide who connects to whom. With more than two players, one of you is
the host and everybody else is a guest of that host.

| Role | What it does | Needs |
|---|---|---|
| **Host** | Listens on TCP port **47290** and waits for the partners. | A way for the partner to reach that port (see "Router and firewall"). |
| **Guest** | Connects out to the host's address. Every extra friend is one more guest. | The host's public address. No router or firewall change; outgoing connections are normally allowed. |

In the examples below the host is "Hunter" and the guest is "Partner". Either player can be the host. If one of you
cannot open a port (see "CG-NAT"), let the other one host.

## 1. Configuration

Add a `[link]` section to `config.toml` (create the file if it does not exist). Its location:

| System | `config.toml` |
|---|---|
| Linux | `~/.config/mhfu-meter/config.toml` |
| Windows | `%APPDATA%\mhfu-meter\config.toml` (paste `%APPDATA%\mhfu-meter` into the Explorer address bar) |

Pick a long secret that only the two of you know, and put the same one on both sides.

**Host (Hunter)**

```toml
[link]
listen = true
port = 47290                      # optional, 47290 is the default
key = "<shared secret>"
```

**Guest (Partner)**

```toml
[link]
peer = "203.0.113.7:47290"        # the host's public address (or a dynamic-DNS name) and port
key = "<shared secret>"
```

Restart the meter after editing (Linux service: `systemctl --user restart mhfu-meter`; Windows: right-click the tray icon,
Quit, then start it again). On Windows, a guest never triggers a firewall prompt because it only connects outward; a host
may be asked to allow network access once.

To find the host's public address, open a "what is my IP" web page from the host's network. If it changes now and then
(dynamic IP), the guest has to update `peer`, or the host can use a dynamic-DNS name.

### A third or fourth friend

The host does nothing: anyone who has the same `key` and the host's address can join. Each extra friend:

1. Downloads the meter from the [Releases](https://github.com/Freidertp/mhfu-meter/releases) page.
2. Creates `config.toml` in `%APPDATA%\mhfu-meter` (Windows; on Linux `~/.config/mhfu-meter/config.toml`).
3. Puts in it the same `[link]` section as Partner, with the host's address and the same `key`:

```toml
[link]
peer = "203.0.113.7:47290"
key = "<shared secret>"
```

The host handles several groups at once. Friends who are in another quest, or idle in the village, stay connected but
are not merged with your party. The host accepts up to 16 meters by default; change it with `max_peers`. When the host
is at that limit, a new guest sees `Link: full` and keeps trying.

### All `[link]` keys

| Key | Default | Meaning |
|---|---|---|
| `listen` | `false` | Accept the partner's connection on `port`. |
| `port` | `47290` | TCP port to listen on, and the default port of `peer`. |
| `bind` | `""` | Local address to listen on (`""` = all interfaces). |
| `peer` | `""` | `"host:port"` (or just `"host"`) to connect to. |
| `key` | `""` | Shared secret, required, identical on all meters. Case and spaces count. |
| `max_peers` | `16` | Most meters the host accepts at once (1 to 64). |
| `name` | `""` | Name announced to the partner (`""` = your in-game hunter name). |
| `merge` | `true` | `false` only shows the link, without combining results. |
| `enabled` | derived | `false` switches the link off without deleting the section. |

You can set both `listen` and `peer`. If the connection drops, the side that connects retries by itself after 1 s, 2 s,
4 s, and so on up to 30 s.

## 2. Router and firewall (host only)

The host's router must forward TCP port 47290 to the host's PC. Router menus differ; look for "Port forwarding",
"Virtual server" or "NAT".

1. **Give the host PC a fixed address** on your home network (a "DHCP reservation" for the PC's MAC address in the router),
   so the forwarding keeps working. Find the PC's address in its network settings; below it is written
   `<your PC's LAN address>`.
2. **Add a port-forwarding rule**:
   * Protocol: **TCP**
   * External port: **47290**
   * Internal address: `<your PC's LAN address>`
   * Internal port: **47290**
3. Save, and restart the router if it asks.
4. **PC firewall**: if one is active, allow the port. On Linux with ufw: `sudo ufw allow 47290/tcp`.
5. **Check from outside**: use a "port check" web tool for TCP 47290 while the host meter is running with `listen = true`.

### CG-NAT

Some internet providers put many customers behind one public address (CG-NAT). Then port forwarding cannot work. Signs:
the router's WAN address starts with `100.64.` to `100.127.`, or it differs from the address a "what is my IP" site shows.
In that case:

* let the other player host (if their connection allows it), or
* use a VPN-style overlay network such as Tailscale or ZeroTier and put the overlay address in `peer`, or
* ask the provider for a public address.

## 3. Test it

### Without playing (both at once)

Host (Linux):

```sh
python3 -m mhfu_meter link-test        # uses [link] from config.toml; Ctrl+C to stop
```

Guest (Windows), in `cmd` inside the meter's folder:

```bat
mhfu-meter.exe link-test --seconds 60
```

The Windows exe has no console window, so the output goes to `%LOCALAPPDATA%\mhfu-meter\state\meter.log`. Every second
`link-test` prints a line like

```
Link: Partner  203.0.113.7:51234  rtt 45 ms  in 2.1 KB/s  out 2.0 KB/s  frames in 1234
```

and at the end `link-test: never connected (...)` with the reason if it never connected. The options `--listen`,
`--peer HOST:PORT`, `--key`, `--port`, `--bind` and `--name` override `config.toml` for a quick test. `link-test` never
saves quests into your history.

### In the game

* The title bar shows one small green square for each partner merged in the current quest (up to three, one square when
  connected but not merged) and "Link lost" in amber when configured but not connected (also when the meters run
  incompatible versions). Hover it for the label: the merged partners, or all connected ones if none is merged
  (`Link: Partner`, `Link: Partner, Third`, `Link: Partner, Third, Fourth and 2 more`, `Link: off`, `Link: update needed`,
  `Link: full`).
* In the Damage view, the tooltip of the title has a `Link` row.
* While the link works, the numbers lose their `~` even when the partner's console is the one simulating the monster.
* A quest saved with a merged result says `merged with Partner, Third` in its history tooltip.

### Two meters on one computer (development)

```sh
python3 tools/link_synth.py /tmp/linkpair
python3 -m mhfu_meter link-test --listen --key test --replay /tmp/linkpair/A --speed 4                  # terminal 1
python3 -m mhfu_meter link-test --peer 127.0.0.1:47290 --key test --replay /tmp/linkpair/B --speed 4    # terminal 2
```

Start terminal 2 right after terminal 1. Both must end with `merged with ... (exact)` and the numbers in
`/tmp/linkpair/expected.txt`.

## 4. If a meter closes or opens in the middle of a quest

A meter that did not see the whole quest (it was closed before the end, or opened after the start) saves a **partial**
result. In the history it is dimmed and labelled `PARTIAL`, and it does not count for best times or the session row.

With the link connected, a meter that holds partial results asks the other for the complete result of that quest (on
connecting and when it saves the partial), and each meter sends every complete result it saves. When the complete one
arrives it replaces the partial ones of the same quest (they go to the trash), so both meters end with the same single
result. `meter.log` shows `quest ...: replaced N partial record(s) with the complete record from ...`. If the other meter
did not see the whole quest either, or there is no link, the partial results stay.

## 5. Troubleshooting

Messages appear in the terminal (Linux, `systemctl --user status mhfu-meter` or `journalctl --user -u mhfu-meter`) or in
`meter.log` (Windows).

| Symptom (log or terminal) | Cause and fix |
|---|---|
| `disabled: set [link] key ...` | The `key` is missing. Put the same one on both sides. |
| `authentication failed: check that [link] key is the same on both meters` | The keys differ (case and spaces count). |
| `version mismatch: the other meter speaks link protocol N, this one M` | The two meters are different releases. Update both to the same one. The panel shows `Link: update needed`. |
| `cannot reach HOST:47290: timed out` (guest) | Port forwarding wrong, host firewall, the host's public address changed, CG-NAT, or the host meter is not running. Run `link-test` on both sides. |
| `cannot reach ...: Connection refused` | The port reaches the host but nothing listens: the host meter is not running or lacks `listen = true`. |
| `cannot listen on port 47290: Address already in use` | Another program, or another meter (for example the service plus a `link-test`), uses the port. |
| `merge: the partner's stream is from another time (clocks N s apart)` | One PC's clock is far off (over 5 minutes). Sync the time. |
| `merge: the partner's stream is a different party or quest` | You are not in the same quest, or the hunter names differ. |
| `merge: no aligned data from the partner (link slow ...)` | The link is slow or dropped; those hits stay as local estimates (`~`). |
| `quest ...: merge check failed, saved the local result` | The final check (total damage equals HP lost) failed, so the usual local result was saved. Report it with `meter.log`. |
| `Link: full` in the tooltip | The host already has `max_peers` meters connected. Raise `max_peers` on the host or wait; the guest retries by itself. |
| "Link lost" in the title bar (`Link: off` in its tooltip), no error | Not connected yet. The guest retries by itself; check the host is running and reachable. |

## 6. Technical details

The wire protocol, the merge algorithm and the record sync are described in
[internals/live-link-protocol.md](internals/live-link-protocol.md). All `config.toml` options are in
[configuration.md](configuration.md).
