#!/usr/bin/env python3
"""Foreground driver for a fresh acceptance.py batch on the paired 6T."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import acceptance
import hardware
import paired_boot
import replay_plan
import retail_ui
import rom
import verify
from image import file_sha, require, sha

PORT = Path(__file__).resolve().parent
INPUTS = ('linux-739', 'rootfs', 'packages', 'hardware', 'power-context', 'touch-context',
          'mcompositor', 'xorg-inputs')


def build_options(case, cache):
    if case == 'power':
        return ['--chinese', '--parallel-xz', '--session-seconds', str(retail_ui.CHECK_SECONDS),
                '--resident', '--rehearse-rom', '--power-check']
    return ['--replay-739', case, '--build-cache', cache]


def profile_for(phone, run, case, identity, rootfs):
    """Bind only an independently paired phone to a just-verified offline build."""
    meta, _ = acceptance.recorded_manifest(run, case, identity)
    acceptance.check_session(meta, case)
    paired_boot.require_release(meta, 'paired replay')
    hw = meta['hardware']
    require(hw.get('mcompositor') is True and meta['sha256'] == file_sha(run/'boot.img'),
            'wrong desktop or image')
    hardware.wire_bytes(run, hw)  # Includes the entire USB envelope on Power.
    profile = dict(phone, image_sha256=meta['sha256'], hardware_sha256=hw['sha256'],
                   ui_check=True, wifi_calibration_readonly=False)
    if 'upstart' in meta:
        paired_boot.upstart.check_mode(meta)
        profile['upstart'] = meta['upstart']
    if 'pr13_overlay' in meta:
        import pr13_layer
        layer = meta['pr13_layer']['sha256']
        require(file_sha(run/pr13_layer.NAME) == layer, 'wrong paired PR1.3 layer')
        profile['pr13_sha256'] = layer
    if case == 'power':
        profile['rom_sha256'] = hw['rom']['sha256']
    else:
        paired_boot.replay_arguments(meta, run, run/'status', rootfs, case)
    paired_boot.check_target(profile, meta, panel=True)
    return profile


class Driver:
    def __init__(self, args):
        self.out = Path(os.environ['HARMATTAN_BATCH'])
        self.cache = Path(os.environ['HARMATTAN_CACHE'])
        self.digest = os.environ['HARMATTAN_PLAN_SHA256']
        raw = (self.out/'plan.json').read_bytes()
        require(sha(raw) == self.digest, 'changed batch plan')
        budget = json.loads(raw)
        expected = acceptance.checked_plan(budget)
        require(expected['checklist_version'] == replay_plan.VERSION and not (self.out/'exit.json').exists(),
                'need a new supervised batch')
        self.identity = budget['candidate']
        self.names = expected['runs']
        self.profiles = {}
        self.phone = json.loads(args.phone.read_bytes())
        require(set(self.phone) == {'model', 'serial_sha256', 'panel_usb_id', 'ab'},
                'use only the four independently recorded phone fields')
        paired_boot.validate_ab(self.phone['ab'])
        self.fastboot = args.fastboot.resolve(strict=True)
        self.rootfs = args.rootfs
        self.common = ['--offline', '--panel-usb', self.phone['panel_usb_id']]
        for key in INPUTS:
            self.common.extend(['--'+key, getattr(args, key.replace('-', '_'))])
        self.overlay = []
        self.layer_digest = None
        for key in ('pr13_layer', 'overlay_module'):
            if getattr(args, key):
                self.overlay.extend(['--'+key.replace('_', '-'), getattr(args, key)])
        self.layer_runs = {name for name, session in expected['sessions'].items() if session in acceptance.LAYER_SESSIONS}
        require(not self.overlay or self.layer_runs, 'layer options require an OverlayFS replay')

    def guard(self, run=None):
        require(file_sha(self.out/'plan.json') == self.digest and acceptance.candidate() == self.identity,
                'changed plan or candidate')
        if run is not None:
            require(json.loads((run/'profile.json').read_bytes()) == self.profiles[run], 'changed pairing profile')

    def invoke(self, name, step, tool, *args, on_request=None):
        print(name, step, flush=True)
        command = [sys.executable, '-B', PORT/(tool+'.py'), *args]
        with (self.out/f'{name}.{step}.log').open('xb') as log:
            with subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT) as proc:
                if on_request:
                    request = self.out/name/'status/request.json'
                    while proc.poll() is None and not request.is_file():
                        time.sleep(0.5)
                    if request.is_file() and proc.poll() is None:
                        on_request(proc)
                require(proc.wait() == 0, f'{name} {step} failed')

    def build(self, name, *, compare=False):
        self.guard()
        run = self.out/name
        case = name.split('-', 1)[1]
        flags = self.common + build_options(case, self.cache)
        overlay = name in self.layer_runs
        if overlay:
            flags.extend(self.overlay)
        if compare:
            cold = self.out/'cold'/name
            self.invoke(name, 'cold', 'build', *flags, '--out', cold, '--compare-with', run)
            files = ('boot.img', 'manifest.json', rom.NAME if case == 'power' else hardware.NAME)
            if overlay:
                files += ('retail.z',)
            require(json.loads((cold/'matched.json').read_bytes()) == acceptance.digests(run, files),
                    'cold comparison mismatch')
        else:
            self.invoke(name, 'build', 'build', *flags, '--out', run)
            self.invoke(name, 'verify', 'verify', run, '--rootfs', self.rootfs, '--check-shader')
            profile = profile_for(self.phone, run, case, self.identity, self.rootfs)
            if overlay:
                require(self.layer_digest in (None, profile['pr13_sha256']), 'changed PR1.3 layer during batch')
                self.layer_digest = profile['pr13_sha256']
            acceptance.record(run/'profile.json', profile)
            self.profiles[run] = profile

    def offline(self, index, proc=None):
        # Keep both builds on one worker. A failure may leave one unused image.
        if index+1 < len(self.names) and (proc is None or proc.poll() in (None, 0)):
            self.build(self.names[index+1])
        if proc is None or proc.poll() in (None, 0):
            self.build(self.names[index], compare=True)

    def run(self):
        self.guard()
        (self.out/'cold').mkdir(mode=0o700)
        self.build(self.names[0])
        with ThreadPoolExecutor(max_workers=1) as worker:
            for index, name in enumerate(self.names):
                run = self.out/name
                case = name.split('-', 1)[1]
                status = run/'status'
                common = [run, '--profile', run/'profile.json', '--fastboot', self.fastboot,
                          '--panel-status', status]
                self.guard(run)
                self.invoke(name, 'preflight', 'paired_boot', *common, '--check-phone')
                self.guard(run)
                flags = [] if case == 'power' else ['--rootfs', self.rootfs, '--replay-739', case]
                job = None

                def start_offline(proc):
                    nonlocal job
                    job = worker.submit(self.offline, index, proc)

                self.invoke(name, 'paired', 'paired_boot', *common, *flags, '--boot', '--ui-check-once',
                            on_request=start_offline)
                if case == 'power':
                    self.invoke(name, 'capture', 'verify', run, '--rootfs', self.rootfs, '--check-shader',
                                '--capture', status, '--require-hardware')
                meta, _ = acceptance.recorded_manifest(run, case, self.identity)
                verify.check_paired_return(meta, run, status, expected_ab=self.phone['ab'])
                if job is None:
                    self.offline(index)
                else:
                    job.result()
                self.guard()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--paired-offline', action='store_true', required=True,
                        help='request one temporary offline paired boot per run in this supervised batch')
    for key in ('phone', 'fastboot', *INPUTS):
        parser.add_argument('--'+key, required=True, type=Path)
    parser.add_argument('--pr13-layer', type=Path, help='verified read-only root for OverlayFS replays')
    parser.add_argument('--overlay-module', type=Path, help='matching pinned overlay.ko for OverlayFS replays')
    args = parser.parse_args(argv)
    require(all(os.environ.get(k) for k in ('HARMATTAN_BATCH', 'HARMATTAN_CACHE', 'HARMATTAN_PLAN_SHA256')),
            'run only under acceptance.py run')
    Driver(args).run()


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit('Stopped without retry. '+str(exc))
