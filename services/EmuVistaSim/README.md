# EmuVistaSim

EmuVistaSim installs a multiplayer Python simulation on a SEED host. The service owns the world model, resident command and state APIs, the `game.command` tool, and the optional host-side UnrealCV bridge.

- Import `EmuVistaSim` from `services.EmuVistaSim`. Call `install(vnode)` and bind the vnode to an emulator host.
- On the returned server, call `setMap(path)` to use your map with the built-in server, or `setWorldDirectory(path)` to mount a custom implementation read-only.
- `setResidents(roster)` registers resident IDs, names and network addresses. `setHostname(address)` configures the game URL exported by `agents.addToolsFrom(server)`.
- Resident nodes use port 8088 for `/join` and `/command`. `enableHostAccess(port)` publishes the state API on loopback (default 8090).
- `enableUEBridge()` returns the key for `host/unrealcv_bridge.py`. The bridge accepts `--state-url`, `--ue-port` and `--key-file`.

The [E20_emuvistasim experiment](../../experiments/E20_emuvistasim/README.md) includes the topology, sample map, generator, browser preview and monitor.
