# SPDX-License-Identifier: GPL-2.0-only
"""An opt-in 60 Hz DSI probe for the known PJE110. Never enable fbcon or a GPU."""
from pathlib import Path

import reference
from tools.host.checks import require, sha

PORT = Path(__file__).resolve().parent
INPUTS = (PORT/'aa551.py', PORT/'aa551.rs')
PROFILE = 'AA551-P-3-A0004-1264x2780-60'
NODES = ('mdss', 'mdss_dsi0', 'mdss_dsi0_phy', 'dispcc')
ENABLE = """
DRM DRM_MSM DRM_MSM_KMS DRM_MSM_DPU DRM_MSM_DSI DRM_MSM_DSI_7NM_PHY DRM_MSM_MDSS DRM_PANEL
DRM_PANEL_BRIDGE DRM_MIPI_DSI DRM_DISPLAY_DSC_HELPER BACKLIGHT_CLASS_DEVICE SM_DISPCC_8550 QCOM_UBWC_CONFIG
IOMMU_DEFAULT_DMA_STRICT ARM_SMMU_DISABLE_BYPASS_BY_DEFAULT
""".split()
DISABLE = """
ALLOW_DEV_COREDUMP DEV_COREDUMP DEBUG_FS DRM_MSM_GPU_STATE DRM_MSM_GPU_SUDO DRM_MSM_VALIDATE_XML
IOMMU_DEFAULT_DMA_LAZY IOMMU_DEFAULT_PASSTHROUGH
DRM_MSM_MDP4 DRM_MSM_MDP5 DRM_MSM_HDMI DRM_MSM_DP DRM_FBDEV_EMULATION DRM_CLIENT_LOG DRM_PANIC
DRM_SIMPLEDRM DRM_VKMS DRM_MSM_DSI_28NM_PHY DRM_MSM_DSI_20NM_PHY DRM_MSM_DSI_28NM_8960_PHY
DRM_MSM_DSI_14NM_PHY DRM_MSM_DSI_10NM_PHY
""".split()
DRIVER = 'panel-aa551-p-3-a0004-dsc'
HEADER = 'panel-aa551-mode-commands.h'
MDSS = '/soc@0/display-subsystem@ae00000'
DSI = MDSS+'/dsi@ae94000'
PANEL = DSI+'/panel@0'
PHY = MDSS+'/phy@ae95000'
DPU = MDSS+'/display-controller@ae01000'
DISPCC = '/soc@0/clock-controller@af00000'


def driver(text):
    # Only expose the reference's preferred 60 Hz timing. Keep the vendor
    # command payloads, supplies, DSC parameters and reset delays intact.
    text = reference.panel_source(text)
    first = text.index('\n\t{\n\t\t.clock = ')
    last = text.index('\n};', first)
    modes = text[first:last].split('\n\t{\n\t\t.clock = ')[1:]
    require(len(modes) == 5 and ' * 60 / 1000,' in modes[3] and
            '2780 + 2868 + 2 + 42' in modes[3], 'unknown AA551 modes')
    text = text[:first]+'\n\t{\n\t\t.clock = '+modes[3]+text[last:]
    # Propagate the two unchecked DCS transfers to the existing error log.
    for old, new in (
        ('.brightness = 1433,', '.brightness = 640,'),
        ('\tmipi_dsi_dcs_exit_sleep_mode(dsi);',
         '\tint ret = mipi_dsi_dcs_exit_sleep_mode(dsi);\n\tif (ret < 0)\n\t\treturn ret;'),
        ('\tmipi_dsi_dcs_set_display_on(dsi);\n\n\treturn 0;',
         '\treturn mipi_dsi_dcs_set_display_on(dsi);'),
        ('"Failed to enable panel: %d\\n", ret);\n\n\treturn 0;',
         '"Failed to enable panel: %d\\n", ret);\n\n\treturn ret;'),
    ):
        require(text.count(old) == 1, 'unknown AA551 transfer or backlight')
        text = text.replace(old, new)
    return text


