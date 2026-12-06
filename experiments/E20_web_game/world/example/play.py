import argparse
import json
import sys
from collections import deque
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from string import Template
from threading import Lock, Thread
from urllib.parse import parse_qs
from xml.etree import ElementTree as ET

if __package__ and "." in __package__:
    from ..world_map import Player, Road, WorldMap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from world_map import Player, Road, WorldMap


if __package__:
    from .observer import Handler as ResponseHandler, observer_handler
else:
    from observer import Handler as ResponseHandler, observer_handler


def load_game(path: Path):
    world = WorldMap.load(path)
    places = {}
    for place in [*world.roads, *world.buildings]:
        if place.id in places:
            raise ValueError(f"地点 ID 重复：{place.id}")
        places[place.id] = place
    if world.player is None and not places:
        spawn = world.items[0].transform.base_center if world.items else (0, 0, 0)
        player = Player("玩家", position=spawn)
    else:
        player = world.player or Player("玩家", next(iter(places)))
    position = player.position
    if position is None:
        if player.location_id not in places:
            raise ValueError(f"请指定初始坐标或有效地点：{player.location_id}")
        place = places[player.location_id]
        position = place.midpoint if isinstance(place, Road) else place.transform.base_center
    player.move(position, world)
    world.player = player
    return world, player


def render_map(world: WorldMap, position) -> str:
    return render_players_map(world, [("玩家位置", position)])


def render_players_map(world: WorldMap, markers) -> str:
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "class": "street-map",
                             "role": "img", "aria-label": "道路、建筑、物品与玩家位置的 XY 俯视图"})
    # World +Y points up on the map.
    layer = ET.SubElement(svg, "g", transform="scale(1 -1)")
    roads = ET.SubElement(layer, "g", {"class": "roads"})
    centers = ET.SubElement(layer, "g", {"class": "centerlines", "pointer-events": "none"})
    points = [position[:2] for _, position in markers]
    for road in world.roads:
        x1, y1, _ = road.start
        x2, y2, _ = road.end
        line = dict(x1=str(x1), y1=str(y1), x2=str(x2), y2=str(y2))
        segment = ET.SubElement(roads, "line", line, **{"stroke-width": str(road.width)})
        ET.SubElement(segment, "title").text = road.name
        ET.SubElement(centers, "line", line)
        half = road.width / 2
        points.extend([(min(x1, x2) - half, min(y1, y2) - half),
                       (max(x1, x2) + half, max(y1, y2) + half)])

    buildings = ET.SubElement(layer, "g", {"class": "buildings"})
    for building in world.buildings:
        corners = building.outline_xy()
        if corners:
            shape = ET.SubElement(buildings, "polygon", points=" ".join(f"{x},{y}" for x, y in corners))
            points.extend(corners)
        else:
            x, y, _ = building.transform.base_center
            shape = ET.SubElement(buildings, "circle", cx=str(x), cy=str(y), r="1")
            points.append((x, y))
        ET.SubElement(shape, "title").text = building.name

    items = ET.SubElement(layer, "g", {"class": "items"})
    for item in world.items:
        x, y, z = item.transform.base_center
        if item.pickable:
            shape = ET.SubElement(items, "path", {"class": "pickable", "d": f"M {x} {y+1.2} l 1.2 -1.2 -1.2 -1.2 -1.2 1.2 Z"})
        else:
            shape = ET.SubElement(items, "circle", {"class": "fixed-item", "cx": str(x), "cy": str(y), "r": "0.95"})
        ET.SubElement(shape, "title").text = f"{item.name}（{item.id}） · ({x:g}, {y:g}, {z:g})"
        points.extend([(x-1.2, y-1.2), (x+1.2, y+1.2)])

    xs, ys = zip(*points)
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    padding = max(3, max(width, height) * 0.06)
    svg.set("viewBox", f"{min(xs)-padding} {-max(ys)-padding} {width+2*padding} {height+2*padding}")
    for name, position in markers:
        marker = ET.SubElement(layer, "circle", {"class": "player-marker", "cx": str(position[0]),
                                                 "cy": str(position[1]), "r": str(padding * 0.23)})
        ET.SubElement(marker, "title").text = name
    return ET.tostring(svg, encoding="unicode")


