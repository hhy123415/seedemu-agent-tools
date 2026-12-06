#!/usr/bin/env python3
"""Run five E99 residents in the shared web game with a read-only observer."""

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.core import Binding, Filter
from examples.H00_mini_internet import build_emulator
from experiments.E15_socialmedia_domain_purchase.experiment import add_model_egress
from services.AgentService import AgentService, ToolPackage
from services.AgentService.runtime.emuvista_agent.launch import read_environment

E99 = ROOT / 'experiments/E99_virtual_world_with_agents'
ASN = 171
GAME_IP = '10.171.0.78'
CLOCK_IP = '10.171.0.79'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env')
    parser.add_argument('--world-dir', type=Path,
                        help='Mount a custom world directory in place of the packaged game')
    args = parser.parse_args()
    if not args.env_file.is_file():
        parser.error('Create .env from .env.example and set the model credentials.')
    emu = build_emulator(topology='compact', service_asns=(ASN,))
    network = emu.getLayer('Base').getAutonomousSystem(ASN)
    game = network.createHost('web_game').joinNetwork('net0', address=GAME_IP)
    game.addSoftware('python3 curl')
    if args.world_dir is None:
        world = HERE / 'world'
        files = [world / 'world_map.py', *sorted((world / 'map_objects').glob('*.py'))]
        files.extend(world / 'example' / name for name in
                     ('play.py', 'play.html', 'observer.py', 'observer.html', 'map.json'))
        for path in files:
            game.importFile(str(path), '/opt/world/' + path.relative_to(world).as_posix())
    else:
        game.addSharedFolder('/opt/world', str(args.world_dir.resolve()), read_only=True,
                             bind={'create_host_path': False})
    game.addPortForwarding('127.0.0.1:8090', 8090)
    game.appendStartCommand('python3 -B -u /opt/world/example/play.py --bind 0.0.0.0 '
                            '--agents /etc/game-agents.json > /var/log/web-game.log 2>&1', fork=True)
    game.addDockerCommand('HEALTHCHECK CMD curl -fsS http://127.0.0.1:8090/api/state >/dev/null || exit 1')
    tools = [ToolPackage('game', HERE / 'tools/game', configuration={'url': f'http://{GAME_IP}:8088'}),
             ToolPackage('life', E99 / 'tools/life')]
    agents = AgentService(tools=tools, environment_file=args.env_file)
    clock = network.createHost(agents.clock.vnode).joinNetwork('net0', address=CLOCK_IP)
    emu.addBinding(Binding(agents.clock.vnode, filter=Filter(asn=ASN, nodeName=clock.getName())))

    people = json.loads((E99 / 'people.json').read_text())['people']
    if len(people) != 5:
        raise ValueError('E20 expects five residents from E99')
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
                                f'curl -fsS http://{GAME_IP}:8090/api/state >/dev/null; do sleep 2; done')
        emu.addBinding(Binding(agent.vnode, filter=Filter(asn=ASN, nodeName=agent.vnode)))
        roster.append({'id': persona['id'], 'name': persona['name'], 'address': address})
    game.setFile('/etc/game-agents.json', json.dumps(roster))
    emu.addLayer(agents)
    env = read_environment(args.env_file)
    configure_dns = add_model_egress(emu, env.get('LLM_BASE_URL') or 'https://api.openai.com/v1')
    emu.render()
    if configure_dns:
        configure_dns()
    emu.compile(Docker(platform=Platform.AMD64), str(args.output.resolve()), override=True)


if __name__ == '__main__':
    main()
