#!/usr/bin/env python3
"""Observe E20 resident processes, model errors and game tool calls."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.monitor import main

if __name__ == '__main__':
    main(default_output=HERE / 'output', default_port=8091,
         dashboard=HERE / 'dashboard', description=__doc__)
