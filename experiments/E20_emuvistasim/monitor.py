#!/usr/bin/env python3
"""Observe EmuVistaSim resident processes, model errors and tool calls."""

import json
from pathlib import Path
from urllib.request import urlopen
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.monitor import Observer, main


class GameObserver(Observer):
    def __init__(self, output):
        super().__init__(output)
        self.movement_url = None

    def refresh(self):
        super().refresh()
        with self.lock:
            snapshot = self.snapshot
        calls = [call for agent in snapshot['agents'] for call in agent['calls']
                 if isinstance(call.get('result'), dict) and call['result'].get('movement_id')]
        if not calls:
            return
        try:
            if not self.movement_url:
                address = self.docker('compose', 'port', 'hnode_171_emuvistasim', '8090').strip()
                self.movement_url = f'http://127.0.0.1:{int(address.rsplit(":", 1)[1])}/api/movements'
            with urlopen(self.movement_url, timeout=1) as response:
                walks = json.load(response)
        except (ValueError, IndexError, OSError, RuntimeError):
            self.movement_url = None
            walks = {}
        def annotate(call):
            result = call.get('result')
            if not isinstance(result, dict) or 'movement_id' not in result:
                return call
            walk = walks.get(result['movement_id'])
            if not walk:
                return {**call, 'status': 'unknown'}
            return {**call, 'status': walk['status'], 'result': {
                **result, 'movement_status': walk['status'], 'movement_position': walk['position']}}
        agents = [{**agent, 'calls': [annotate(c) for c in agent['calls']]} for agent in snapshot['agents']]
        with self.lock:
            self.snapshot = {**snapshot, 'agents': agents}


if __name__ == '__main__':
    main(default_output=HERE / 'output', default_port=8091,
         dashboard=HERE / 'dashboard', description=__doc__, observer_class=GameObserver)
