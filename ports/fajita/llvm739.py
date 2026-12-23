"""Verified 7.3.9 output identities for upstream LLVM 22.1.8.

The original inputs.json remains the source of all source and board pins and
the pre-migration output identities needed for archived images.
"""
from image import require

OFFLINE = {
    'archive': 'e851cf6f8a27176a18afced567db10e57e4d85d94a306c10e2a4d42237847219',
    'config': 'eddf8a21046f313e2508685bba80ac8162c3192731344356080b868f27b829b0',
    'dtb': 'c15f0385c6350f508d120f9184c240d12bfb3a22b94a0a1b9d80d0120a9b061a',
    'panel_dtb': '456f4b994ec0e37b5775c4b2b0b57e5079cf2c562fd21f9b63e69b26082feddf',
    'vmlinuz': '57136ffde2a0cb5ec8a85113df6ba7d1e50d2ab660e2e142e77e01e66d8b87b3',
}
MODULES = {
    'algif_hash.ko': (16296, 'cb64d9d868983c59b93c558111017198e962b16c139232a2d9697687fc20a268'),
    'bq27xxx_battery.ko': (43856, '2bc5c7d6058f3c82dc3f5ea8081c435d4887c05261514c2e3f484f0996a264f3'),
    'bq27xxx_battery_i2c.ko': (24952, '2f76c9d0e043c2deba5a66db65addd61c1ef0aac6dd473d5c614604aeaaf3a9e'),
    'fajita_accel.ko': (11096, 'f7549ee1118df5bafc37d7c62b7edcb8c4df337c54b4c2b6034d8114e6b736fb'),
    'fajita_ams641rw.ko': (22240, '4108fbd91c57629bb1eae86be2f74765e2905e86859b5a352cb07ac125a339cb'),
    'fajita_apds.ko': (12080, '401aeca492fe8793044fb94bdb2db3c45374958d42a7edb822abf354bcdd7e44'),
    'fajita_panel_state.ko': (8832, '56a550800b508db88be4cf65d2a41419003282efdb919ac330d84c7d6fdaa440'),
    'fajita_vibra.ko': (40160, '9293c5d948bf33cc4194e84ef5116300c8583a0aa95eb9151cfe7e0995a6bf98'),
    'fastrpc.ko': (51208, '1cd7ebcfc0185615747826e36d3864d9e89c62248655ee9bd7572ff431f2d318'),
    'gpi.ko': (50560, '25486994277ac3acdc0f17261740964f98564c8f8e831fe17911286d81982a42'),
    'gpio-wcd934x.ko': (9624, '233a9a6fb16c257cb2eadac1797fd7c07b7735cf7bb9f4a77df4fb56807cf705'),
    'lpasscc-sdm845.ko': (10328, 'f62fece0aba3295959679fac9204a71894f2372f3e78fa19afdd3bea39f6c20a'),
    'q6adm.ko': (18480, 'a57483de5b9f48dd51bf11380052828d73c6d352aef6885f04a7703e451ee189'),
    'q6afe-clocks.ko': (12184, 'cdf69784811e63ce227116f7f0f72bf6f5d734188c23315ec85b37c064a9170e'),
    'q6afe-dai.ko': (105528, 'db61bff43310ae7d4627775bd39ea926049b2b115fc94fe83aa3aa46e8e043fe'),
    'q6afe.ko': (29864, '5905d627971175f8db981b7ff7b37c28efe0e39f6013f7dd22a70b9173a05cc0'),
    'q6asm-dai.ko': (45928, '0e8cc3f1b68781695b3ab74d890467ddf83990cbc8bb5050e231e0c4862460f0'),
    'q6asm.ko': (35160, 'bf69d3efccfb3c9a3716ee2ed6a2dbda003ecf050fcec3282aa6d13d36ca03bd'),
    'q6core.ko': (13648, '65321da95a1c6efdc96187e16dcf6b77444ae17a754588a4bde2094f59dd4496'),
    'q6cvp.ko': (11664, '3df8bb69e55a01bf2151f0672f7d30ce4706639d09d5277e23d93b5abfbace5c'),
    'q6cvs.ko': (7312, '5ff95424a717ae8cd64cf3ca2d618e7ee8fccdb7df69907d2e27ae99ee441fdb'),
    'q6mvm.ko': (10592, '7b42cfb0a6c4dd3d81090939076265dbd296e25736c065a5fcdf3181dcb51bcb'),
    'q6routing.ko': (719760, '411c58c50cd884f74acd5d7d7139b4a7eda65946b011da25f7595546a54383a4'),
    'q6voice-common.ko': (15224, '28e1f87a02b7bcaf9744388170876a499f950adcee58be79985f4b24ceddb6f2'),
    'q6voice-dai.ko': (175488, '60946a3ab7b357f41800b400ff9336d99fb21ed771b56331f95b1f0bfde2fcb9'),
    'q6voice.ko': (13808, '44e3b1955c70f35f370ae33e4028881fefc2a50736fcc47bd47b8af513d62ea8'),
    'qcom-spmi-rradc.ko': (19952, 'fb3d1cba04ee21e9a7a7ab683605a711d43ed939cbbd3c3c6032d45ec3d817e2'),
    'qcom_common.ko': (18728, '945e7177705ebc18cceff150c2c8ab4bb19f2ed94fc3bda22de3d9547b8bd012'),
    'qcom_glink_smem.ko': (11336, '153523c3658cbb07785177b20c07e5c0a6b161555927efedd7677b4aa09f3562'),
    'qcom_pil_info.ko': (8312, '1900d3c3d4f9e348d7bc1713f133b1ce7113a8cc99503fbb06546946750e65b2'),
    'qcom_q6v5.ko': (14496, '16de7cb138d14e129fee21dcf0e016c3b0b60fa08a5237a64722d8dc76741e37'),
    'qcom_q6v5_pas.ko': (78248, '26a0c9be59a87555aa2c02248f50be60b5741d2539a76b87ae3743513d007213'),
    'qcom_smbx.ko': (24568, '0d7d23b7410f31877945a5f8b9d15448dae7cef575c7e727a330fcb94c896a21'),
    'qcom_sysmon.ko': (23688, '571ccb5ca4a34b30d627a59e6b17d5589c1e573ed8e36fb86500544ac4b0ec64'),
    'qrtr-smd.ko': (8848, '3ecf720d6e813d8c8903f577d29933384610f5f71dc007d5595de3d1e487467f'),
    'qrtr.ko': (69160, '18be09ec1957523636238c7329ce26d7f886cfd4758a9648494c480a38326720'),
    'regmap-slimbus.ko': (6616, '4d93f2330c041a89893eaa90bc9373c89e24122fa0489a61ef1f5b1c5c6aea92'),
    'rmi_core.ko': (87512, 'f8d8cf9bbb610a5193fe56dcb8b4e6eb0903ffc07d99abaf4672932f26882971'),
    'rmi_i2c.ko': (14400, '1335cb4b1eb45ecbf6f11940e19d1340b8fd32e22681b1eeb007df44f690abb5'),
    'slim-qcom-ngd-ctrl.ko': (36568, '5a8a27b4454e80657350956c122781c0f79ea39233cf97eff1716105a16d7bf8'),
    'snd-q6dsp-common.ko': (75136, '57f36f8018a7eab38fb8bc1f6e77491140f4b887b4b5ca23a6eb38420f9ee911'),
    'snd-soc-qcom-common.ko': (20864, '4d3ea827ca4cc493fbfb09022e29136c3095501cc19d0fca0d0bfcfdef6d6f45'),
    'snd-soc-qcom-sdw.ko': (9080, 'd13e5ecffb7c7d6eadb9e1d5dcb701ba70849d8fe2eae660196787f8538b6717'),
    'snd-soc-rl6231.ko': (10160, '9cbb216558e3bcb75e6ee52230db5eff2ff395d8d51f6a7b59635d7d4bb2bc14'),
    'snd-soc-rt5663.ko': (114096, '0e2de7485dd8817b5368b32100b6dbc2e9dda2726234a0f11fc7e7d79eb95325'),
    'snd-soc-sdm845.ko': (19288, '6cd4cb9ae521b1ebf24b0d3a614ff44de4f37c2f6a8feaddd723dba5a80ffd8b'),
    'snd-soc-tfa98xx.ko': (307720, '41411b0ecddec5c6ae134bd9451aa2a94ec505318af295279d4b3dc176979c13'),
    'snd-soc-wcd-classh.ko': (24088, 'c069c279f788b40c97479210af02fbabf2f268c52e9be95f9c7992c73df0c2d4'),
    'snd-soc-wcd-common.ko': (10288, 'f936e6c858679204e98efacc149732fad4e22524ae775d8515e761135ab3c270'),
    'snd-soc-wcd-mbhc.ko': (35808, '7389d894b5549125ff02d942552c6b78b5d15f5fe42143afa04abdcf6575e70d'),
    'snd-soc-wcd934x.ko': (380088, 'ad8929f36d5c9ca4ed99bc6e72beef4cb5c7d372821e7b052f6d751f80c0b19e'),
    'soundwire-bus.ko': (170472, 'ebca8ab060b1199b9b49064b2d1d9d39115281fc8f6bfece62978202d628bd81'),
    'uinput.ko': (25456, '1a837ba05e60da0d8a9f920c07e9c9628e5bedffae8c7d01a5a80b734a03cb8f'),
    'wcd934x.ko': (13688, '5e3cadb5714d9e700aa5a1307f8e70a6a62d20c03505f09b6f61f88f4d838c0b'),
}
STATION = {
    'archive': 'e9a837e7af1b183258830b05f8a3ccb07a1c2d4f83a0cc11604c91d921991555',
    'config': '3afd402fb6e455e197d3a69e0eb39ddd41ae2faf2735b5fafa264eaa6c73ec91',
    'dtb': '216a61bc578a03ebe77b8df6c9abe99795d3d8878ef7b6cd7920ce602af44d07',
    'panel_dtb': 'b27e61140a515f1c2ab9afa813db47e910cbce405c60e1878f400a9f620e8dd2',
    'vmlinuz': '541b2586a32ccc6a2583b2c3aae2581d51feb9b9a4f99254de3700a722060d0b',
}
RADIO_MODULES = {
    'ath.ko': (46848, '5cd9f69ade636ce987e704b227aa9acdc44112c71af4730e2c6e6b5606f7012c'),
    'ath10k_core.ko': (567240, '31b386258681042d8f45e5eabf2fd7fda169c99bcdfada0df93f1b9b3e50fbb0'),
    'ath10k_snoc.ko': (70408, 'dae8e6ec3d235b435f3bb662a44d6af958f3f3506bb395ee35cc6ebd4a1d2f20'),
    'cfg80211.ko': (1690360, '6bb408f7cfa1c793ee175cd1a5949b92194c4ff4015e4ec13301d6b7574d0705'),
    'ipa.ko': (350248, '8c217ab1d59e377f1bde77dca62a1ea0e91c48c7cb4f40921b373b6a6fa37aea'),
    'mac80211.ko': (1627688, 'c36a54d8d9f48152a8faa66358defe8bfabe813ebce44c2e7478b442db7dbf63'),
    'pwrseq-qcom-wcn.ko': (22416, '044516eb4a4dfdc9f4fb2ed43e02c79baf98d4e59db225fd147e97ecd8e2ea13'),
    'qcom_q6v5_mss.ko': (73544, 'c83284b2e6adb41528b6aa7fa7b4b5a3d55b2d364babd87e0ec0f40a0cd024f5'),
    'reset-qcom-pdc.ko': (9728, '4db45ccb57cb700f655dcdffb4d2c7a8aecd9f6a2cf05a83078c9a26c51b4413'),
    'rfkill.ko': (53480, 'a29346da6a96d131f50cce07ea341cedfd3d0c78936a488e56805365bb01b9fd'),
}
DIAGNOSTIC_ARCHIVE = '9b56f15960212697a3cbdc6920b3041d426864c88a2169fe41150e5a3a85e55a'
DIAGNOSTIC_CORE = (567240, '6a31fb96d1612ef308294cf810e075f9c54d00b025b782ea2c134778e0f8131e')


def current(base):
    require(base['modules'].keys() == MODULES.keys(), 'unexpected 7.3.9 module inventory')
    require(all(base[k] == OFFLINE[k] for k in ('dtb', 'panel_dtb')), 'unexpected 7.3.9 device trees')
    return base | OFFLINE | {'modules': {name: dict(size=size, sha256=digest)
                                         for name, (size, digest) in MODULES.items()}}


def active(meta):
    return meta.get('kernel_sha256') in (OFFLINE['vmlinuz'], STATION['vmlinuz'])
