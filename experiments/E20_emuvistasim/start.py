#!/usr/bin/env python3
"""Start the EmuVistaSim world, tool monitor and Windows UnrealCV bridge from WSL."""

import argparse
from contextlib import suppress
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = HERE / '.runtime'
WINDOWS_PYTHON = '/mnt/c/SimWorld/.venv/Scripts/python.exe'


def monitor_processes(port, output):
    for directory in Path('/proc').iterdir():
        if not directory.name.isdecimal():
            continue
        with suppress(OSError, ValueError, IndexError):
            argv = os.fsdecode((directory / 'cmdline').read_bytes()).rstrip('\0').split('\0')
            if not Path(argv[0]).name.startswith('python'):
                continue
            cwd = (directory / 'cwd').resolve(strict=True)
            for index, arg in enumerate(argv[1:], 1):
                if Path(arg).name != 'monitor.py' or (cwd / arg).resolve() != HERE / 'monitor.py':
                    continue
                parser = argparse.ArgumentParser(add_help=False, exit_on_error=False)
                parser.add_argument('--port', type=int, default=8091)
                parser.add_argument('--output', type=Path, default=HERE / 'output')
                opts, _ = parser.parse_known_args(argv[index + 1:])
                if opts.port == port and (cwd / opts.output).resolve() == output:
                    yield int(directory.name)
                break