def display_handoff(text):
    # Backport aa7466a0f119, Nizat Mikayilli, "iommu/arm-smmu-qcom: Add
    # SM8550 MDSS compatible". Preserve the running splash only until the
    # MSM KMS driver attaches its own paging domain. No global policy change.
    before = '\t{ .compatible = "qcom,sm8450-mdss" },\n'
    extra = '\t{ .compatible = "qcom,sm8550-mdss" },\n'
    require(sha(text.encode()) == '5e99f17f316977da6408dd5d9600c89e6d8297ac1e45e85d339959d702fd3ee0'
            and text.count(before) == 1 and extra not in text, 'unknown 7.3.9 display handoff')
    return text.replace(before, before+extra)


def arm_fastboot(linux):
    """Use the normal one-boot reason before late display probing can fault."""
    path = linux/'drivers/power/reset/nvmem-reboot-mode.c'
    text = path.read_text()
    marker = '\tret = devm_reboot_mode_register(&pdev->dev, &nvmem_rbm->reboot);'
    require(sha(text.encode()) == '657e71f6da642703ad721f90a4b29e2331161ce81e94e51ede965860fe5a75c0'
            and text.count(marker) == 1, 'unknown reboot-mode driver')
    # The PMIC API can sleep, so this must run on the normal probe path.
    # Never issue bus transfers from the emergency timer or a panic handler.
    path.write_text(text.replace(marker, marker+'''
\tif (!ret) {
\t\tu32 mode;
\t\tu8 current_mode;

\t\tif (!device_property_read_u32(&pdev->dev, "mode-bootloader", &mode) &&
\t\t    mode == 2 &&
\t\t    nvmem_reboot_mode_write(&nvmem_rbm->reboot, mode) >= 0 &&
\t\t    !nvmem_cell_read_u8(&pdev->dev, "reboot-mode", &current_mode) &&
\t\t    current_mode == mode)
\t\t\tdev_info(&pdev->dev, "AA551 bootloader armed\\n");
\t}'''))


def late_display(text):
    # The RAM image has exactly one userspace service. Only its synchronous
    # drivers_probe request may bring the internal panel out of reset.
    marker = '\tmdss = msm_mdss_init(pdev, is_mdp5);'
    require(sha(text.encode()) == '092b2bbd3b57a03468663c3267a6bf7a47b4e8b79d656933a9a55b642d656f4d'
            and text.count(marker) == 1, 'unknown SM8550 MDSS entry')
    first = text.index('#include ')
    text = text[:first]+'#include <linux/pid.h>\n'+text[first:]
    return text.replace(marker, (
        '\tif (of_device_is_compatible(dev->of_node, "qcom,sm8550-mdss") &&\n'
        '\t    (system_state != SYSTEM_RUNNING || !is_global_init(current)))\n'
        '\t\treturn -ENODEV;\n\n'+marker))


def display_only(text):
    # Both msm_open() and the KMS-only driver need the same file context.
    # Only the combined/render drivers have an Adreno device to load.
    old = ('static const struct drm_driver msm_kms_driver = {\n'
           '\t.driver_features    = DRIVER_FEATURES_KMS,\n'
           '\t.open               = msm_open,')
    require(sha(text.encode()) == '4509d4e74752aa3f3de49eb33c64bca373513fc67f9be6a6febb68a75a63ec58'
            and text.count(old) == 1, 'unknown MSM KMS open path')
    return text.replace(old, old.replace('msm_open,', 'context_init,'))


def stage(linux, files, *, fastboot=False):
    if fastboot:
        arm_fastboot(linux)
    mdss = linux/'drivers/gpu/drm/msm/msm_mdss.c'
    mdss.write_text(late_display(mdss.read_text()))
    msm = linux/'drivers/gpu/drm/msm/msm_drv.c'
    msm.write_text(display_only(msm.read_text()))
    folder = linux/reference.PANEL
    (folder/(DRIVER+'.c')).write_text(driver(files[DRIVER+'.c']))
    (folder/HEADER).write_text(files[HEADER])
    with (folder/'Makefile').open('a') as out:
        out.write('\nobj-$(CONFIG_DRM_MSM_DSI) += '+DRIVER+'.o\n')

    smmu = linux/'drivers/iommu/arm/arm-smmu/arm-smmu-qcom.c'
    smmu.write_text(display_handoff(smmu.read_text()))

    # The ARM64 file check only proves that the paging code is present.
    # Provide a positive marker at the actual display-domain attachment.
    path = linux/'drivers/gpu/drm/msm/msm_iommu.c'
    text = path.read_text()
    marker = 'iommu_set_fault_handler(iommu->domain, msm_disp_fault_handler, iommu);'
    require(sha(text.encode()) == '912f862675b2dcd95b125dbfa17d028fb19ba558479a8f261058fb77f1a88b09'
            and text.count(marker) == 1, 'unknown MSM paging domain setup')
    path.write_text(text.replace(marker, marker+'\n\tdev_info(dev, "AA551 paging attached\\n");'))


