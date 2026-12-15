#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Split the synchronous read path from a locked 6T transport."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import time

from image import file_sha, sha, require
import panel_dev
from rebuild_module import private, approved

SRC = Path(__file__).resolve().parent
MODULES = {'touch': 'rmi_i2c', 'speaker': 'fajita_amp', 'gauge': 'bq27xxx_battery_i2c'}
ENTRY = {'touch': 'static int rmi_i2c_read_block',
         'speaker': 'static int tfa9894_revision',
         'gauge': 'static int bq27xxx_battery_i2c_read'}
TYPES = {
    'touch': 'struct rmi_transport_dev;\ntypedef int live_read_fn(struct rmi_transport_dev *, u16, void *, size_t);',
    'gauge': ('struct bq27xxx_device_info;\n'
              'typedef int live_read_fn(struct bq27xxx_device_info *, u8, bool);'),
    'speaker': 'struct regmap;\ntypedef int live_read_fn(struct regmap *, unsigned int *);',
}


def version(target):
    return (SRC/'transport_version.h').read_text().replace(
        "/* Insert the target's live_read_fn type here. */", TYPES[target]).encode()


def with_driver(lock, target, tree=None, owner=None):
    if target not in MODULES:
        require(owner is None, 'unexpected transport owner')
        return lock
    name = MODULES[target]+'.ko'
    expected = lock['transport'][target]['checked.ko']
    if tree is not None:
        require(owner is not None and pins(target, owner) == lock['transport'][target], 'wrong driver')
        if target == 'speaker':
            require(name not in tree.rows and name not in lock['modules'], 'duplicate status driver')
        else:
            require(sha(tree.resolve(name)) == lock['modules'][name], 'wrong driver base')
            del tree.rows[name]
        tree.file(name, (owner/'checked.ko').read_bytes(), 0o600)
    return dict(lock, modules={**lock['modules'], name: expected})


def touch(src, out):
    folder = src/'drivers/input/rmi4'
    for part in (*folder.glob('*.c'), *folder.glob('*.h'), folder/'Makefile'):
        shutil.copyfile(part, out/part.name)
    path = out/'rmi_i2c.c'
    raw = path.read_text()
    # Keep page selection under the transport's page mutex. Use the same
    # helper in the standalone implementation.
    context = raw[:raw.index('static int rmi_i2c_write_block')]
    return path, context, 'static const struct rmi_transport_ops rmi_i2c_ops', (
        '\treturn 0;\n}\n\nstatic int rmi_i2c_suspend',
        '\treturn remember_client(client);\n}\n\nstatic int rmi_i2c_suspend')


def speaker(src, out):
    path = out/'fajita_amp.c'
    shutil.copyfile(SRC/'transport_amp.c', path)
    (out/'Kbuild').write_text('obj-m := fajita_amp.o\n')
    raw = path.read_text()
    context = raw[:raw.index(ENTRY['speaker'])]
    return path, context, 'static int match_amp', None


def gauge(src, out):
    folder = src/'drivers/power/supply'
    for name in ('bq27xxx_battery.c', 'bq27xxx_battery_i2c.c'):
        shutil.copyfile(folder/name, out/name)
    (out/'Kbuild').write_text('obj-m := bq27xxx_battery.o bq27xxx_battery_i2c.o\n')
    path = out/'bq27xxx_battery_i2c.c'
    raw = path.read_text()
    context = raw[:raw.index('static DEFINE_IDA(battery_id);')]
    probe = '\tret = bq27xxx_battery_setup(di);\n'
    return path, context, 'static int bq27xxx_battery_i2c_write(', (
        probe, '\tret = remember_client(client);\n\tif (ret)\n\t\treturn ret;\n'+probe)


def setup(target, src, out):
    prepare = {'touch': touch, 'speaker': speaker, 'gauge': gauge}
    path, context, stop, probe = prepare[target](src, out)
    raw = path.read_text()
    entry = ENTRY[target]
    require(all(raw.count(k) == 1 for k in (entry, stop)), 'unexpected transport source')
    begin, end = raw.index(entry), raw.index(stop)
    part = raw[begin:end]
    body = '#include "transport_context.h"\n\n'+part
    link = part.replace(entry, entry.replace(entry.split()[-1], 'original_read'))
    owner = raw[:begin]+link+'#include "transport_owner.h"\n\n'+raw[end:]
    if probe:
        a, b = probe
        require(owner.count(a) == 1, 'unexpected probe')
        owner = owner.replace(a, b)
    path.write_text(owner)
    (out/'read.c').write_text(body)
    (out/'transport_context.h').write_text(context)
    shutil.copyfile(SRC/'transport_owner.h', path.parent/'transport_owner.h')
    (path.parent/'transport_version.h').write_bytes(version(target))
    shutil.copyfile(SRC/f'transport_{target}.h', path.parent/'transport_read.h')
    return body


