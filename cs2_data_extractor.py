import argparse
import json
import math
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


MAP_SIZE = 2560


DEFAULT_MAP_OVERVIEWS = {
    "de_ancient": {"pos_x": -2953.0, "pos_y": 2164.0, "scale": 5.0, "rotate": 0.0},
    "de_cache": {"pos_x": -2000.0, "pos_y": 3250.0, "scale": 5.5, "rotate": 0.0},
    "de_dust2": {"pos_x": -2476.0, "pos_y": 3239.0, "scale": 4.4, "rotate": 1.0},
    "de_inferno": {"pos_x": -2087.0, "pos_y": 3870.0, "scale": 4.9, "rotate": 0.0},
    "de_mirage": {"pos_x": -3230.0, "pos_y": 1713.0, "scale": 5.0, "rotate": 0.0},
    "de_nuke": {"pos_x": -3453.0, "pos_y": 2887.0, "scale": 7.0, "rotate": 0.0},
    "de_overpass": {"pos_x": -4831.0, "pos_y": 1781.0, "scale": 5.2, "rotate": 0.0},
    "de_train": {"pos_x": -2477.0, "pos_y": 2392.0, "scale": 4.7, "rotate": 0.0},
    "de_vertigo": {"pos_x": -3168.0, "pos_y": 1762.0, "scale": 4.0, "rotate": 0.0},
}


WEAPON_NAMES = {
    "ak47": "AK-47",
    "m4a1": "M4A4",
    "m4a1_silencer": "M4A1-S",
    "awp": "AWP",
    "ssg08": "SSG 08",
    "deagle": "Desert Eagle",
    "elite": "Dual Berettas",
    "hkp2000": "P2000",
    "usp_silencer": "USP-S",
    "glock": "Glock-18",
    "p250": "P250",
    "tec9": "Tec-9",
    "fiveseven": "Five-SeveN",
    "galilar": "Galil AR",
    "famas": "FAMAS",
    "aug": "AUG",
    "sg556": "SG 553",
    "mac10": "MAC-10",
    "mp9": "MP9",
    "mp7": "MP7",
    "mp5sd": "MP5-SD",
    "ump45": "UMP-45",
    "p90": "P90",
    "bizon": "PP-Bizon",
    "xm1014": "XM1014",
    "mag7": "MAG-7",
    "nova": "Nova",
    "sawedoff": "Sawed-Off",
    "m249": "M249",
    "negev": "Negev",
    "hegrenade": "HE Grenade",
    "flashbang": "Flashbang",
    "smokegrenade": "Smoke",
    "molotov": "Molotov",
    "incgrenade": "Incendiary",
    "decoy": "Decoy",
    "c4": "C4",
    "knife": "Knife",
}


