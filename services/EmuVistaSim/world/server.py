import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from math import dist, isfinite
from pathlib import Path
from secrets import compare_digest
from threading import Event, Lock, Thread
from time import monotonic
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from xml.etree import ElementTree as ET

if __package__:
    from .world_map import Player, Road, WorldMap
else:
    from world_map import Player, Road, WorldMap


class ResponseHandler(BaseHTTPRequestHandler):
    def respond(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, data):
        self.respond(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), "application/json")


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

    xs, ys = zip(*(points or [(0, 0)]))
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    padding = max(3, max(width, height) * 0.06)
    svg.set("viewBox", f"{min(xs)-padding} {-max(ys)-padding} {width+2*padding} {height+2*padding}")
    for name, position in markers:
        marker = ET.SubElement(layer, "circle", {"class": "player-marker", "cx": str(position[0]),
                                                 "cy": str(position[1]), "r": str(padding * 0.23)})
        ET.SubElement(marker, "title").text = name
    return ET.tostring(svg, encoding="unicode")


class UEPositions:
    """Hand a bounded position request to the connected UE bridge and await its reply."""
    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.walks = {}
        self.active = {}
        self.last_seen = float("-inf")

    def position(self, identity, target):
        call_id = uuid4().hex
        ready = Event()
        job = {"id": call_id, "agent": identity, "target": target}
        with self.lock:
            if monotonic() - self.last_seen > 3:
                raise ConnectionError("UE 场景尚未连接，请在 EmuvistaSim 中开始 Play。")
            self.pending[call_id] = entry = {"job": job, "ready": ready, "sent": False,
                                             "deadline": monotonic() + 8}
        try:
            if not ready.wait(8):
                raise TimeoutError("UE 未及时确认坐标。重新连接后请用 look 查询实际位置。")
            if "error" in entry:
                raise ConnectionError(entry["error"])
            return entry["position"], entry.get("movement", {})
        finally:
            with self.lock:
                self.pending.pop(call_id, None)

    def exchange(self, replies):
        positions = {}
        with self.lock:
            self.last_seen = monotonic()
            for reply in replies:
                call_id = reply["id"]
                point = reply.get("position")
                valid = (isinstance(point, list) and len(point) == 3 and
                         all(type(n) in (int, float) and isfinite(n) for n in point))
                status = reply.get("movement_status")
                if reply.get("progress"):
                    walk = self.walks.get(call_id)
                    if (valid and walk and self.active.get(walk["agent"]) == call_id and
                            status in ("walking", "arrived", "blocked", "interrupted")):
                        walk.update(status=status, position=point)
                        positions[walk["agent"]] = tuple(point)
                        if status != "walking":
                            self.active.pop(walk["agent"])
                    continue
                entry = self.pending.get(call_id)
                if not entry or not entry["sent"] or entry["ready"].is_set():
                    continue
                has_target = entry["job"]["target"] is not None
                if valid and (not has_target or status in ("walking", "arrived")):
                    entry["position"] = tuple(point)
                    if has_target:
                        agent = entry["job"]["agent"]
                        previous = self.active.pop(agent, None)
                        if previous:
                            self.walks[previous].update(status="superseded", position=point)
                        self.walks[call_id] = {"agent": agent, "target": entry["job"]["target"],
                                               "status": status, "position": point}
                        if status == "walking":
                            self.active[agent] = call_id
                        entry["movement"] = {"movement_id": call_id, "movement_status": status,
                                             "target": entry["job"]["target"]}
                        if len(self.walks) > 1024 + len(self.active):
                            oldest = next(k for k, v in self.walks.items() if v["status"] != "walking")
                            del self.walks[oldest]
                else:
                    entry["error"] = str(reply.get("error") or "UE 未返回有效坐标。")[:512]
                entry["ready"].set()
            for entry in self.pending.values():
                if not entry["sent"] and monotonic() < entry["deadline"]:
                    entry["sent"] = True
                    return {"jobs": [entry["job"]], "tracking": dict(self.active)}, positions
            return {"jobs": [], "tracking": dict(self.active)}, positions

    def history(self):
        with self.lock:
            return {key: dict(walk) for key, walk in self.walks.items()}


