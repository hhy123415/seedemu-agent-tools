#!/usr/bin/env python3
"""Run E99 residents in the EmuVistaSim world with a read-only game state API."""

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from services.EmuVistaSim.world.map_objects import Building, BuildingAsset, Item, ItemAsset, Road
from services.EmuVistaSim.world.world_map import WorldMap

E99 = ROOT / 'experiments/E99_virtual_world_with_agents'
ASN = 171
GAME_IP = '10.171.0.78'
CLOCK_IP = '10.171.0.79'


def build_map() -> WorldMap:
    road_surfaces = []
    roads = Road.generate_roads(
        intersections=6, road_width=8, seed=42,
        description="路面铺着灰色石砖。", road_surfaces=road_surfaces,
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
    items = Item.generate_items(
        roads, buildings, seed=42,
        assets=[
            ItemAsset(
                "街边长椅", count=3, radius=1.2,
                asset_path="/Game/Fab/Bench_Model_Free/bench_model_free/StaticMeshes/bench_model_free.bench_model_free",
                description="供行人休息的长椅。",
            ),
        ],
    )
    return WorldMap(name="随机街区", roads=roads, buildings=buildings, items=items,
                    road_surfaces=road_surfaces)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--state-port', '--observer-port', type=int, default=8090,
                        help='Host port for the game state and avatar APIs')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env')
    parser.add_argument('--map', type=Path, default=HERE / 'map.json', help='Map for the built-in simulation server')
    parser.add_argument('--build-map', type=Path, nargs='?', const=HERE / 'map.json', metavar='PATH',
                        help='Generate the example map and exit (default path: map.json beside this script)')
    parser.add_argument('--world-dir', type=Path,
                        help='Mount a custom world directory in place of the packaged game')
    args = parser.parse_args()
    if args.build_map is not None:
        build_map().save(args.build_map)
        print(f'已生成 {args.build_map.resolve()}')
        return
    if not 1 <= args.state_port <= 65535:
        parser.error('--state-port must be between 1 and 65535')
    if not args.env_file.is_file():
        parser.error('Create .env from .env.example and set the model credentials.')
    compile_experiment(args)


def compile_experiment(args):
    from seedemu.compiler import Docker, Platform
    from seedemu.core import Binding, Filter
    from examples.H00_mini_internet import build_emulator
    from experiments.E15_socialmedia_domain_purchase.experiment import add_model_egress
    from services.EmuVistaSim import EmuVistaSim
    from services.AgentService import AgentService, ToolPackage
    from services.AgentService.runtime.emuvista_agent.launch import read_environment

    emu = build_emulator(topology='compact', service_asns=(ASN,))
    network = emu.getLayer('Base').getAutonomousSystem(ASN)
    game_service = EmuVistaSim()
    game = game_service.install('emuvistasim').setHostname(GAME_IP).enableHostAccess(args.state_port)
    if args.world_dir is not None:
        game.setWorldDirectory(args.world_dir)
    else:
        game.setMap(args.map)
    bridge_key = game.enableUEBridge()
    network.createHost('emuvistasim').joinNetwork('net0', address=GAME_IP)
    emu.addBinding(Binding('emuvistasim', filter=Filter(asn=ASN, nodeName='emuvistasim')))
    emu.addLayer(game_service)

    agents = AgentService(environment_file=args.env_file)
    agents.addToolsFrom(game).addToolPackage(ToolPackage('life', E99 / 'tools/life'))
    clock = network.createHost(agents.clock.vnode).joinNetwork('net0', address=CLOCK_IP)
    emu.addBinding(Binding(agents.clock.vnode, filter=Filter(asn=ASN, nodeName=clock.getName())))

    people = json.loads((E99 / 'people.json').read_text())['people']
    if len(people) > 175:
        raise ValueError('Resident addresses must fit in 10.171.0.80–254')
    roster = []
    for index, person in enumerate(people, 80):
        persona = {key: person[key] for key in ('id', 'name', 'background')}
        persona['instructions'] = ('You share a physical game world with other residents. Use game.command '
                                   'to observe it and choose your own activities based on what you find.')
        agent = agents.createagent(persona)
        address = f'10.{ASN}.0.{index}'
        node = network.createHost(agent.vnode).joinNetwork('net0', address=address)
        node.addSoftware('curl')
        node.appendStartCommand(f'until curl -fsS http://{CLOCK_IP}:8080/time >/dev/null && '
                                f'curl -fsS -X POST http://{GAME_IP}:8088/join >/dev/null; do sleep 2; done')
        emu.addBinding(Binding(agent.vnode, filter=Filter(asn=ASN, nodeName=agent.vnode)))
        entry = {'id': persona['id'], 'name': persona['name'], 'address': address}
        for field in ('spawn_position', 'mesh_path'):
            if field in person:
                entry[field] = person[field]
        roster.append(entry)
    game.setResidents(roster)
    emu.addLayer(agents)
    env = read_environment(args.env_file)
    configure_dns = add_model_egress(emu, env.get('LLM_BASE_URL') or 'https://api.openai.com/v1')
    emu.render()
    if configure_dns:
        configure_dns()
    emu.compile(Docker(platform=Platform.AMD64), str(args.output.resolve()), override=True)
    with os.fdopen(os.open(args.output / 'ue-bridge.key', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as key:
        key.write(bridge_key)


if __name__ == '__main__':
    main()
