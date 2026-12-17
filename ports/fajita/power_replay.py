"""Offline evidence from the isolated RAM menu exercise."""
import re
import desktop_replay as shell
import device_mode
import sysuid
import retail_ui as ui
from image import require, sha

SHOTS = ('home lock unlocked power off cancelled off_done restart restart_done fastboot fastboot_done '
         'waiting expired power_home raised final_home locked_again locked_pressed locked_held standby '
         'after_key back_home holding shutdown logo blank end').split()
SHUTDOWN = ('shutdown', 'logo', 'blank', 'end')
LOCKED = ('lock', 'locked_again', 'locked_pressed', 'locked_held', 'standby', 'after_key')
HOME = ('home', 'unlocked', 'power_home', 'final_home', 'back_home', 'holding') + LOCKED + SHUTDOWN
ROLES = {label: ('home' if label in HOME else 'fajita-power') for label in SHOTS}


POWER_TILE = 'f983dcb54163a17023ef0daa4366554b96720658066a1e21cf55983571ed90f2'


def check_launcher(rgb, text, *, first):
    # The permitted extra is exactly the existing 114 x 144 Power tile
    # at row five, column three. The rest must match the ordinary desktop.
    ui.check_calendar(rgb, text, first=first)
    require(sha(shell.crop(rgb, 240, 628, 354, 772)) == POWER_TILE,
            'missing resident Power icon or changed label')
    home = bytearray(rgb)
    for y in range(628, 772):
        offset = (480*y+240)*3
        home[offset:offset+114*3] = bytes(114*3)
    shell.check_render('home', bytes(home))


def check_power_timing(text):
    elapsed = device_mode.check_keys(text, ('short',)*4 + ('locked', 'short', 'shutdown'))
    # Serial delivery of a completed PNG can trail DSME's announcement.
    # Compare readback intervals with the edges on the same device clock.
    edges = list(map(int, re.findall(r'^POWER_EDGE down=[01] ms=(\d+)$', text, re.M)))
    samples = re.findall(r'^WM power_frame=(.*)$', text, re.M)
    require(len(samples) == len(SHOTS), 'missing or extra power sample')
    frames, last = {}, 0
    for label, row in zip(SHOTS, samples, strict=True):
        sample = re.fullmatch(label+r' start=(\d+) end=(\d+)', row)
        require(sample and last < int(sample[1]) <= int(sample[2]), 'wrong power readback '+label)
        frames[label] = (int(sample[1]), int(sample[2]))
        last = int(sample[2])
    down, up, wake, awake, start, release = edges[-6:]
    require(frames['locked_again'][1] < down < frames['locked_pressed'][0] and
            frames['locked_pressed'][1] < down+1500 < frames['locked_held'][0] and
            frames['locked_held'][1] < up < frames['standby'][0] and
            frames['standby'][1] < wake < awake < frames['after_key'][0],
            'wrong order of locked hold and wake')
    require(frames['back_home'][1] < start < frames['holding'][0] and
            frames['holding'][1] < start+elapsed < frames['shutdown'][0] and
            frames['shutdown'][1] < release < frames['logo'][0],
            'wrong order of original shutdown and key hold')
    return elapsed


def check_session(session, text):
    locks = shell.check_desktop(text, power=True)
    elapsed = check_power_timing(text)
    clients = ui.client_owners(text, ui.SYSTEM_CLIENTS | {'PowerMenu': ('usr/bin/fajita-power', 'libQtGui.so')})
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=LOCKED, swipes=2, cancelled=0)
    require(len({lock for label, _, lock, _ in images if label in LOCKED[1:]}) == 1,
            'locked hold replaced the original sysuid window')
    require(re.findall(r'^POWER_MENU (.*)$', text, re.M) ==
            ['preview=1', 'preview=2', 'preview=3'], 'missing, extra or real power action')
    windows, bodies = {}, {}
    for label, window, lock, rgb in ui.verified_frames(session, images):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'window changed '+label)
        if label in SHUTDOWN:
            require(sha(rgb) == sysuid.SHUTDOWN_FRAME if label in ('shutdown', 'logo') else not any(rgb),
                    'incorrect original shutdown frame '+label)
        elif label == 'standby':
            ui.check_render(label, rgb)
        elif label in LOCKED:
            shell.check_render('lock', rgb)
        elif label in HOME and not int(lock, 16):
            check_launcher(rgb, text, first=label == 'home')
        elif label not in HOME:
            require(ui.bright_pixels(rgb, 20, 35, 330, 127) > 250, 'missing power title '+label)
            bodies[label] = sha(shell.crop(rgb, 0, 220, 480, 618))
    require(len(set(windows.values())) == 2 and
            bodies['power'] == bodies['cancelled'] == bodies['expired'] == bodies['raised']
            and bodies['waiting'] == bodies['off'] and len(set(bodies.values())) == 7,
            'wrong cancellation, expiry, confirmation, or return to menu')
    return dict(locks=locks, clients=clients, frames=len(images), previews=['off', 'restart', 'fastboot'],
                locked_hold=True, shutdown_ms=elapsed, original_logo=True)
