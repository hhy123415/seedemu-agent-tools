import sys
from pathlib import Path

if __package__ and "." in __package__:
    from ..map_objects import Building, BuildingAsset, Item, ItemAsset, Road, Rotation, Transform
    from ..world_map import WorldMap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from map_objects import Building, BuildingAsset, Item, ItemAsset, Road, Rotation, Transform
    from world_map import WorldMap


def build_map() -> WorldMap:
    roads = Road.generate_roads(
        intersections=6, road_width=8, seed=42,
        description="路面铺着灰色石砖。",
    )
    buildings = Building.generate_buildings(
        roads,
        assets=[
            BuildingAsset("咖啡馆", width=8, depth=6, max_count=2, description="沿街的窗边摆着几张小桌。"),
            BuildingAsset("书店", width=6, depth=8, description="橱窗里陈列着新到的书。"),
            BuildingAsset("住宅楼", width=12, depth=10, description="一排阳台朝向街道。"),
        ],
        setback=2, gap=3, junction_margin=5, seed=42,
    )
    bench = Item(
        id="cafe_bench",
        name="bench_model_free",
        description="咖啡馆门前的一张长椅，可供路人歇脚。",
        asset_path="/Game/Fab/Bench_Model_Free/bench_model_free/StaticMeshes/bench_model_free.bench_model_free",
        transform=Transform(
            base_center=(5.10277, 19.88972, 0.0),
            rotation=Rotation(pitch=0.0, yaw=-180.0, roll=0.0),
            scale=(1.0, 1.0, 1.0),
        ),
    )
    items = Item.generate_items(
        roads, buildings, existing=[bench], seed=42,
        assets=[
            ItemAsset("街边长椅", count=8, radius=1.2, asset_path=bench.asset_path, description="供行人休息的长椅。"),
            ItemAsset("行道树", count=12, radius=0.9, description="枝叶在路边投下一片树荫。"),
            ItemAsset("口袋书", count=5, radius=0.2, pickable=True, description="一本可以随身携带的小书。"),
        ],
    )
    return WorldMap(name="随机街区", roads=roads, buildings=buildings, items=[bench, *items])


if __name__ == "__main__":
    world = build_map()
    output = Path(__file__).with_name("map.json")
    world.save(output)
    print(f"已生成 {output.resolve()}")
