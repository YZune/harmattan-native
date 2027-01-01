"""One interactive offline session. The first pairing is an owner action on the Mac."""
import json
import os
from pathlib import Path
import re
import subprocess

import fajita
from tools.host import host_work
from image import file_sha, require, sha
import paired_boot as paired
import pr13_layer

IDENTITY = ('model', 'serial_sha256', 'panel_usb_id', 'ab')


def load_pairing(root):
    # Only reuse the trusted phone identity. Prior image or radio permissions
    # never authorize this build. A broken explicit reference must stop here.
    source = os.environ.get('HARMATTAN_PAIRING')
    path = Path(source).absolute() if source else root/'phone.json'
    if not source and not path.exists() and not path.is_symlink():
        return None
    host_work.durable(path)
    host_work.private(path, directory=False)
    profile = json.loads(path.read_bytes())
    if source:
        paired.validate_profile(profile)
    require(profile['model'] == 'oneplus,fajita' and re.fullmatch('[a-f0-9]{64}', profile['serial_sha256'])
            and re.fullmatch('HT6[A-F0-9]{10}', profile['panel_usb_id']), 'Check the paired 6T profile')
    paired.validate_ab(profile['ab'])
    return {key: profile[key] for key in IDENTITY}


def dialog(message, *, serial=False):
    # The owner enters the identifier locally. Never use a chat message,
    # command-line option, log, or the first available USB device as the pin.
    options = 'default answer "" with hidden answer' if serial else ''
    button = 'Check / 核对' if serial else 'Pair and run / 配对并启动'
    script = (f'display dialog "{message}" with title "Harmattan Native" {options} '
              f'buttons {{"Cancel / 取消", "{button}"}} cancel button 1 default button 1')
    if serial:
        script = 'text returned of (' + script + ')'
    answer = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True)
    require(answer.returncode == 0, 'Pairing was not confirmed')
    return answer.stdout.strip()


def enroll(fastboot, panel):
    print('First pairing. The owner must answer on the Mac. / 首次配对，请机主在 Mac 弹窗中操作。')
    serial = dialog('Confirm an unlocked OnePlus 6T (fajita) with recovery available. '
                    'Enter the serial from the phone’s fastboot screen. Keep it out of chat.\n'
                    '请确认这是已解锁、有恢复手段的一加 6T。在此输入手机 fastboot 屏幕上的序列号，请勿发到对话中。', serial=True)
    require(re.fullmatch('[a-zA-Z0-9]+', serial), 'Expected the independently checked 6T serial')
    digest = sha(serial.encode('ascii'))

    def read(*args):
        response = subprocess.run([fastboot, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=8)
        require(response.returncode == 0 and 'FAILED' not in response.stdout, 'Failed to read fastboot')
        return response.stdout

    listing = read('devices')
    require(len(listing.strip().splitlines()) == 1 and paired.match_device(listing, digest) == serial,
            'Connect only the confirmed 6T')
    values = {k: paired.value(read('-s', serial, 'getvar', k), k)
              for k in (*paired.FIXED, *paired.AB_KEYS, 'battery-voltage')}
    ab = {k: values[k] for k in paired.AB_KEYS}
    paired.validate_ab(ab)
    paired.validate_phone({'ab': ab}, values)
    summary = 'Current / 当前 ' + ab['current-slot'] + ', ' + values['battery-voltage'] + ' mV'
    for slot in ('a', 'b'):
        summary += (f"\n{slot}  bootable / 可启动    successful / 成功 " + ab['slot-successful:'+slot]
                    + '    retries / 剩余次数 ' + ab['slot-retry-count:'+slot])
    dialog(summary + '\nConfirm both slots. One 180 s RAM boot can affect boot metadata.\n'
           '核对双槽后确认。仅临时启动 180 秒，可能影响引导元数据。')
    return dict(model='oneplus,fajita', serial_sha256=digest, panel_usb_id=panel, ab=ab)


def record(path, value):
    with open(path, 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def launch(root, folder, image, original, tools, pairing, panel):
    host_work.durable(root, folder, image, original)
    meta = json.loads((image/'manifest.json').read_bytes())
    paired.require_release(meta, 'quick start')
    hw = meta['hardware']
    require(meta['mode'] == 'panel' and meta['usb_id'] == panel and hw['seconds'] == 180
            and meta.get('upstart') == 'networks' and meta.get('pr13_setup') == 'configured'
            and 'pr13_overlay' in meta and 'pr13_layer' in meta
            and hw['wifi'] is False and all(hw[k] is True for k in ('desktop', 'mcompositor', 'retail_ui'))
            and not {'resident', 'rom', 'modem_check', 'usb_network', 'wcn739'}.intersection(hw)
            and paired.hardware.launch_mode(meta) is None, 'Expected the offline 180-second desktop')
    # Pin all three outputs independently after verify.py compared this build with
    # the original filesystem. The launcher rechecks the files before transfer.
    pins = dict(image_sha256=file_sha(image/'boot.img'), hardware_sha256=file_sha(image/'hardware.gz'),
                pr13_sha256=file_sha(image/pr13_layer.NAME), wifi_calibration_readonly=False, upstart=meta['upstart'])
    require(pins['image_sha256'] == meta['sha256'] and pins['hardware_sha256'] == hw['sha256']
            and pins['pr13_sha256'] == pr13_layer.check_mode(meta)['sha256'],
            'Image changed after verification')
    fastboot = Path(os.environ['FASTBOOT']).resolve(strict=True)
    owner = pairing or enroll(fastboot, panel)
    profile = owner | pins
    paired.check_target(profile, meta, panel=True)
    record(image/'profile.json', profile)
    env = fajita.environment(tools, None)
    capture = image/'status'
    command = [*fajita.PYTHON, fajita.PORT/'paired_boot.py', image, '--profile', image/'profile.json',
               '--fastboot', fastboot, '--panel-status', capture]
    fajita.run([*command, '--check-phone'], env, folder/'check-phone.log')
    if not pairing:
        record(root/'phone.json', owner)
    print('Keep USB connected. Try swiping Home. Wait for fastboot to return. / 保持 USB 连接，可试试横滑桌面，等待返回 fastboot。')
    fajita.run([*command, '--boot'], env, folder/'boot.log')
    fajita.run([*fajita.PYTHON, fajita.PORT/'verify.py', image, '--rootfs', original,
                '--check-shader', '--capture', capture, '--require-hardware'], env, folder/'capture.log')