def ensure_monitor(args):
    pids = list(monitor_processes(args.monitor_port, args.output))
    if args.stop_helpers:
        for pid in pids:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        return
    log = RUNTIME / f'monitor-{args.monitor_port}.log'
    child = None
    if not pids:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(('127.0.0.1', args.monitor_port))
            except OSError as exc:
                raise RuntimeError(f'Monitor port {args.monitor_port} is unavailable: {exc}') from exc
        with log.open('ab') as stream:
            child = subprocess.Popen(
                [sys.executable, '-u', '-B', HERE / 'monitor.py', '--output', args.output,
                 '--port', str(args.monitor_port)], start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if child and child.poll() is not None:
            break
        try:
            with socket.create_connection(('127.0.0.1', args.monitor_port), timeout=0.5):
                print(f'Monitor ready at http://127.0.0.1:{args.monitor_port}/', flush=True)
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError(f'Monitor did not start listening. See {log}')


def windows_bridge(args):
    # This part runs in the Windows Python environment that can reach UnrealCV on loopback.
    import psutil
    sys.path.insert(0, str(ROOT))
    from services.EmuVistaSim.host.unrealcv_bridge import argument_parser

    script = ROOT / 'services/EmuVistaSim/host/unrealcv_bridge.py'
    bridge_modified = script.stat().st_mtime
    matches = []
    for proc in psutil.process_iter(['name']):
        if (proc.info['name'] or '').lower() not in ('python.exe', 'pythonw.exe'):
            continue
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            argv = proc.cmdline()
            for index, arg in enumerate(argv[1:], 1):
                if Path(arg).name != script.name or (Path(proc.cwd()) / arg).resolve() != script:
                    continue
                opts = argument_parser(proc.environ()).parse_args(argv[index + 1:])
                if not opts.once and (opts.ue_host, opts.ue_port) == (args.ue_host, args.ue_port):
                    if opts.state_url.rstrip('/') != args.url:
                        raise RuntimeError(f'Another EmuVistaSim world already uses UE port {args.ue_port}.')
                    matches.append(proc)
                break
    # A detached bridge can still have the old move implementation loaded.
    for proc in matches.copy():
        if args.stop_helpers or proc.create_time() < bridge_modified:
            with suppress(psutil.NoSuchProcess):
                proc.terminate()
                proc.wait(timeout=5)
            matches.remove(proc)
    if args.stop_helpers:
        return
    if matches:
        print(f'Reusing the EmuVistaSim bridge for UE at {args.ue_host}:{args.ue_port}.')
    else:
        log = RUNTIME / f'bridge-{args.ue_port}.log'
        with log.open('ab') as stream:
            child = subprocess.Popen(
                [sys.executable, '-u', '-B', script, '--state-url', args.url,
                 '--ue-host', args.ue_host, '--ue-port', str(args.ue_port), '--key-file', args.key_file],
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            print(f'EmuVistaSim bridge started for UE at {args.ue_host}:{args.ue_port}. Log: {log}')
            return
        raise RuntimeError(f'EmuVistaSim bridge exited on startup. See {log}')


def start_world(args, startup, *, new_configuration):
    rows = startup.status()
    services = startup.configuration['services']
    buildable = [name for name, service in services.items() if service.get('build')]
    images = [services[name].get('image') or f"{startup.configuration['name']}-{name}"
              for name in buildable]
    if new_configuration or subprocess.run(
        ['docker', 'image', 'inspect', *images], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode:
        bases = [name for name in buildable if services[name]['build'].get('dockerfile', '').startswith('dummies/')]
        if bases:
            startup.compose('build', *bases, timeout=args.timeout, progress=True)
        startup.compose('build', timeout=args.timeout, progress=True)

    def needs_start(name):
        row = rows.get(name, {})
        if name in startup.initializers and row.get('State') == 'exited':
            return row.get('ExitCode') != 0
        return row.get('State') != 'running'

    missing = [name for name in startup.infrastructure if needs_start(name)]
    if missing:
        startup.compose('up', '-d', '--no-build', '--no-recreate', *missing,
                        timeout=args.timeout, progress=True)
    startup.wait()
    residents = [name for name in startup.agents if needs_start(name)]
    if residents:
        startup.compose('up', '-d', '--no-deps', '--no-build', '--no-recreate', *residents,
                        timeout=args.timeout, progress=True)


def run(args):
    import fcntl
    sys.path.insert(0, str(ROOT))
    from experiments.E99_virtual_world_with_agents.start import Startup

    if not Path(args.windows_python).is_file():
        raise RuntimeError('Specify the Windows python.exe with --windows-python.')
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / 'start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        new_configuration = not (args.output / 'docker-compose.yml').is_file()
        if new_configuration:
            if args.stop_helpers or (args.output.exists() and any(args.output.iterdir())):
                raise RuntimeError(f'Missing docker-compose.yml in {args.output}.')
            python = ROOT / '.venv/bin/python'
            subprocess.run([python if python.is_file() else sys.executable, HERE / 'experiment.py',
                            '--output', args.output], check=True)
        startup = Startup(args.output, args.timeout)
        services = startup.configuration['services']
        port = next(int(entry['published']) for entry in services['hnode_171_emuvistasim']['ports']
                    if int(entry['target']) == 8090)
        if args.monitor_port == port:
            raise RuntimeError('The monitor port must differ from the game state port.')
        windows_script = subprocess.check_output(['wslpath', '-aw', __file__], text=True).strip()
        key_file = subprocess.check_output(['wslpath', '-aw', args.output / 'ue-bridge.key'], text=True).strip()
        command = [args.windows_python, '-B', windows_script, '--url', f'http://127.0.0.1:{port}',
                   '--ue-host', args.ue_host, '--ue-port', str(args.ue_port), '--key-file', key_file]
        if args.stop_helpers:
            command.append('--stop-helpers')
        else:
            start_world(args, startup, new_configuration=new_configuration)
        ensure_monitor(args)
        subprocess.run(command, check=True)
        if args.stop_helpers:
            print('EmuVistaSim monitor and bridge stopped.')
        else:
            print(f'EmuVistaSim state at http://127.0.0.1:{port}/api/state. Open EmuvistaSim or start Play in UE.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ue-host', default=os.getenv('UNREALCV_HOST', '127.0.0.1'))
    parser.add_argument('--ue-port', type=int, default=os.getenv('UNREALCV_PORT', '9000'))
    parser.add_argument('--stop-helpers', action='store_true', help='Stop the matching monitor and bridge.')
    if os.name == 'nt':
        parser.add_argument('--url', required=True)
        parser.add_argument('--key-file', required=True)
    else:
        parser.add_argument('--output', type=Path, default=HERE / 'output')
        parser.add_argument('--timeout', type=int, default=900)
        parser.add_argument('--monitor-port', type=int, default=8091)
        parser.add_argument('--windows-python', default=os.getenv('EMUVISTASIM_WINDOWS_PYTHON', WINDOWS_PYTHON))
    args = parser.parse_args()
    try:
        if os.name == 'nt':
            windows_bridge(args)
        else:
            if not all(1 <= p <= 65535 for p in (args.monitor_port, args.ue_port)) or args.timeout < 1:
                parser.error('Ports must be between 1 and 65535 and timeout must be positive.')
            args.output = args.output.resolve()
            run(args)
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
