from dataclasses import dataclass, field
from math import isfinite
from typing import TYPE_CHECKING

from .transform import Vector3
from .item import Item
from .road import Road

if TYPE_CHECKING:
    from ..world_map import WorldMap


def format_coords(point: Vector3) -> str:
    return "(" + ", ".join(str(value).removesuffix(".0") for value in point) + ")"


@dataclass
class Player:
    name: str
    location_id: str | None = None
    position: Vector3 | None = None
    look_radius: float = 10
    inventory: list[Item] = field(default_factory=list)

    def __post_init__(self):
        if not isfinite(self.look_radius) or self.look_radius < 0:
            raise ValueError("观察半径必须是非负的有限数值。")
        if self.position is not None:
            if len(self.position) != 3 or not all(isfinite(v) for v in self.position):
                raise ValueError("玩家位置必须包含三个有限坐标。")
            self.position = tuple(self.position)

    def move(self, position: Vector3, world: "WorldMap") -> str:
        if len(position) != 3 or not all(isfinite(v) for v in position):
            raise ValueError("移动需要三个有限坐标。")
        place = world.place_at(position)
        self.position = tuple(position)
        self.location_id = place.id if place else None
        return self.look(world)

    def look(self, world: "WorldMap") -> str:
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        place = world.place_at(self.position)
        lines = [f"当前地点：{place.name if place else '未命名地点'}"]
        if place and place.description:
            lines.append(place.description)
        lines.extend([f"坐标 {format_coords(self.position)} {world.unit}", f"周围 {self.look_radius:g} {world.unit}："])
        nearby = world.nearby_objects(self.position, self.look_radius)
        for distance, kind, obj in nearby:
            if isinstance(obj, Road):
                location = f"起点 {format_coords(obj.start)}，终点 {format_coords(obj.end)}"
            else:
                location = f"底面中心 {format_coords(obj.transform.base_center)}"
            label = obj.name
            if isinstance(obj, Item):
                label = f"{obj.name}（{obj.id}，{'可拾取' if obj.pickable else '固定'}）"
            lines.append(f"{kind} · {label}｜{location}｜最近距离 {distance:.1f} {world.unit}")
        if not nearby:
            lines.append("范围内没有道路、建筑或物品。")
        return "\n".join(lines)

    def inspect(self, item_id: str, world: "WorldMap") -> str:
        for item in self.inventory:
            if item.id == item_id:
                return f"{item.name}：{item.description or '暂无描述。'}"
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        for _, _, obj in world.nearby_objects(self.position, self.look_radius):
            if isinstance(obj, Item) and obj.id == item_id:
                return f"{obj.name}：{obj.description or '暂无描述。'}"
        return f"观察范围内找不到物品 {item_id}。"

    def pickup(self, item_id: str, world: "WorldMap") -> str:
        if any(item.id == item_id for item in self.inventory):
            return "这件物品已经在背包里。"
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        for _, _, item in world.nearby_objects(self.position, 1.5):
            if isinstance(item, Item) and item.id == item_id:
                if not item.pickable:
                    return f"{item.name}是固定物品，无法拾取。"
                world.items.remove(item)
                self.inventory.append(item)
                return f"已拾取 {item.name}（{item.id}）。"
        return f"身边 1.5 {world.unit} 内找不到物品 {item_id}。"

    MOVE_USAGE = "请输入三个有限坐标，例如 move 10 18 0。"

    @staticmethod
    def move_target(words):
        if len(words) != 2:
            raise ValueError(Player.MOVE_USAGE)
        x, y, z = map(float, words[1].replace(",", " ").replace("，", " ").split())
        if not all(isfinite(n) for n in (x, y, z)):
            raise ValueError(Player.MOVE_USAGE)
        return x, y, z

    def execute(self, command: str, world: "WorldMap") -> str:
        words = command.split(maxsplit=1)
        if words and words[0].lower() == "look" and len(words) == 1:
            return self.look(world)
        if words and words[0].lower() == "inventory" and len(words) == 1:
            return "背包：" + ("、".join(f"{i.name}（{i.id}）" for i in self.inventory) or "空")
        if words and words[0].lower() in ("inspect", "get"):
            action = words[0].lower()
            item_id = words[1].strip() if len(words) == 2 else ""
            if not item_id:
                return f"请输入 {action} 物品ID。"
            if action == "get":
                return self.pickup(item_id, world)
            return self.inspect(item_id, world)
        if words and words[0].lower() == "move":
            try:
                return self.move(self.move_target(words), world)
            except ValueError:
                return self.MOVE_USAGE
        return "可用命令：look、move x y z、inspect 物品ID、get 物品ID、inventory。"
