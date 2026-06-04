import argparse
import asyncio
import json
import math
import threading
import time
from typing import Any, Dict, Set

import websockets

from cs2_data_extractor import CS2DataExtractor, start_http_server


class CS2WebSocketServer:
    def __init__(self, extractor: CS2DataExtractor, demo: bool = False):
        self.extractor = extractor
        self.demo = demo
        self.clients: Set[Any] = set()
        self.started_at = time.time()

    async def register(self, websocket, path=None):
        self.clients.add(websocket)
        print(f"WebSocket client connected. Total: {len(self.clients)}")

        try:
            await websocket.send(json.dumps(self.current_payload()))
            async for message in websocket:
                await self.handle_client_message(websocket, message)
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            print(f"WebSocket client disconnected. Total: {len(self.clients)}")

    async def handle_client_message(self, websocket, message: str) -> None:
        if message == "ping":
            await websocket.send(json.dumps({"type": "pong", "time": int(time.time() * 1000)}))

    def current_payload(self) -> Dict[str, Any]:
        latest = self.extractor.get_latest()

        if latest.get("updatedAt") or not self.demo:
            return latest

        return self.demo_payload()

    def demo_payload(self) -> Dict[str, Any]:
        elapsed = time.time() - self.started_at
        players = []

        for index in range(10):
            team = "ct" if index < 5 else "t"
            base_x = 1575 if team == "ct" else 970
            base_y = 465 if team == "ct" else 2325
            angle = elapsed * 0.35 + index
            players.append(
                {
                    "id": f"{team}_{index}",
                    "name": f"{team.upper()} Player {index + 1}",
                    "team": team,
                    "x": base_x + math.cos(angle) * 180,
                    "y": base_y + math.sin(angle) * 180,
                    "angle": angle,
                    "health": 100,
                    "armor": 100,
                    "kills": index,
                    "deaths": 0,
                    "isAlive": True,
                    "weapons": [{"name": "M4A1-S" if team == "ct" else "AK-47", "type": "primary"}],
                    "activeWeapon": "M4A1-S" if team == "ct" else "AK-47",
                    "hasBomb": index == 5,
                }
            )

        carrier = players[5]
        return {
            "source": "python_demo",
            "updatedAt": int(time.time() * 1000),
            "players": players,
            "weapons": [
                {"id": "demo_drop_1", "name": "AWP", "x": 1220, "y": 1180, "ammo": 8, "position": "Mid"}
            ],
            "map": "de_dust2",
            "round": 1,
            "maxRounds": 30,
            "timeLeft": max(0, int(95 - elapsed % 95)),
            "phase": "LIVE",
            "ctScore": 0,
            "tScore": 0,
            "bomb": {
                "state": "carried",
                "carrierId": carrier["id"],
                "carrierName": carrier["name"],
                "x": carrier["x"],
                "y": carrier["y"],
            },
        }

    async def broadcaster(self, interval: float) -> None:
        while True:
            if self.clients:
                message = json.dumps(self.current_payload(), separators=(",", ":"))
                clients = list(self.clients)

                for client in clients:
                    try:
                        await client.send(message)
                    except websockets.exceptions.ConnectionClosed:
                        self.clients.discard(client)

            await asyncio.sleep(interval)

    async def start(self, host: str, port: int, interval: float) -> None:
        async with websockets.serve(self.register, host, port):
            print(f"Radar WebSocket listening on ws://{host}:{port}")
            print("Waiting for CS2 GSI data. Connect the HTML to the WebSocket URL above.")
            await self.broadcaster(interval)


def run_gsi_receiver(extractor: CS2DataExtractor, host: str, port: int) -> None:
    def start_receiver() -> None:
        try:
            start_http_server(extractor, host=host, port=port)
        except OSError as error:
            print(f"Could not listen for GSI on {host}:{port}: {error}")

    thread = threading.Thread(target=start_receiver, daemon=True)
    thread.start()


async def async_main() -> None:
    parser = argparse.ArgumentParser(description="Bridge CS2 GSI HTTP data to the radar WebSocket.")
    parser.add_argument("--ws-host", default="127.0.0.1")
    parser.add_argument("--ws-port", type=int, default=8765)
    parser.add_argument("--gsi-host", default="127.0.0.1")
    parser.add_argument("--gsi-port", type=int, default=8766)
    parser.add_argument(
        "--extra-gsi-port",
        action="append",
        type=int,
        default=[9271],
        help="Extra GSI port to listen on. Defaults to 9271 for existing Codex overlay config compatibility.",
    )
    parser.add_argument("--overviews", default="Config/map_overviews.json")
    parser.add_argument("--interval", type=float, default=0.1, help="Broadcast interval in seconds.")
    parser.add_argument("--demo", action="store_true", help="Broadcast demo data until CS2 sends GSI data.")
    args = parser.parse_args()

    extractor = CS2DataExtractor(host=args.gsi_host, port=args.gsi_port, overview_path=args.overviews)
    ports = []
    for port in [args.gsi_port, *args.extra_gsi_port]:
        if port not in ports:
            ports.append(port)

    for port in ports:
        run_gsi_receiver(extractor, host=args.gsi_host, port=port)

    server = CS2WebSocketServer(extractor=extractor, demo=args.demo)
    await server.start(host=args.ws_host, port=args.ws_port, interval=args.interval)


if __name__ == "__main__":
    asyncio.run(async_main())