class AgentGame:
    def __init__(self, map_path, roster, ue_key=None):
        self.ue_key = ue_key
        self.ue = UEPositions() if ue_key else None
        self.player_locks = {}
        self.world, self.default_spawn = load_game(map_path)
        self.world.player = None
        self.players = {}
        self.session = str(uuid4())
        self.appearances = {}
        self.addresses = {}
        self.profiles = {}
        for entry in roster:
            identity = entry["id"]
            address = str(IPv4Address(entry["address"]))
            if not identity or identity in self.profiles or address in self.addresses:
                raise ValueError("Each agent needs a unique identity and address")
            point = entry.get("spawn_position")
            if point is not None and (not isinstance(point, list) or len(point) != 3 or
                                      not all(type(n) in (float, int) and isfinite(n) for n in point)):
                raise ValueError(f"Invalid spawn_position for {identity}")
            if "mesh_path" in entry and not (isinstance(entry["mesh_path"], str) and
                                             entry["mesh_path"].startswith("/Game/")):
                raise ValueError(f"Invalid mesh_path for {identity}")
            self.addresses[address] = identity
            self.profiles[identity] = entry
        self.lock = Lock()

    def automatic_spawn(self):
        # Reserve explicitly configured positions even before those residents arrive.
        occupied = [p["spawn_position"] for p in self.profiles.values() if p.get("spawn_position")]
        occupied.extend(a["spawn_position"] for a in self.appearances.values())

        def available(point):
            return all(dist(point, other) >= 1.99 for other in occupied)

        origin = self.default_spawn.position
        if available(origin):
            return origin
        for road in self.world.roads:
            length = dist(road.start, road.end)
            # Walk outwards from the midpoint along the actual 3-D centerline.
            for step in range(1, int(length / 4) + 1):
                for sign in (1, -1):
                    fraction = 0.5 + sign * 2 * step / length
                    point = tuple(a + fraction * (b - a) for a, b in zip(road.start, road.end))
                    if available(point):
                        return point
            if available(road.midpoint):
                return road.midpoint
        # A map may have no roads, or every road slot may be occupied.
        x, y, z = origin
        while not available((x, y, z)):
            x += 2
        return (x, y, z)

    def _ensure_player(self, identity):
        if identity not in self.players:
            profile = self.profiles[identity]
            point = tuple(profile.get("spawn_position") or self.automatic_spawn())
            player = Player(profile["name"], look_radius=self.default_spawn.look_radius)
            player.move(point, self.world)
            appearance = {"id": identity, "name": player.name, "spawn_position": point}
            if profile.get("mesh_path"):
                appearance["mesh_path"] = profile["mesh_path"]
            self.player_locks[identity] = Lock()
            self.players[identity] = player
            self.appearances[identity] = appearance
        return self.players[identity]

    def identify(self, address, authorization):
        if authorization is None:
            return self.addresses.get(address)
        scheme, _, token = authorization.partition(" ")
        try:
            key = UUID(token)
        except ValueError:
            return None
        if scheme.lower() != "bearer" or key.version != 4:
            return None
        # The public avatar ID cannot be used as its command credential.
        return str(uuid5(NAMESPACE_URL, f"emuvista:e20:join:{key}"))

    def join(self, address, authorization=None, name=None):
        identity = self.identify(address, authorization)
        if identity is None:
            raise ValueError("Unlisted agents need an Authorization: Bearer <private UUIDv4> header")
        with self.lock:
            if identity not in self.profiles:
                if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
                    raise ValueError("A new agent must provide a name")
                self.profiles[identity] = {"name": name.strip()}
            self._ensure_player(identity)
            return self.appearances[identity]

    def avatars(self):
        with self.lock:
            return {"session": self.session, "ue_commands": self.ue is not None, "walk_commands": self.ue is not None, "agents": [
                {**avatar, "position": self.players[identity].position}
                for identity, avatar in self.appearances.items()]}

    def execute(self, identity, command):
        with self.lock:
            player = self._ensure_player(identity)
            player_lock = self.player_locks[identity]
        with player_lock:
            words = command.split(maxsplit=1)
            action = words[0].lower()
            target = None
            if self.ue and action == "move":
                try:
                    target = Player.move_target(words)
                except ValueError:
                    return {"result": Player.MOVE_USAGE, "position": player.position}
            read_position = (action == "look" and len(words) == 1 or
                             action in ("get", "inspect") and len(words) == 2)
            point, movement = None, {}
            if self.ue and (target is not None or read_position):
                point, movement = self.ue.position(identity, target)
            with self.lock:
                if point is not None:
                    report = player.move(point, self.world)
                    if movement:
                        state = "已开始步行前往" if movement["movement_status"] == "walking" else "已到达"
                        return {"result": f"{state} {target} m。", "position": point, **movement}
                    if action in ("move", "look"):
                        return {"result": report, "position": point}
                result = player.execute(command, self.world)
                return {"result": result, "position": player.position}

    def snapshot(self):
        with self.lock:
            agents = [{"id": identity, "name": p.name, "position": p.position,
                       "inventory": [item.name for item in p.inventory]} for identity, p in self.players.items()]
            return {"world": self.world.name, "unit": self.world.unit, "agents": agents,
                    "map": render_players_map(self.world, [(p.name, p.position) for p in self.players.values()])}


