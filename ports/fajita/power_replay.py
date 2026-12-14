"""Offline evidence from the isolated RAM menu exercise."""
import re
import desktop_replay as shell
import retail_ui as ui
from image import require, sha

SHOTS = ('home lock unlocked power off cancelled off_done restart restart_done fastboot fastboot_done '
         'waiting expired power_home raised final_home locked_again').split()
HOME = ('home', 'lock', 'unlocked', 'power_home', 'final_home', 'locked_again')
ROLES = {label: ('home' if label in HOME else 'fajita-power') for label in SHOTS}


POWER_TILE = 'f983dcb54163a17023ef0daa4366554b96720658066a1e21cf55983571ed90f2'


def check_launcher(rgb, text, *, first):
    # The permitted extra is exactly the existing 114 x 144 Power tile
    # at row four, column two. The rest must match the ordinary desktop.
    ui.check_calendar(rgb, text, first=first)
    require(sha(shell.crop(rgb, 126, 480, 240, 624)) == POWER_TILE,
            'missing resident Power icon or changed label')
    home = bytearray(rgb)
    for y in range(480, 624):
        offset = (480*y+126)*3
        home[offset:offset+114*3] = bytes(114*3)
    shell.check_render('home', bytes(home))


def check_session(session, text):
    locks = shell.check_desktop(text)
    clients = ui.client_owners(text, ui.SYSTEM_CLIENTS | {'PowerMenu': ('usr/bin/fajita-power', 'libQtGui.so')})
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=2, cancelled=0)
    require(re.findall(r'^POWER_MENU (.*)$', text, re.M) ==
            ['preview=1', 'preview=2', 'preview=3'], 'missing, extra or real power action')
    windows, bodies = {}, {}
    for label, window, lock, rgb in ui.verified_frames(session, images):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'window changed '+label)
        if label in HOME and not int(lock, 16):
            check_launcher(rgb, text, first=label == 'home')
        elif label not in HOME:
            require(ui.bright_pixels(rgb, 20, 35, 330, 127) > 250, 'missing power title '+label)
            bodies[label] = sha(shell.crop(rgb, 0, 220, 480, 618))
    require(len(set(windows.values())) == 2 and
            bodies['power'] == bodies['cancelled'] == bodies['expired'] == bodies['raised']
            and bodies['waiting'] == bodies['off'] and len(set(bodies.values())) == 7,
            'wrong cancellation, expiry, confirmation, or return to menu')
    return dict(locks=locks, clients=clients, frames=len(images), previews=['off', 'restart', 'fastboot'])
