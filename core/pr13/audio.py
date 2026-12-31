"""Locked PR1.3 audio jobs, service inputs and NGFD event/profile resources."""

PULSE = 'pulseaudio'
TONE = 'xsession/tonegend'
TONES = 'com.Nokia.Telephony.Tones'
MAINLOOP = 'lib/libpulse-mainloop-glib.so.0'
MAINLOOP_SOURCE = ('/usr/lib/libpulse-mainloop-glib.so.0.0.4', '538b33a975d8f9bb643d230ae9cba714202d1f9f93acd7e51dc2c1d81b6c1d4b')

JOBS = {
    'etc/init/pulseaudio.conf': 'b2f970bd4af066ada2cf6ed33207091cb82ff2dd6a8059d722f1c740f56b0db7',
    'etc/init/xsession/tonegend.conf': '6f3ffc3ea91f6bfd87091123809371d45f106d91a4c7e993c3d805bc70f48198',
}

DAEMONS = {
    'usr/bin/tonegend': 'ab8c52684619fb69f122239eefe46ed34470f78ffb1ca1194abe27c80695f776',
    'usr/lib/mce/modules/libaudiorouting.so': '5c7cab414576971034a6236408c81e98c02df3dd1597b437d36a2a4ae87c1c6a',
    'etc/pulse/x-maemo-stream-restore.table': '7a9e6e99923c24cabb2319d585ae1aeb3a51bd0791d7d3ad044308f4608f08ef',
    'etc/pulse/x-maemo-route.table': '02c544128e1aae6218c59ce0ef4c88c9daa8b100e26a52689eb36c71c3e689ac',
}

PLUGINS = {
    'usr/lib/ngf/libngfd_gst.so': '3baff8280c20d93d6c6b4beb4f5ab09aef94a5f1567824ec6ab58fc5837a4fc4',
    'usr/lib/ngf/libngfd_tonegen.so': '207785cb791e865804736c5de1ee712493c9821528285433e8882be5af821f6c',
    'usr/lib/ngf/libngfd_streamrestore.so': '755ce55492d2e3fda11fca416b7948126872936c0dbd0b48c75aa6aa6e29cf45',
    'usr/lib/ngf/libngfd_callstate.so': 'd2b8300637566d0691e0fac8102a8dc98473cc025232f3a6d77fe7bef04d10c9',
    'usr/lib/ngf/libngfd_mce.so': 'f790123f7f186949b71e66e971b4034f998ad87428775eca6dd894c679293e8f',
    'usr/share/ngfd/plugins.d/gst.ini': '56582a2f75d8fd4651d758f60b2e830823fcce724734bf9c0ebf7def7fc12a9b',
    'usr/share/ngfd/plugins.d/streamrestore.ini': 'dada96adcc4dd0a20bfe331da3fd2eb126b456fe4001bf4191467103552fc282',
}

# Total uncompressed bytes of the locked UI and fallback sounds below.
SOUND_BYTES = 2_163_744
SOUNDS = {
    'usr/share/sounds/ring-tones/Calendar 1.mp3': '6c57564c3a4119a645c2e539ca437e2134fa54f10373ef85dc7b2a5567973369',
    'usr/share/sounds/ring-tones/Chat alert.wav': '3e51d3f5da63e683a9a72e6e0c6e380de3a8e02d90fdf18305a155cef292d0f2',
    'usr/share/sounds/ring-tones/Clock 1.mp3': '64d6253831dea1ad0fbeaee9ed021b9b27815f56a1683e093d971301e27a5ba8',
    'usr/share/sounds/ring-tones/Email 1.mp3': 'f5b2e728870be0d841080b98e40962f80f46ab27c79259d8115659b4215a04cd',
    'usr/share/sounds/ring-tones/Message 1.mp3': '5cb2180b001c6fb498a6d9a85c5af903e118a02aaa675e53f5f3f518a22a0c1b',
    'usr/share/sounds/ring-tones/Nokia tune.mp3': '8d58fb4506cbd17db7dd2314922538a9d30088c77ba0bd5adce1e9df785bd82d',
    'usr/share/sounds/ui-tones/snd_accessory_connected.wav': '3a56a35810b0fcad877a0aec9b60a708c2c4dbbb08c2097280593e6f34ab6be6',
    'usr/share/sounds/ui-tones/snd_accessory_disconnected.wav': '5098a42b4339a758f6b18129b213600bb0e040181324b1b4425d583769b2ac6e',
    'usr/share/sounds/ui-tones/snd_battery_low.wav': '62a5a1c86581d5c9cad968ee4cfa12ba153ef931635ae26f65f938d586134db0',
    'usr/share/sounds/ui-tones/snd_chat_fg.wav': 'd999ae5d5240734c643af529567f7605e5e08cee37ec10f4189a63c82649a97a',
    'usr/share/sounds/ui-tones/snd_default_beep.wav': '93ac3cc064aea6c38b37053bbbcb1d583596637dd6dcd72887a70ada920f3fb0',
    'usr/share/sounds/ui-tones/snd_information.wav': '01a503aa7dfad4abec5a8da71dede65b1499b735eeedd68fd4b4f474ce9762fa',
    'usr/share/sounds/ui-tones/snd_message_fg.wav': 'd999ae5d5240734c643af529567f7605e5e08cee37ec10f4189a63c82649a97a',
    'usr/share/sounds/ui-tones/snd_message_in_call.wav': '1febe790366f6885e4b7b18368fc23166138a32a754a11ed84c077cccfd764d5',
    'usr/share/sounds/ui-tones/snd_profile_ringer_level.wav': '7690125aebbbf90887ede88d277497e928548782909775746136bbe4481fc41f',
    'usr/share/sounds/ui-tones/snd_query.wav': 'ac0a2519e6b92954192ff22ced4c2a46e6e7c2c38f7e73b7729628668cbfe0a5',
    'usr/share/sounds/ui-tones/snd_query_strong.wav': 'ac0a2519e6b92954192ff22ced4c2a46e6e7c2c38f7e73b7729628668cbfe0a5',
    'usr/share/sounds/ui-tones/snd_recharge_battery.wav': '6a3d954eb020f4abfb4c0a660e7694f87e514a32918e795c58220c39c000fc2a',
    'usr/share/sounds/ui-tones/snd_volume_max.wav': 'cc83d915dbddd1df708af81c47b9a2c8ae34413477beed2576f1235f58e12404',
    'usr/share/sounds/ui-tones/snd_volume_min.wav': '335cf4a943d217ca8f5eb8e6bab314734d3b4634cb3b3429b6e49198c43d4b1d',
    'usr/share/sounds/ui-tones/snd_warning.wav': '164387a924c4a01b8b52ca3883d166e043a355b89b6844ebd5678beeefb33a43',
    'usr/share/sounds/ui-tones/snd_warning_strong.wav': 'ce637e06da604e081c068920e6a6cf9fdb61b4e332b1e43c71507b889c926291',
}