def pins(target, out):
    files = ['checked.ko', 'read.c', 'Module.symvers', 'transport_context.h']
    return {**{k: file_sha(out/k) for k in files},
            'version': sha(version(target)),
            'registration': file_sha(SRC/'transport_revision.c')}


def build(kit, target, out):
    out = out.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)), 'use a simple Kbuild path')
    with panel_dev.environment(kit) as (root, make, tools, lock):
        out.mkdir(mode=0o700)
        setup(target, root/'linux', out)
        panel_dev.compile_module(root, make, tools, out, MODULES[target])
        require(pins(target, out) == lock['transport'][target], 'driver does not reproduce')


def link(target, data):
    text = data.decode()
    entry = ENTRY[target]
    require(text.startswith('#include "transport_context.h"\n') and
            re.findall(r'(?m)^[ \t]*#[ \t]*include\b.*', text) == ['#include "transport_context.h"'] and
            text.count(entry+'(') == 1 and not any(k in text for k in
            ('module_init(', 'module_exit(', 'EXPORT_SYMBOL', 'i2c_add_driver', 'i2c_del_driver')),
            'keep the signed-off synchronous read interface')
    return text.replace(entry, entry.removeprefix('static ').rsplit(' ', 1)[0]+' driver_read')


def rebuild(kit, owner, target, out, seq, data, digest):
    from live_benchmark import text_section
    start = time.monotonic_ns()
    approved(data, digest)
    private(owner)
    out = out.resolve()
    require(1 <= seq <= 8 and all(re.fullmatch(r'[A-Za-z0-9_./-]+', str(k)) for k in (owner, out)),
            'use simple Kbuild paths and one live window')
    module = 'fajita_rev'+str(seq)
    with panel_dev.environment(kit) as (root, make, tools, lock):
        require(pins(target, owner) == lock['transport'][target], 'changed bound transport or registration')
        out.mkdir(mode=0o700)
        (out/'read.c').write_bytes(data)
        (out/'methods.c').write_text(link(target, data))
        shutil.copyfile(owner/'transport_context.h', out/'transport_context.h')
        if target == 'touch':
            for h in (root/'linux/drivers/input/rmi4').glob('rmi*.h'):
                shutil.copyfile(h, out/h.name)
        (out/'transport_version.h').write_bytes(version(target))
        shutil.copyfile(SRC/'transport_revision.c', out/'registration.c')
        (out/'Kbuild').write_text(f'obj-m := {module}.o\n{module}-y := methods.o registration.o\n'
                                  f'CFLAGS_registration.o += -DDRIVER_REVISION={seq}\n')
        ko = panel_dev.compile_module(root, make, tools, out, module, 'KBUILD_EXTRA_SYMBOLS='+str(owner/'Module.symvers'))
        raw = ko.read_bytes()
        code = text_section((out/'methods.o').read_bytes())
        require(len(raw) <= 32768 and text_section(raw).startswith(code), 'bad transport module')
        record = dict(target=target, seq=seq, source=digest, module=sha(raw), methods=sha(code),
                      build_us=(time.monotonic_ns()-start)//1000)
        (out/'revision.json').write_text(json.dumps(record, indent=2))
        return record


def validate(session, seq, target, data, source):
    from live_benchmark import text_section
    folder = session/f'update-{seq}'/'build'
    original = (folder/'read.c').read_bytes()
    code = text_section((folder/'methods.o').read_bytes())
    r = json.loads((folder/'revision.json').read_bytes())
    deps = re.findall(rb'\x00depends=([^\x00]*)\x00', data)
    require(sha(original) == r['source'] == source.hex() and r['module'] == sha(data) and
            r['target'] == target and r['seq'] == seq and r['build_us'] > 0 and
            (folder/'checked.ko').read_bytes() == data and ('name=fajita_rev'+str(seq)+'\0').encode() in data and
            len(deps) == 1 and MODULES[target].encode() in deps[0].split(b',') and
            (folder/'methods.c').read_text() == link(target, original) and
            r['methods'] == sha(code) and text_section(data).startswith(code),
            'unpaired transport implementation')
    return r


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--target', choices=MODULES, required=True)
    cli.add_argument('--kit', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    a = cli.parse_args()
    build(a.kit, a.target, a.out)
