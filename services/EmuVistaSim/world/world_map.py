import json
from dataclasses import asdict, dataclass, field
from math import dist, isclose
from pathlib import Path


if __package__:
    from .map_objects import Building, Item, Player, Road, RoadSurface, Rotation, Transform, Vector3
else:
    from map_objects import Building, Item, Player, Road, RoadSurface, Rotation, Transform, Vector3


@dataclass
class WorldMap:
    name: str
    unit: str = "m"
    roads: list[Road] = field(default_factory=list)
    buildings: list[Building] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    player: Player | None = None
    road_surfaces: list[RoadSurface] | None = None

    @classmethod
    def load(cls, path: Path) -> "WorldMap":
        data = json.loads(path.read_text(encoding="utf-8"))

        def placed_object(model, record):
            fields = record.copy()
            fields.pop("size", None)  # Legacy maps included explicit bounds.
            if model is Item:
                fields.pop("kind", None)  # Older maps may include an item category.
            transform = fields.pop("transform", None)
            if transform is None:
                transform = fields.pop("pose", None)
            if transform is None:
                transform = {"base_center": fields.pop("base_center"), "rotation": fields.pop("rotation", {})}
            return model(**fields, transform=Transform(
                base_center=tuple(transform["base_center"]),
                rotation=Rotation(**transform.get("rotation", {})),
                scale=tuple(transform.get("scale", (1.0, 1.0, 1.0))),
            ))

        player = None
        if data.get("player") is not None:
            player_fields = data["player"].copy()
            inventory = [placed_object(Item, record) for record in player_fields.pop("inventory", [])]
            player = Player(**player_fields, inventory=inventory)
        return cls(
            name=data["name"], unit=data.get("unit", "m"),
            roads=[Road(**record) for record in data.get("roads", [])],
            road_surfaces=([RoadSurface(**record) for record in data["road_surfaces"]]
                           if "road_surfaces" in data else None),
            buildings=[placed_object(Building, record) for record in data.get("buildings", [])],
            items=[placed_object(Item, record) for record in data.get("items", [])],
            player=player,
        )

    def place_at(self, position: Vector3) -> Building | Road | None:
        """Find a building at its anchor or a road under the given point."""
        for building in self.buildings:
            if dist(position, building.transform.base_center) <= 1e-9:
                return building
        for road in self.roads:
            if road.distance_to(position) <= 1e-9:
                return road
        return None

    def nearby(self, position: Vector3, radius: float) -> list[tuple[float, str, str]]:
        return [(distance, kind, obj.name) for distance, kind, obj in self.nearby_objects(position, radius)]

    def nearby_objects(self, position: Vector3, radius: float) -> list[tuple[float, str, Road | Building | Item]]:
        matches = []
        for kind, objects in (("道路", self.roads), ("建筑", self.buildings), ("物品", self.items)):
            for obj in objects:
                if isinstance(obj, Road):
                    distance = obj.distance_to(position)
                else:
                    distance = dist(position, obj.transform.base_center)
                if distance <= radius or isclose(distance, radius, rel_tol=0, abs_tol=1e-9):
                    matches.append((distance, kind, obj))
        return sorted(matches, key=lambda match: match[0])

    def save(self, path: str | Path) -> None:
        data = asdict(self, dict_factory=lambda pairs: {k: v for k, v in pairs if v is not None})
        content = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content + "\n", encoding="utf-8")