def check_tree(tree):
    def active(path, compatible=None):
        n = tree.node(path)
        require(n.enabled and (not compatible or compatible in n.strings('compatible')),
                'wrong AA551 dependency '+path)
        return n

    def handle(path, compatible=None):
        value, = active(path, compatible).u32s('phandle')
        return value

    mdss = active(MDSS, 'qcom,sm8550-mdss')
    dpu = active(DPU, 'qcom,sm8550-dpu')
    dsi = active(DSI, 'qcom,sm8550-dsi-ctrl')
    phy = active(PHY, 'qcom,sm8550-dsi-phy-4nm')
    panel = active(PANEL, 'panel,aa551-p-3-a0004-dsc')
    cc = handle(DISPCC, 'qcom,sm8550-dispcc')
    gcc = handle('/soc@0/clock-controller@100000', 'qcom,sm8550-gcc')
    smmu = handle('/soc@0/iommu@15000000', 'qcom,sm8550-smmu-500')
    pd = handle('/soc@0/rsc@17a00000/power-controller')
    require(mdss.u32s('iommus') == (smmu, 0x1c00, 2) and mdss.u32s('power-domains') == (cc, 0)
            and mdss.u32s('clocks') == (cc, 2, gcc, 15, gcc, 16, cc, 61)
            and dpu.u32s('clocks') == (gcc, 15, gcc, 16, cc, 2, cc, 64, cc, 61, cc, 73)
            and dsi.u32s('clocks') == (cc, 4, cc, 7, cc, 66, cc, 56, cc, 2, gcc, 16)
            and dsi.u32s('phys') == (handle(PHY),)
            and all(n.u32s('power-domains') == (pd, 6) for n in (dsi, dpu, active(DISPCC))),
            'wrong display clocks, power or IOMMU')
    src, sink = DSI+'/ports/port@1/endpoint', PANEL+'/port/endpoint'
    output, input_ = DPU+'/ports/port@0/endpoint', DSI+'/ports/port@0/endpoint'
    require(active(output).u32s('remote-endpoint') == (handle(input_),)
            and active(input_).u32s('remote-endpoint') == (handle(output),),
            'wrong DPU to DSI connection')
    pins = '/soc@0/pinctrl@f100000'
    require(panel.u32s('reg') == (0,) and 'backlight' not in panel.props
            and panel.u32s('reset-gpios') == (handle(pins, 'qcom,sm8550-tlmm'), 133, 1)
            and active(src).u32s('data-lanes') == (0, 1, 2, 3)
            and active(src).u32s('remote-endpoint') == (handle(sink),)
            and active(sink).u32s('remote-endpoint') == (handle(src),),
            'wrong AA551 DSI wiring')
    for i, state in enumerate(('active', 'suspend')):
        reset = pins+'/sde-dsi-'+state+'-state'
        te = pins+'/sde-te-'+state+'-state'
        require(panel.u32s('pinctrl-'+str(i)) == (handle(reset), handle(te))
                and active(reset).strings('pins') == ('gpio133',)
                and active(reset).strings('function') == ('gpio',)
                and active(te).strings('pins') == ('gpio86',)
                and active(te).strings('function') == ('mdp_vsync',), 'wrong display pins')
    for n, prop, path, low, high in (
        (panel, 'vddio', '0/ldo12', 1800000, 1800000), (panel, 'vci', '0/ldo13', 3000000, 3200000),
        (phy, 'vdds', '3/ldo1', 880000, 912000), (dsi, 'vdda', '3/ldo3', 1200000, 1200000),
    ):
        path = '/soc@0/rsc@17a00000/regulators-'+path
        require(n.u32s(prop+'-supply') == (handle(path),)
                and active(path).u32s('regulator-min-microvolt') == (low,)
                and active(path).u32s('regulator-max-microvolt') == (high,),
                'wrong AA551 supply '+prop)
    require({n.path for n in mdss.children.values() if n.enabled and 'compatible' in n.props}
            == {DPU, DSI, PHY}, 'unexpected second display interface')
