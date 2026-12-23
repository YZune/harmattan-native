#!/usr/bin/env python3
"""Run a foreground host command with disposable storage. No device operations."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'ports/fajita'))
from host_work import check, environment, execute, session


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('run', help='run a foreground command with private temporary storage')
    run.add_argument('--parent', type=Path, help='existing parent on the intended volume')
    run.add_argument('command', nargs=argparse.REMAINDER)
    commands.add_parser('check', help='report abandoned temporary directories without writing')
    commands.add_parser('clean', help='recover abandoned scratch directories only')
    args = parser.parse_args(argv)
    if args.action != 'run':
        check(clean=args.action == 'clean')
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
