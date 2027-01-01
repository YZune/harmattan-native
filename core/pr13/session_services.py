"""Original PR1.3 desktop services activated by the session bus."""

MAPPER = 'usr/bin/mservicemapper'
STORE = 'usr/lib/tracker/tracker-store'
MAPPER_SERVICE = 'usr/share/dbus-1/services/com.nokia.mservicefw.service'
STORE_SERVICE = 'usr/share/dbus-1/services/org.freedesktop.Tracker1.service'
SERVICES = {
    'com.nokia.MServiceFw': (MAPPER_SERVICE, MAPPER),
    'org.freedesktop.Tracker1': (STORE_SERVICE, STORE),
}
INPUTS = {
    MAPPER: '449ce8905eee2760c7cdec6383cb7e34e210dadd2b76b7c30fedbf666bf61e43',
    MAPPER_SERVICE: '7a5fc6f572fb98cd8353d5b542b95b9737a436cbee7c5c294f731ab19e6f7cdf',
    STORE: 'fa51d39ca10302af9998d548062674565fd8155b254a4ef3caab2b46cb0000cb',
    STORE_SERVICE: '4191c603b3815bfb461478ac9ba9155b5908cfa7d46941a84719b99b0f70f799',
}