def state_handler(game):
    class State(ResponseHandler):
        def log_request(self, code="-", size="-"):
            if self.path != "/api/ue/exchange" or code != 200:
                super().log_request(code, size)

        def do_POST(self):
            if self.path != "/api/ue/exchange" or game.ue is None:
                self.send_error(404)
                return
            if not compare_digest(self.headers.get("Authorization", "").encode(),
                                  b"Bearer " + game.ue_key.encode()):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 128 * 1024:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if body["session"] != game.session:
                    self.send_error(409)
                    return
                if body.get("walking") is not True:
                    self.send_error(409, "A walking-capable UE bridge is required")
                    return
                replies = body["replies"]
                if not isinstance(replies, list) or not all(
                        isinstance(r, dict) and isinstance(r.get("id"), str) for r in replies):
                    raise ValueError
                with game.lock:
                    batch, positions = game.ue.exchange(replies)
                    for identity, point in positions.items():
                        game.players[identity].position = point
            except (ValueError, TypeError, KeyError, OverflowError):
                self.send_error(400)
                return
            self.respond_json(batch)

        def do_GET(self):
            if self.path == "/api/agents":
                self.respond_json(game.avatars())
            elif self.path == "/api/movements" and game.ue:
                self.respond_json(game.ue.history())
            elif self.path == "/api/state":
                self.respond_json(game.snapshot())
            else:
                self.send_error(404)

    return State


def command_handler(game):
    class Commands(ResponseHandler):
        def do_POST(self):
            if self.path == "/join":
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= 4096:
                        raise ValueError("Invalid request size")
                    payload = json.loads(self.rfile.read(size)) if size else {}
                    if not isinstance(payload, dict):
                        raise ValueError("Expected a JSON object")
                    appearance = game.join(self.client_address[0], self.headers.get("Authorization"),
                                           payload.get("name"))
                except (ValueError, TypeError) as exc:
                    self.send_error(400, explain=str(exc))
                    return
                self.respond_json(appearance)
                return
            if self.path != "/command":
                self.send_error(404)
                return
            identity = game.identify(self.client_address[0], self.headers.get("Authorization"))
            if identity not in game.profiles:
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
            try:
                result = game.execute(identity, command.strip())
            except (ConnectionError, TimeoutError) as exc:
                self.respond(json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                             "application/json", status=503)
                return
            self.respond_json(result)

    return Commands


def main():
    parser = argparse.ArgumentParser(description="启动文字地图游戏")
    parser.add_argument("--map", type=Path, default=Path(__file__).with_name("map.json"))
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--agents", type=Path, required=True, help="多人模式的 Agent 名册，包含 id、name 和 address")
    parser.add_argument("--state-port", "--observer-port", type=int, default=8090)
    parser.add_argument("--ue-key-file", type=Path, default=os.getenv("E20_UE_KEY_FILE"),
                        help="Require UE confirmation for spatial commands")
    args = parser.parse_args()
    key = args.ue_key_file.read_text().strip() if args.ue_key_file else None
    if args.ue_key_file and not key:
        parser.error("The UE bridge key file is empty")
    game = AgentGame(args.map, json.loads(args.agents.read_text()), ue_key=key)
    with ThreadingHTTPServer((args.bind, args.port), command_handler(game)) as commands, \
         ThreadingHTTPServer((args.bind, args.state_port), state_handler(game)) as state:
        thread = Thread(target=commands.serve_forever, daemon=True)
        thread.start()
        try:
            print(f"游戏状态接口：http://{args.bind}:{state.server_port}/api/state", flush=True)
            state.serve_forever()
        finally:
            commands.shutdown()
            thread.join()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
