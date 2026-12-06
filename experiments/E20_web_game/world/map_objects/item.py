import random
from dataclasses import dataclass
from math import atan2, degrees, dist, hypot, isfinite
from typing import Sequence

from .building import Building
from .road import Road
from .transform import Rotation, Transform


@dataclass(frozen=True)
class ItemAsset:
    name: str
    count: int
    radius: float  # reserved ground radius in map units
    pickable: bool = False
    asset_path: str | None = None
    description: str | None = None

    def __post_init__(self):
        if type(self.count) is not int or self.count < 0:
            raise ValueError("物品数量必须是非负整数。")
        if not isfinite(self.radius) or self.radius <= 0:
            raise ValueError("物品占地半径必须是正的有限数值。")


def _distance_to_outline(x, y, outline):
    """XY distance to a filled polygon (or a single anchor on legacy maps)."""
    inside = False
    distance = float("inf")
    ax, ay = outline[-1]
    for bx, by in outline:
        dx, dy = bx - ax, by - ay
        squared = dx * dx + dy * dy
        t = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / squared)) if squared else 0
        distance = min(distance, hypot(x - ax - t * dx, y - ay - t * dy))
        if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
            inside = not inside
        ax, ay = bx, by
    return 0 if inside else distance


@dataclass
class Item:
    """A placed item with an optional reference to a UE asset."""

    id: str
    name: str
    transform: Transform
    asset_path: str | None = None
    description: str | None = None
    pickable: bool = False

    def __post_init__(self):
        if type(self.pickable) is not bool:
            raise ValueError("pickable 必须是布尔值。")

    @classmethod
    def generate_items(
        cls, roads: list[Road], buildings: list[Building], assets: list[ItemAsset], *,
        existing: Sequence["Item"] = (), seed: int | None = None,
    ) -> list["Item"]:
        """Place new items along street edges, reserving space around existing anchors."""
        rng = random.Random(seed)
        segments = []
        outlines = [b.outline_xy() or [b.transform.base_center[:2]] for b in buildings]
        for road in roads:
            x, y, _ = road.start
            ex, ey, _ = road.end
            length = hypot(ex - x, ey - y)
            if not length:
                continue
            ux, uy = (ex - x) / length, (ey - y) / length
            nx, ny = -uy * road.width / 2, ux * road.width / 2
            outlines.append([(x + nx, y + ny), (ex + nx, ey + ny),
                             (ex - nx, ey - ny), (x - nx, y - ny)])
            segments.append((road, length, ux, uy))
        if not segments:
            return []

        occupied = [(item.transform.base_center[:2], 1.0) for item in existing]
        used_ids = {obj.id for group in (roads, buildings, existing) for obj in group}
        pending = [asset for asset in assets for _ in range(asset.count)]
        rng.shuffle(pending)
        items = []
        number = 1
        for asset in pending:
            for _ in range(64):  # Keep crowded maps bounded when a type cannot fit.
                road, length, ux, uy = rng.choice(segments)
                if length < 2 * asset.radius:
                    continue
                along = rng.uniform(asset.radius, length - asset.radius)
                side = rng.choice((-1, 1))
                offset = side * (road.width / 2 + asset.radius + rng.uniform(0.2, 2))
                x = road.start[0] + ux * along - uy * offset
                y = road.start[1] + uy * along + ux * offset
                if any(_distance_to_outline(x, y, poly) < asset.radius for poly in outlines):
                    continue
                if any(dist((x, y), center) < asset.radius + radius for center, radius in occupied):
                    continue
                z = road.start[2] + along / length * (road.end[2] - road.start[2])
                facing = degrees(atan2(-side * ux, side * uy))
                pose = Transform((x, y, z), Rotation(yaw=facing))
                while f"item_{number}" in used_ids:
                    number += 1
                items.append(cls(f"item_{number}", asset.name, pose, asset.asset_path,
                                 asset.description, pickable=asset.pickable))
                number += 1
                occupied.append(((x, y), asset.radius))
                break
        return items
