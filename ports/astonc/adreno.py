# SPDX-License-Identifier: GPL-2.0-only
"""SM8550 resources for the opt-in FD740 RAM desktop. No firmware in Git."""
from pathlib import Path

from tools.host.checks import require, sha

# SQE and GMU from linux-firmware 30979b116b5c5857b72c4332db8db0ff1ca2dc08.
# The board requires the OPLUS signed ZAP, not the generic SM8550 file.
# TheMuppets/proprietary_vendor_oneplus_sm8550-common f5bb9eb92847df50c0338f15ee331b841d17dce7
ZAP = 'sm8550/aston/a740_zap.mbn'
FIRMWARE = {
    'a740_sqe.fw': '96fee336424b139100fc60b5b45a907360e4b3936d7e1d00406b9bd80ca48473',
    'gmu_gen70200.bin': '1a2a419c39046d3141fc5fed5aa7f971de2db40cc7a1d89693c3e26fad64dd98',
    ZAP: 'd099257a17184b2e5076d21dae9aebeedf8456092e71a3c5ba3de147b2f31b3f',
}
NODES = ('gpu', 'gmu', 'gpucc', 'adreno_smmu')
GPU = '/soc@0/gpu@3d00000'
GMU = '/soc@0/gmu@3d6a000'
CLOCK = '/soc@0/clock-controller@3d90000'
IOMMU = '/soc@0/iommu@3da0000'
ENABLE = ('SM_GPUCC_8550', 'FW_LOADER', 'QCOM_MDT_LOADER',
          'PM_DEVFREQ', 'DEVFREQ_GOV_SIMPLE_ONDEMAND',
          'THERMAL', 'THERMAL_OF', 'DEVFREQ_THERMAL')


def firmware(prefix):
    return {key: (prefix/Path(key).name).read_bytes() for key in FIRMWARE}


def add(tree, files):
    require(files.keys() == FIRMWARE.keys(), 'incomplete Adreno firmware')
    for key, expected in FIRMWARE.items():
        require(sha(files[key]) == expected, 'wrong Adreno firmware '+key)
        tree.file('lib/firmware/qcom/'+key, files[key])


def stage(linux):
    # Keep the AA551 KMS card independent. Only PID 1 can request the GPU
    # after the reboot reason and the first modeset have been checked.
    source = linux/'drivers/gpu/drm/msm/adreno/adreno_device.c'
    text = source.read_text()
    probe = 'static int adreno_probe(struct platform_device *pdev)\n{\n'
    require(sha(text.encode()) == '7008288b1cbbe89d76902661413ce20929cdfd6e96def151aaca31335c345af1'
            and text.count(probe) == 1, 'unknown Adreno probe')
    source.write_text(text.replace(probe, '#include <linux/pid.h>\n'+probe+
                                   '\tif (system_state != SYSTEM_RUNNING || !is_global_init(current))\n'
                                   '\t\treturn -ENODEV;\n\n'))


def check_tree(tree, enabled):
    gpu, gmu, clock, mmu = (tree.node(p) for p in (GPU, GMU, CLOCK, IOMMU))
    require(all(n.enabled == enabled for n in (gpu, gmu, clock, mmu)), 'unexpected GPU power path')
    if not enabled:
        return
    cc, = clock.u32s('phandle')
    smmu, = mmu.u32s('phandle')
    gcc, = tree.node('/soc@0/clock-controller@100000').u32s('phandle')
    require('qcom,adreno-43050a01' in gpu.strings('compatible')
            and 'qcom,adreno-gmu-740.1' in gmu.strings('compatible')
            and 'qcom,sm8550-gpucc' in clock.strings('compatible')
            and 'qcom,adreno-smmu' in mmu.strings('compatible')
            and gpu.u32s('qcom,gmu') == gmu.u32s('phandle')
            and gpu.u32s('iommus') == (smmu, 0, 0, smmu, 1, 0)
            and gmu.u32s('iommus') == (smmu, 5, 0)
            and gmu.u32s('power-domains') == (cc, 0, cc, 1)
            and mmu.u32s('power-domains') == (cc, 0)
            and gmu.u32s('clocks') == (cc, 0, cc, 3, cc, 5, gcc, 13, gcc, 32, cc, 14, cc, 6)
            and mmu.u32s('clocks') == (cc, 11, gcc, 32, gcc, 33, cc, 0), 'wrong Adreno providers')
    zap = tree.node(GPU+'/zap-shader')
    region = tree.node('/reserved-memory/gpu-micro-code-region@9b09a000')
    require(zap.enabled and zap.strings('firmware-name') == ('qcom/'+ZAP,)
            and zap.u32s('memory-region') == region.u32s('phandle')
            and region.enabled and 'no-map' in region.props
            and region.u32s('reg') == (0, 0x9b09a000, 0, 0x2000), 'unexpected ZAP reservation')
