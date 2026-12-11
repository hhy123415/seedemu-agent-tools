import random
from collections import Counter
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, isfinite, radians, sin

from .transform import Rotation, Transform
from .road import Road


@dataclass(frozen=True)
class BuildingAsset:
    """Unscaled footprint in map units; front_yaw is the local facade direction."""

    name: str
    width: float  # parallel to the street
    depth: float  # perpendicular to the street
    asset_path: str | None = None
    description: str | None = None
    front_yaw: float = 0  # degrees from the asset's local +X axis
    max_count: int | None = None  # per generated map

    def __post_init__(self):
        if not all(isfinite(value) and value > 0 for value in (self.width, self.depth)):
            raise ValueError("建筑的临街宽度和进深必须是正的有限数值。")
        if not isfinite(self.front_yaw):
            raise ValueError("素材的正面朝向必须是有限角度。")
        if self.max_count is not None and (type(self.max_count) is not int or self.max_count < 0):
            raise ValueError("建筑数量上限必须是非负整数或 None。")

    def footprint(self) -> list[list[float]]:
        """Ground corners relative to the base center, in unscaled asset axes."""
        angle = radians(self.front_yaw)
        c, s = cos(angle), sin(angle)
        return [[d * c - w * s, d * s + w * c]
                for d, w in ((-self.depth / 2, -self.width / 2), (self.depth / 2, -self.width / 2),
                             (self.depth / 2, self.width / 2), (-self.depth / 2, self.width / 2))]


@dataclass(frozen=True)
class _Footprint:
    """Rectangle in the XY plane with a unit axis (ux, uy) along its length."""

    x: float
    y: float
    ux: float
    uy: float
    half_length: float
    half_width: float

    def projected_radius(self, ax: float, ay: float) -> float:
        return (self.half_length * abs(self.ux * ax + self.uy * ay)
                + self.half_width * abs(-self.uy * ax + self.ux * ay))

    def conflicts(self, other: "_Footprint", clearance: float) -> bool:
        # A separating axis with sufficient clearance permits this placement.
        dx, dy = other.x - self.x, other.y - self.y
        for ax, ay in ((self.ux, self.uy), (-self.uy, self.ux),
                       (other.ux, other.uy), (-other.uy, other.ux)):
            separation = abs(dx * ax + dy * ay)
            required = self.projected_radius(ax, ay) + other.projected_radius(ax, ay) + clearance
            if separation + 1e-9 >= required:
                return False
        return True

    @classmethod
    def from_road(cls, road: Road) -> "_Footprint":
        dx, dy = road.end[0] - road.start[0], road.end[1] - road.start[1]
        length = hypot(dx, dy)
        if not isfinite(length) or length == 0 or not isfinite(road.width) or road.width <= 0:
            raise ValueError(f"道路 {road.id} 需要有效的水平长度和路宽。")
        x, y, _ = road.midpoint
        return cls(x, y, dx / length, dy / length, length / 2, road.width / 2)


@dataclass
class Building:
    """A building positioned and rotated about the center of its base."""

    id: str
    name: str
    transform: Transform
    asset_path: str | None = None
    description: str | None = None
    footprint: list[list[float]] | None = None

    def outline_xy(self) -> list[tuple[float, float]]:
        """Project the transformed base onto the map's XY plane."""
        x, y, _ = self.transform.base_center
        sx, sy, _ = self.transform.scale
        rotation = self.transform.rotation
        pitch, yaw, roll = map(radians, (rotation.pitch, rotation.yaw, rotation.roll))
        outline = []
        for u, v in self.footprint or ():
            dx = u * sx * cos(pitch) + v * sy * sin(roll) * sin(pitch)
            dy = v * sy * cos(roll)
            outline.append((x + dx * cos(yaw) - dy * sin(yaw), y + dx * sin(yaw) + dy * cos(yaw)))
        return outline

    @classmethod
    def generate_buildings(
        cls, roads: list[Road], assets: list[BuildingAsset], *,
        setback: float = 2, gap: float = 3, junction_margin: float = 5, seed: int | None = None,
    ) -> list["Building"]:
        """Fill street frontages with randomly chosen buildings facing their road."""
        if not all(isfinite(v) and v >= 0 for v in (setback, gap, junction_margin)):
            raise ValueError("建筑退距、楼间距和路口预留距离必须是非负的有限数值。")
        if not assets:
            return []
        rng = random.Random(seed)
        surfaces = [_Footprint.from_road(road) for road in roads]
        occupied = []
        buildings = []
        placed_counts = Counter()
        used_ids = {road.id for road in roads}
        number = 1
        for road, surface in zip(roads, surfaces):
            length = surface.half_length * 2
            for side in (-1, 1):
                nx, ny = -side * surface.uy, side * surface.ux
                facing = degrees(atan2(-ny, -nx))
                cursor = junction_margin  # near edge of the next frontage
                while True:
                    candidates = [
                        asset for asset in assets
                        if cursor + asset.width <= length - junction_margin
                        and (asset.max_count is None or placed_counts[asset] < asset.max_count)
                    ]
                    if not candidates:
                        break
                    rng.shuffle(candidates)
                    for asset in candidates:
                        along = cursor + asset.width / 2
                        offset = surface.half_width + setback + asset.depth / 2
                        x = road.start[0] + surface.ux * along + nx * offset
                        y = road.start[1] + surface.uy * along + ny * offset
                        footprint = _Footprint(x, y, surface.ux, surface.uy, asset.width / 2, asset.depth / 2)
                        if any(footprint.conflicts(r, setback) for r in surfaces):
                            continue
                        if any(footprint.conflicts(b, gap) for b in occupied):
                            continue
                        z = road.start[2] + (road.end[2] - road.start[2]) * along / length
                        transform = Transform((x, y, z), Rotation(yaw=(facing - asset.front_yaw) % 360))
                        while f"building_{number}" in used_ids:
                            number += 1
                        buildings.append(cls(f"building_{number}", asset.name, transform,
                                             asset_path=asset.asset_path, description=asset.description,
                                             footprint=asset.footprint()))
                        number += 1
                        occupied.append(footprint)
                        placed_counts[asset] += 1
                        cursor += asset.width + gap
                        break
                    else:
                        # Step past an obstruction and try again farther down the street.
                        cursor += min(asset.width for asset in candidates) / 2
        return buildings
