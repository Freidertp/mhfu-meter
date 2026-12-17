# Live link: several meters, one exact result

How to connect the meters of everyone in a quest so that all of them show, and save, the same exact damage numbers. For
players. The wire protocol and the merge algorithm are in
[internals/live-link-protocol.md](internals/live-link-protocol.md).

## What the link does

In an ad-hoc quest only the console that simulates a monster knows exactly who dealt each hit. The other consoles see
the monster's HP go down and have to estimate who did it; those numbers carry a `~`.

With the live link each meter sends the numbers it reads from its own PPSSPP (a few KB/s) to the other meters, and each
meter combines the streams of all consoles of the party. Everyone then sees and saves the same result, without `~`.

- The link receives numbers read from game memory and displays them. It never writes to the game and never runs
  anything that arrives over the network. A partner can also send complete quest results, and the meter saves them to
  your quest history (see [section 4](#4-if-a-meter-closes-or-opens-in-the-middle-of-a-quest)). Anyone with the key can
  therefore add results to your history, so share the key only with people you trust.
- All meters must use the same shared secret (`key`). A meter with a different key is refused.
- If the link fails, the meter keeps working alone: local result, estimates marked `~`.
- A quest holds at most four hunters, so a party needs at most four meters. One hub accepts up to 16 meters
  (`max_peers`), including meters of other quests, which stay connected but are not merged into yours.
- Meters from v10 to v18 can still connect to a v19 hub, but they only merge with the hub, not with the other connecting
  meters. For exact results with three or four players, everyone should update.
- From release 21 the meters derive the link's secret key from `key` in a way that is much harder to guess from
  captured traffic. Meters up to release 20 use the older, weaker way, so this meter refuses them by default
  (`allow_legacy = false`). If a partner has not updated yet, either update that partner, or set `allow_legacy = true`
  in `[link]` on your meter until they have (see [configuration.md](configuration.md#link)).
- Upgrade note: after updating, a partner on release 20 or older can no longer link with you until they update, or until
  you set `allow_legacy = true`.

## Roles

| Role | What it does | Needs |
|---|---|---|
| **Hub** | The meter that listens on TCP port **47290** and relays each connecting meter's data to the others of its party. | Connecting meters must be able to reach the port (see [Router and firewall](#router-and-firewall-hub-only)). |
| **Connecting meter** | A meter with `peer` set that connects out to the hub's address. Every other player is one more connecting meter. | The hub's public address. No router or firewall change; outgoing connections are normally allowed. |

The meter that listens is the hub; every other meter connects to it. Any player can run the hub, and that player takes
part in the quest like everyone else. If the hub cannot open a port (see [CG-NAT](#cg-nat)), let another player run it.
The examples call the hub's player "Hunter" and a connecting player "Partner". The UI calls the other meters
"partners".

## 1. Configure

Add a `[link]` section to `config.toml`, and create the file if it does not exist. It is in
`~/.config/mhfu-meter/config.toml` on Linux and in `%APPDATA%\mhfu-meter\config.toml` on Windows. Choose a long secret
that only the party knows and put the same one on every meter. All keys, defaults and file locations are in
[configuration.md](configuration.md#link).

**Hub**

```toml
[link]
listen = true
key = "<shared secret>"
```

**Every connecting meter**

```toml
[link]
peer = "203.0.113.7:47290"        # the hub's public address (or a dynamic-DNS name) and port
key = "<shared secret>"
```

Restart the meter after editing (Linux service: `systemctl --user restart mhfu-meter`; Windows: right-click the tray
icon, Quit, then start it again).

- The hub does nothing when another player joins. Anyone with the key and the hub's address can connect.
- To find the hub's public address, open a "what is my IP" page from the hub's network. If the address changes now and
  then, connecting meters must update `peer`, or the hub can use a dynamic-DNS name.
- The hub limits how many meters it accepts with `max_peers` (see [configuration.md](configuration.md#link)).
- After a drop, a connecting meter reconnects by itself, with growing pauses up to about 30 s.
- On Windows a connecting meter never triggers a firewall prompt, because it only connects outward. The hub may be asked
  once to allow network access.

## Router and firewall (hub only)

The hub's router must forward TCP port 47290 to the hub's PC. Menus differ; look for "Port forwarding", "Virtual server"
or "NAT".

1. Give the hub PC a fixed LAN address (a DHCP reservation in the router), so the forwarding keeps working.
2. Add a forwarding rule: protocol **TCP**, external port **47290**, internal address the PC's LAN address, internal
   port **47290**. If you changed `port`, use that port everywhere.
3. If the PC has a firewall, allow the port. With ufw on Linux: `sudo ufw allow 47290/tcp`.
4. Check from outside with a "port check" web tool for TCP 47290 while the hub meter runs with `listen = true`.

### CG-NAT

Some providers put many customers behind one public address (CG-NAT), and then port forwarding cannot work. Signs: the
router's WAN address starts with `100.64.` to `100.127.`, or it differs from the address a "what is my IP" site shows.
Options:

- Let a player whose connection allows forwarding run the hub.
- Use a VPN-style network such as Tailscale or ZeroTier and put its address in `peer`.
- Ask the provider for a public address.

## 2. Test without playing

On the hub (Linux):

```sh
python3 -m mhfu_meter link-test        # uses [link] from config.toml; Ctrl+C to stop
```

On a connecting meter (Windows), in `cmd` inside the meter's folder:

```bat
mhfu-meter.exe link-test --seconds 60
```

The Windows exe has no console window, so its output goes to `%LOCALAPPDATA%\mhfu-meter\state\meter.log`. Once per
second `link-test` prints a line like

```
Link: Partner  203.0.113.7:51234  rtt 45 ms  in 2.1 KB/s  out 2.0 KB/s  frames in 1234
```

If it never connected it ends with `link-test: never connected (<reason>)`. The options `--listen`, `--peer HOST:PORT`,
`--key`, `--port`, `--bind` and `--name` override `config.toml`. `link-test` never saves quests to your history.

The recipe for trying the link on one computer is in [Two meters on one computer](#two-meters-on-one-computer).

## 3. What you see in the game

The title bar of the panel shows the link only when `[link]` is configured.

| Chip | Hover text | Meaning |
|---|---|---|
| One to three small green squares | `Link: Partner`, `Link: Partner, Ana`, `Link: Partner, Ana, Ben and 2 more`, `Link: on` | Connected. One square per partner merged into this quest in the last seconds; one square when connected but nothing is merged. The text names the merged partners, or all connected ones if none is merged. |
| `Link lost` in amber | `Link: off` | Not connected. A connecting meter keeps retrying; check that the hub runs and is reachable. |
| `Link lost` in amber | `Link: update needed` | The other meter speaks an incompatible link protocol. Update both to the same release. |
| `Link lost` in amber | `Link: partner outdated` | The other meter is release 20 or older and `allow_legacy` is `false` (the default). The hover says what to do: update the other meter, or set `allow_legacy = true`. The other meter shows `Link: update needed`. |
| `Link lost` in amber | `Link: full` | The hub already has `max_peers` meters. A connecting meter keeps retrying. |

Also:

- The tooltip of the title in the Damage view has a `Link` row.
- While the link merges, numbers lose their `~` even when a partner's console simulates the monster.
- When you open a saved merged quest, the `Link` row in the title tooltip says `merged with Partner, Ana`.

## 4. If a meter closes or opens in the middle of a quest

A meter that did not see the whole quest (closed before the end, or opened after the start) saves a **partial** result.
In the history it is dimmed and labelled `PARTIAL`, and it does not count for best times or the session row.

With the link up, a meter that holds partial results asks the others for the complete result on connecting and when it
saves the partial one, and every meter sends the complete results it saves. A complete result replaces the partial ones
of the same quest (they go to the trash), so all meters end with the same single result. `meter.log` shows
`quest ...: replaced N partial record(s) with the complete record from ...`. Without a partner that saw the whole quest,
or without a link, the partial results stay.

## 5. Troubleshooting

Messages appear in the terminal (Linux: `systemctl --user status mhfu-meter` or `journalctl --user -u mhfu-meter`) or in
`meter.log` (Windows).

| Message | Cause and fix |
|---|---|
| `disabled: set [link] key (the same passphrase on both meters)` | The `key` is missing. |
| `authentication failed: check that [link] key is the same on both meters` | The keys differ. Case and spaces count. |
| `version mismatch: the other meter speaks link protocol N, this one M; ...` | The meters are too far apart in release. Update both. The chip hover says `Link: update needed`. |
| `partner runs an old version (link protocol N): update it, or set allow_legacy = true` | The other meter is release 20 or older and this meter refuses it (the default). Update the other meter, or set `allow_legacy = true` in `[link]` here. The chip hover says `Link: partner outdated`; the other meter says `Link: update needed`. |
| `cannot reach HOST:47290: timed out` (connecting meter) | Wrong port forwarding or firewall, the hub's public address changed, CG-NAT, or the hub meter is not running. Run `link-test` on both sides. |
| `cannot reach ...: [Errno 111] Connection refused` (Windows: `[WinError 10061]`) | The hub's address answers but nothing listens: the hub meter is not running or lacks `listen = true`. |
| `cannot listen on port 47290: ...Address already in use` | Another program or meter (for example the service plus a `link-test`) uses the port. |
| `refused by the other meter: link full: ...` | The hub is at `max_peers`. Raise it on the hub or wait; the connecting meter retries. The chip hover says `Link: full`. |
| `closed by the other meter: duplicate connection` | Two meters dialed each other at once. One of the two connections is kept automatically. |
| `no data from the other meter for 15 s` | The connection stalled and was closed. The connecting meter reconnects by itself. |
| `merge: the partner's stream is from another time (clocks N s apart); not merged` | One PC's clock is off by more than 5 minutes. Sync the time. |
| `merge: the partner's stream is a different party or quest; not merged` | The partner is in another quest, or the hunter names differ. |
| `merge: no aligned data from the partner (link slow, or not in the same quest yet)` | The link is slow or the partner is elsewhere. Those hits stay local estimates (`~`). |
| `quest ...: merge check failed, saved the local result: ...` | Total hit damage did not equal the HP lost, so the local result was saved. Report it with `meter.log`. |

## Two meters on one computer

To try the link on one computer with synthetic quests, follow the recipe in
[recordings.md](internals/recordings.md#toolslink_synthpy-several-consoles-one-quest).
