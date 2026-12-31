#!/usr/bin/env python3
"""Run a foreground host command with disposable storage. No device operations."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.host import artifacts, host_resources, host_work
from tools.host.host_work import environment, execute, session


def check(*, clean=False, sessions=False):
    host_work.check(clean=clean)
    if sessions:
        return
    if clean:
        host_resources.clean_reservations()
    else:
        artifacts.check()


def install_hook(root):
    """Opt in for this checkout only. Never change Git config or replace a hook."""
    configured = subprocess.run(['git', 'config', '--get', 'core.hooksPath'], cwd=root,
                                stdout=subprocess.DEVNULL)
    if configured.returncode != 1 or not (root/'.git').is_dir() or (root/'.git').is_symlink():
        raise ValueError('use a regular checkout with default hooks, or call the index check from your own hook')
    hooks = root/'.git/hooks'
    if hooks.is_symlink():
        raise ValueError('refusing a linked Git hooks directory')
    hooks.mkdir(mode=0o700, exist_ok=True)
    hook = hooks/'pre-commit'
    if hook.exists() or hook.is_symlink():
        raise ValueError('existing pre-commit hook left untouched')
    with hook.open('x') as stream:
        stream.write('#!/bin/sh\nset -e\ngit diff --cached --check\n'
                     'exec '+shlex.quote(sys.executable)+' -B scripts/check-public-tree.py --index\n')
    hook.chmod(0o700)
    print('Installed local pre-commit check')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('run', help='run a foreground command with private temporary storage')
    run.add_argument('--parent', type=Path, help='existing parent on the intended volume')
    run.add_argument('command', nargs=argparse.REMAINDER)
    for name, help_text in [('check', 'check temporary work, artifact growth and capacity without writing'),
                            ('clean', 'recover abandoned scratch directories only')]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument('--sessions', type=Path, help='check one packaged Mac companion sessions folder')
    commands.add_parser('usage', help='show combined artifacts and local budgets and unregistered growth')
    retain = commands.add_parser('retain', help='record current artifact sizes and the reason for keeping them')
    retain.add_argument('path', type=Path)
    retain.add_argument('--reason', required=True)
    retain.add_argument('--limit-gib', type=int, help='set a fixed capacity for this checkout')
    commands.add_parser('install-hook', help='install the index and scratch gate in this checkout')
    args = parser.parse_args(argv)
    if args.action == 'install-hook':
        return install_hook(Path(__file__).resolve().parents[1])
    if args.action == 'usage':
        return artifacts.check(report=True)
    if args.action == 'retain':
        return artifacts.retain(args.path, args.reason, limit_gib=args.limit_gib)
    if args.action != 'run':
        previous = host_work.REGISTRY
        if args.sessions:
            host_work.durable(args.sessions)
            host_work.private(args.sessions, directory=True)
            host_work.REGISTRY = args.sessions.resolve()/'.harmattan-tmp'
        try:
            check(clean=args.action == 'clean', sessions=bool(args.sessions))
        finally:
            host_work.REGISTRY = previous
        print('No abandoned scratch directories')
        return
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('run needs a foreground command')
    with session(args.parent) as work:
        return execute(command, env=os.environ | environment(work))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else 'Cannot run command or release scratch storage.')
