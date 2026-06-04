# CS2 Web Radar Setup

This project now uses a local, official CS2 Game State Integration flow:

1. CS2 sends GSI JSON to a local HTTP receiver.
2. `websocket_server.py` normalizes that data.
3. The radar HTML connects to `ws://127.0.0.1:8765`.

Important limitation: normal CS2 matchmaking/GSI usually exposes your own player data, and may expose full player positions only when spectating, watching GOTV/demo data, or running a server/setup that is allowed to send `allplayers_position`. This project does not bypass Valve protections.

## Files

- `cs2-radar.html` - browser radar UI.
- `websocket_server.py` - starts both the GSI receiver and WebSocket broadcaster.
- `cs2_data_extractor.py` - GSI receiver/normalizer module. Can also run standalone for debugging.
- `Config/gamestate_integration_cs2_radar.cfg` - CS2 GSI config to copy into the CS2 cfg folder.
- `Config/map_overviews.json` - map coordinate calibration for the included overview assets.

## Install Python Dependency

```powershell
pip install websockets
```

## Install The CS2 GSI Config

Copy:

```text
Config/gamestate_integration_cs2_radar.cfg
```

to your CS2 cfg folder, usually:

```text
C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\csgo\cfg\
```

If your Steam library is somewhere else, use that library's equivalent `game\csgo\cfg` folder.

## Start The Bridge

From this project folder:

```powershell
python websocket_server.py
```

Expected output:

```text
CS2 GSI receiver listening on http://127.0.0.1:8766/gsi
Radar WebSocket listening on ws://127.0.0.1:8765
```

Optional demo output before CS2 sends data:

```powershell
python websocket_server.py --demo
```

## Open The Radar

1. Open `cs2-radar.html` in your browser.
2. Enter access key `0`.
3. Press `C` or click the plug button.
4. Use WebSocket URL:

```text
ws://127.0.0.1:8765
```

5. Click Connect.

## Test The Receiver

Open this in a browser while the Python bridge is running:

```text
http://127.0.0.1:8766/latest
```

If CS2 has sent data, you should see JSON with `source: "cs2_gsi"`.

For deeper debugging, open:

```text
http://127.0.0.1:8766/raw
```

Check `diagnostics.hasLocalPosition`, `diagnostics.allplayersCount`, and `diagnostics.allplayersWithPosition`.
If those are `false` or `0`, CS2 is not sending position/all-player data to the bridge.

## Useful Keybinds

- `C` - open/close connection panel.
- `S` - open/close settings.
- `L` - toggle upper/lower map layer if the current map has one.
- `+` / `-` - zoom.
- `R` - reset map view.

## Map Position Calibration

The radar converts CS2 world coordinates to the 2560x2560 radar canvas using `Config/map_overviews.json`.

The included config now covers:

- `de_ancient`
- `de_cache`
- `de_dust2`
- `de_inferno`
- `de_mirage`
- `de_nuke`
- `de_overpass`
- `de_train`
- `de_vertigo`

Example entry:

```json
{
  "de_mirage": {
    "pos_x": -3230.0,
    "pos_y": 1713.0,
    "scale": 5.0,
    "rotate": 0
  }
}
```

If another map's player dots appear in the wrong place, add that map's overview values to `Config/map_overviews.json`.

## Troubleshooting

If WebSocket fails:

- Make sure `python websocket_server.py` is still running.
- Confirm the browser URL is `ws://127.0.0.1:8765`.
- Try `python websocket_server.py --demo`; if demo works, the browser side is fine.

If `/latest` stays on `waiting_for_gsi`:

- Make sure the GSI config file was copied to the CS2 cfg folder.
- Restart CS2 after copying the config.
- Check that the config URI is `http://127.0.0.1:8766/gsi`.

If only your own player appears:

- That is normal for many live matchmaking contexts.
- Full `allplayers` position data generally requires spectating/GOTV/demo/custom server data that is allowed to expose it.
- The radar will show every player CS2 sends in `allplayers`; it cannot draw players that are absent from the official GSI payload.

If your dot says positions are unavailable:

- Open `http://127.0.0.1:8766/raw`.
- If `hasLocalPosition` is `false`, CS2 is not sending even your own position in the current context.
- Restart CS2 after changing GSI config files; CS2 usually loads them at startup.