def game_handler(path: Path):
    world, player = load_game(path)
    page = Template(Path(__file__).with_name("play.html").read_text(encoding="utf-8"))
    history = deque([("look", player.look(world))], maxlen=30)
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            with lock:
                entries = list(history)
                street_map = render_map(world, player.position)
            log = "".join(
                f"<li><code>{escape(command)}</code><p>{escape(reply)}</p></li>"
                for command, reply in entries
            )
            body = page.substitute(name=escape(world.name), player=escape(player.name),
                                   log=log, street_map=street_map).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/command":
                self.send_error(404)
                return
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError
                form = parse_qs(self.rfile.read(length).decode("utf-8"))
                command = form["command"][0].strip()
                if not 0 < len(command) <= 256:
                    raise ValueError
            except (ValueError, KeyError):
                self.send_error(400)
                return
            with lock:
                history.append((command, player.execute(command, world)))
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return Handler


class AgentGame:
    def __init__(self, map_path, roster):
        self.world, spawn = load_game(map_path)
        self.world.player = None
        self.players = {}
        self.addresses = {}
        for entry in roster:
            identity = entry["id"]
            address = str(IPv4Address(entry["address"]))
            if not identity or identity in self.players or address in self.addresses:
                raise ValueError("Each agent needs a unique identity and address")
            self.addresses[address] = identity
            self.players[identity] = Player(entry["name"], location_id=spawn.location_id,
                                            position=spawn.position, look_radius=spawn.look_radius)
        if not self.players:
            raise ValueError("An agent roster is required")
        self.actions = deque(maxlen=100)
        self.lock = Lock()

    def execute(self, identity, command):
        with self.lock:
            player = self.players[identity]
            result = player.execute(command, self.world)
            self.actions.append({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "id": identity, "name": player.name, "command": command, "result": result})
            return {"result": result, "position": player.position}

    def snapshot(self):
        with self.lock:
            agents = [{"id": identity, "name": p.name, "position": p.position,
                       "inventory": [item.name for item in p.inventory]} for identity, p in self.players.items()]
            return {"world": self.world.name, "unit": self.world.unit, "agents": agents,
                    "actions": list(self.actions),
                    "map": render_players_map(self.world, [(p.name, p.position) for p in self.players.values()])}


def command_handler(game):
    class Commands(ResponseHandler):
        def do_POST(self):
            if self.path != "/command":
                self.send_error(404)
                return
            identity = game.addresses.get(self.client_address[0])
            if identity is None:
                self.send_error(403)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
                command = payload["command"]
                if not isinstance(command, str) or not 0 < len(command.strip()) <= 256:
                    raise ValueError
            except (KeyError, ValueError, TypeError):
                self.send_error(400)
                return
            self.respond_json(game.execute(identity, command.strip()))

    return Commands


def main():
    parser = argparse.ArgumentParser(description="启动文字地图游戏")
    parser.add_argument("--map", type=Path, default=Path(__file__).with_name("map.json"))
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--agents", type=Path, help="多人模式的 Agent 名册，包含 id、name 和 address")
    parser.add_argument("--observer-port", type=int, default=8090)
    args = parser.parse_args()
    if args.agents is None:
        with ThreadingHTTPServer((args.bind, args.port), game_handler(args.map)) as server:
            print(f"游戏页面：http://{args.bind}:{server.server_port}/", flush=True)
            server.serve_forever()
        return
    game = AgentGame(args.map, json.loads(args.agents.read_text()))
    with ThreadingHTTPServer((args.bind, args.port), command_handler(game)) as commands, \
         ThreadingHTTPServer((args.bind, args.observer_port), observer_handler(game)) as observer:
        thread = Thread(target=commands.serve_forever, daemon=True)
        thread.start()
        try:
            print(f"观察页面：http://{args.bind}:{observer.server_port}/", flush=True)
            observer.serve_forever()
        finally:
            commands.shutdown()
            thread.join()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