class CS2DataExtractor:
    """Receives CS2 Game State Integration payloads and normalizes them."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8766,
        overview_path: str = "Config/map_overviews.json",
    ):
        self.host = host
        self.port = port
        self.overview_path = Path(overview_path)
        self.map_overviews = self.load_map_overviews()
        self.latest_raw: Dict[str, Any] = {}
        self.latest_normalized: Dict[str, Any] = self.empty_payload()
        self.last_update = 0.0
        self.last_positions: Dict[str, Tuple[float, float]] = {}
        self.lock = threading.Lock()

    def load_map_overviews(self) -> Dict[str, Dict[str, float]]:
        overviews = dict(DEFAULT_MAP_OVERVIEWS)

        if self.overview_path.exists():
            with self.overview_path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)

            for map_name, values in loaded.items():
                try:
                    overviews[map_name] = {
                        "pos_x": float(values["pos_x"]),
                        "pos_y": float(values["pos_y"]),
                        "scale": float(values["scale"]),
                        "rotate": float(values.get("rotate", 0)),
                    }
                except (KeyError, TypeError, ValueError):
                    print(f"Skipping invalid map overview for {map_name!r}")

        return overviews

    def empty_payload(self) -> Dict[str, Any]:
        return {
            "source": "waiting_for_gsi",
            "updatedAt": None,
            "players": [],
            "weapons": [],
            "map": "de_dust2",
            "round": 1,
            "maxRounds": 30,
            "timeLeft": 0,
            "phase": "WAITING",
            "ctScore": 0,
            "tScore": 0,
            "bomb": {"state": "unknown"},
        }

    def update_from_gsi(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        normalized = self.normalize_payload(payload)

        with self.lock:
            self.latest_raw = payload
            self.latest_normalized = normalized
            self.last_update = time.time()

        return normalized

    def get_latest(self) -> Dict[str, Any]:
        with self.lock:
            payload = dict(self.latest_normalized)
            payload["ageSeconds"] = round(max(0.0, time.time() - self.last_update), 3) if self.last_update else None
            return payload

    def get_raw(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "receivedAt": int(self.last_update * 1000) if self.last_update else None,
                "ageSeconds": round(max(0.0, time.time() - self.last_update), 3) if self.last_update else None,
                "raw": self.latest_raw,
                "normalized": self.latest_normalized,
                "diagnostics": self.payload_diagnostics(self.latest_raw),
            }

    def normalize_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        map_data = payload.get("map") or {}
        round_data = payload.get("round") or {}
        phase_data = payload.get("phase_countdowns") or {}
        map_name = self.normalize_map_name(map_data.get("name") or payload.get("map_name") or "de_dust2")

        diagnostics = self.payload_diagnostics(payload)
        players = self.normalize_players(payload, map_name)
        bomb = self.normalize_bomb(payload, players, map_name)
        dropped_weapons = self.normalize_dropped_weapons(payload, map_name)
        max_rounds = int(self.to_number(map_data.get("num_matches_to_win_series"), 15) * 2)
        if max_rounds <= 0:
            max_rounds = 30

        return {
            "source": "cs2_gsi",
            "updatedAt": int(time.time() * 1000),
            "players": players,
            "weapons": dropped_weapons,
            "map": map_name,
            "round": int(self.to_number(map_data.get("round"), 1)),
            "maxRounds": max_rounds,
            "timeLeft": self.phase_time_left(phase_data),
            "phase": str(round_data.get("phase") or map_data.get("phase") or "LIVE").upper(),
            "ctScore": int(self.to_number((map_data.get("team_ct") or {}).get("score"), 0)),
            "tScore": int(self.to_number((map_data.get("team_t") or {}).get("score"), 0)),
            "bomb": bomb,
            "diagnostics": diagnostics,
        }

    def normalize_players(self, payload: Dict[str, Any], map_name: str) -> List[Dict[str, Any]]:
        allplayers = payload.get("allplayers")
        local_player = payload.get("player") if isinstance(payload.get("player"), dict) else {}
        local_steamid = str(local_player.get("steamid") or local_player.get("id") or "")
        source_players: List[Tuple[str, Dict[str, Any]]] = []

        if isinstance(allplayers, dict) and allplayers:
            seen = set()
            for steamid, data in allplayers.items():
                if not isinstance(data, dict):
                    continue

                steamid_text = str(data.get("steamid") or steamid)
                seen.add(steamid_text)
                if local_steamid and steamid_text == local_steamid:
                    data = self.merge_player_data(data, local_player)

                source_players.append((steamid_text, data))

            if local_player and local_steamid and local_steamid not in seen:
                source_players.append((local_steamid, local_player))
        else:
            steamid = str(local_player.get("steamid") or local_player.get("id") or "local_player")
            source_players = [(steamid, local_player)]

        players = []
        for index, (steamid, player) in enumerate(source_players):
            player_id = str(player.get("steamid") or steamid or f"player_{index}")
            state = player.get("state") or {}
            stats = player.get("match_stats") or {}
            weapons, active_weapon, has_bomb = self.normalize_weapons(player.get("weapons") or {})
            vector = self.player_vector(player)
            has_position = vector is not None
            if vector:
                x, y = self.map_position(map_name, vector)
                self.last_positions[player_id] = (x, y)
            else:
                x, y = self.last_positions.get(player_id, (MAP_SIZE / 2, MAP_SIZE / 2))
            angle = self.forward_angle(player.get("forward"))
            team = self.normalize_team(player.get("team"), index)

            players.append(
                {
                    "id": player_id,
                    "name": str(player.get("name") or f"Player {index + 1}")[:48],
                    "team": team,
                    "x": x,
                    "y": y,
                    "z": vector[2] if vector else None,
                    "angle": angle,
                    "health": max(0, min(100, self.to_number(state.get("health"), 100))),
                    "armor": max(0, min(100, self.to_number(state.get("armor"), 0))),
                    "kills": int(self.to_number(stats.get("kills"), 0)),
                    "deaths": int(self.to_number(stats.get("deaths"), 0)),
                    "isAlive": self.to_number(state.get("health"), 100) > 0,
                    "position": "",
                    "weapons": weapons,
                    "activeWeapon": active_weapon,
                    "hasBomb": has_bomb,
                    "hasPosition": has_position,
                }
            )

        return players

    def normalize_weapons(self, weapons: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str, bool]:
        normalized = []
        active_weapon = ""
        has_bomb = False

        if not isinstance(weapons, dict):
            return normalized, active_weapon, has_bomb

        for weapon in weapons.values():
            if not isinstance(weapon, dict):
                continue

            raw_name = str(weapon.get("name") or "")
            name = self.clean_weapon_name(raw_name)
            if not name:
                continue

            if name == "C4":
                has_bomb = True

            entry = {
                "name": name,
                "type": str(weapon.get("type") or "weapon").lower(),
                "ammo": weapon.get("ammo_clip") if weapon.get("ammo_clip") is not None else weapon.get("ammo_reserve"),
            }
            normalized.append(entry)

            if str(weapon.get("state") or "").lower() == "active":
                active_weapon = name

        if not active_weapon and normalized:
            active_weapon = normalized[0]["name"]

        return normalized, active_weapon, has_bomb

    def normalize_bomb(self, payload: Dict[str, Any], players: List[Dict[str, Any]], map_name: str) -> Dict[str, Any]:
        bomb_data = payload.get("bomb") if isinstance(payload.get("bomb"), dict) else {}
        round_data = payload.get("round") or {}
        phase_data = payload.get("phase_countdowns") or {}

        state = str(bomb_data.get("state") or round_data.get("bomb") or "").lower()
        carrier = next((player for player in players if player.get("hasBomb")), None)

        if not state and carrier:
            state = "carried"

        if state in {"planting", "planted"}:
            state = "planted"
        elif state in {"defused", "exploded"}:
            state = "exploded" if state == "exploded" else "defused"
        elif state in {"dropped"}:
            state = "dropped"
        elif carrier:
            state = "carried"
        else:
            state = "unknown"

        position = self.parse_vector(bomb_data.get("position"))
        x, y = self.map_position(map_name, position) if position else (None, None)

        if state == "carried" and carrier:
            x, y = carrier["x"], carrier["y"]

        timer = None
        if state == "planted":
            timer = self.phase_time_left(phase_data)
            if timer <= 0:
                timer = self.to_number(bomb_data.get("countdown"), 40)

        return {
            "state": state,
            "carrierId": carrier["id"] if carrier else None,
            "carrierName": carrier["name"] if carrier else "",
            "x": x,
            "y": y,
            "timer": timer,
        }

    def normalize_dropped_weapons(self, payload: Dict[str, Any], map_name: str) -> List[Dict[str, Any]]:
        source = payload.get("weapons") or payload.get("weaponDrops") or payload.get("droppedWeapons") or []
        if isinstance(source, dict):
            source = list(source.values())

        if not isinstance(source, list):
            return []

        dropped = []
        for index, weapon in enumerate(source):
            if not isinstance(weapon, dict):
                continue

            position = self.parse_vector(weapon.get("position"))
            x, y = self.map_position(map_name, position) if position else self.clamp_position(
                self.to_number(weapon.get("x"), 0),
                self.to_number(weapon.get("y"), 0),
            )

            dropped.append(
                {
                    "id": str(weapon.get("id") or f"drop_{index}"),
                    "name": self.clean_weapon_name(str(weapon.get("name") or weapon.get("weapon") or "Unknown")),
                    "x": x,
                    "y": y,
                    "ammo": weapon.get("ammo") or weapon.get("ammo_clip") or "",
                    "position": str(weapon.get("callout") or weapon.get("positionName") or ""),
                }
            )

        return dropped

    def map_position(self, map_name: str, vector: Optional[Tuple[float, float, float]]) -> Tuple[float, float]:
        if not vector:
            return MAP_SIZE / 2, MAP_SIZE / 2

        raw_x, raw_y, _ = vector

        overview = self.map_overviews.get(map_name)
        if overview:
            radar_x_1024 = (raw_x - overview["pos_x"]) / overview["scale"]
            radar_y_1024 = (overview["pos_y"] - raw_y) / overview["scale"]
            if int(overview.get("rotate", 0)) == 1:
                radar_x_1024, radar_y_1024 = radar_y_1024, 1024 - radar_x_1024
            return self.clamp(radar_x_1024 * MAP_SIZE / 1024), self.clamp(radar_y_1024 * MAP_SIZE / 1024)

        return self.clamp_position(raw_x, raw_y)

    def clamp_position(self, x: float, y: float) -> Tuple[float, float]:
        return self.clamp(x), self.clamp(y)

    def player_vector(self, player: Dict[str, Any]) -> Optional[Tuple[float, float, float]]:
        vector = self.parse_vector(player.get("position"))
        if vector:
            return vector

        for key in ("origin", "coords", "coordinates"):
            vector = self.parse_vector(player.get(key))
            if vector:
                return vector

        if player.get("x") is not None and player.get("y") is not None:
            return self.parse_vector({"x": player.get("x"), "y": player.get("y"), "z": player.get("z", 0)})

        return None

    def merge_player_data(self, player: Dict[str, Any], local_player: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(player)

        for key, value in local_player.items():
            if key in {"state", "match_stats", "weapons"} and isinstance(value, dict):
                nested = dict(value)
                nested.update(merged.get(key) or {})
                merged[key] = nested
            elif key not in merged or merged[key] in (None, "", [], {}):
                merged[key] = value

        return merged

    def parse_vector(self, value: Any) -> Optional[Tuple[float, float, float]]:
        if value is None:
            return None

        if isinstance(value, str):
            parts = [part for part in re.split(r"[\s,;]+", value.strip()) if part]
        elif isinstance(value, dict):
            parts = [value.get("x"), value.get("y"), value.get("z", 0)]
        elif isinstance(value, (list, tuple)):
            parts = list(value)
        else:
            return None

        if len(parts) < 2:
            return None

        try:
            x = float(parts[0])
            y = float(parts[1])
            z = float(parts[2]) if len(parts) > 2 and parts[2] not in (None, "") else 0.0
            return x, y, z
        except (TypeError, ValueError):
            return None

    def forward_angle(self, value: Any) -> float:
        vector = self.parse_vector(value)
        if not vector:
            return 0.0

        x, y, _ = vector
        return math.atan2(-y, x)

    def phase_time_left(self, phase_data: Dict[str, Any]) -> int:
        return max(0, int(round(self.to_number(phase_data.get("phase_ends_in"), 0))))

    def normalize_team(self, value: Any, index: int) -> str:
        team = str(value or "").lower()
        if team in {"ct", "counter-terrorist", "counter-terrorists"}:
            return "ct"
        if team in {"t", "terrorist", "terrorists"}:
            return "t"
        return "ct" if index < 5 else "t"

    def normalize_map_name(self, value: Any) -> str:
        name = str(value or "de_dust2").lower().strip()
        name = name.replace("\\", "/").split("/")[-1]
        name = name.rsplit(".", 1)[0]
        name = name.removesuffix("_radar")
        return name if name.startswith("de_") else f"de_{name}"

    def payload_diagnostics(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        player = payload.get("player") if isinstance(payload.get("player"), dict) else {}
        allplayers = payload.get("allplayers") if isinstance(payload.get("allplayers"), dict) else {}
        allplayer_values = [value for value in allplayers.values() if isinstance(value, dict)]
        dropped = payload.get("weapons") or payload.get("weaponDrops") or payload.get("droppedWeapons") or []
        if isinstance(dropped, dict):
            dropped_count = len(dropped)
        elif isinstance(dropped, list):
            dropped_count = len(dropped)
        else:
            dropped_count = 0

        return {
            "topLevelKeys": sorted(payload.keys()),
            "hasLocalPlayer": bool(player),
            "hasLocalPosition": self.player_vector(player) is not None,
            "allplayersCount": len(allplayer_values),
            "allplayersWithPosition": sum(1 for value in allplayer_values if self.player_vector(value) is not None),
            "allplayersWithWeapons": sum(1 for value in allplayer_values if isinstance(value.get("weapons"), dict) and value.get("weapons")),
            "droppedWeaponCount": dropped_count,
        }

    def clean_weapon_name(self, value: str) -> str:
        key = value.lower().replace("weapon_", "").replace("item_", "").strip()
        return WEAPON_NAMES.get(key, key.replace("_", " ").title()) if key else ""

    def to_number(self, value: Any, fallback: float) -> float:
        try:
            number = float(value)
            return number if math.isfinite(number) else fallback
        except (TypeError, ValueError):
            return fallback

    def clamp(self, value: float) -> float:
        return max(0.0, min(float(MAP_SIZE), float(value)))


def make_handler(extractor: CS2DataExtractor):
    class GSIRequestHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)

            try:
                payload = json.loads(body.decode("utf-8"))
                normalized = extractor.update_from_gsi(payload)
                self.send_json({"ok": True, "map": normalized.get("map"), "players": len(normalized.get("players", []))})
            except json.JSONDecodeError:
                self.send_json({"ok": False, "error": "invalid json"}, status=400)

        def do_GET(self):
            if self.path.startswith("/health"):
                self.send_json({"ok": True, "lastUpdate": extractor.last_update})
            elif self.path.startswith("/raw"):
                self.send_json(extractor.get_raw())
            else:
                self.send_json(extractor.get_latest())

        def send_json(self, payload: Dict[str, Any], status: int = 200):
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[GSI] {self.address_string()} {fmt % args}")

    return GSIRequestHandler


def start_http_server(
    extractor: CS2DataExtractor,
    host: Optional[str] = None,
    port: Optional[int] = None,
) -> ThreadingHTTPServer:
    listen_host = host or extractor.host
    listen_port = port or extractor.port
    server = ThreadingHTTPServer((listen_host, listen_port), make_handler(extractor))
    print(f"CS2 GSI receiver listening on http://{listen_host}:{listen_port}/gsi")
    server.serve_forever()
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Receive CS2 Game State Integration JSON.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--overviews", default="Config/map_overviews.json")
    args = parser.parse_args()

    extractor = CS2DataExtractor(host=args.host, port=args.port, overview_path=args.overviews)
    start_http_server(extractor)


if __name__ == "__main__":
    main()
