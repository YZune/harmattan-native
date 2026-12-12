/* The PR1.3 archive has a zh_CN entry. MeeGo catalogs use plain zh. */
#ifdef WITH_CHINESE
#define SESSION_LANG "zh_CN"
#define SESSION_CATALOG "zh"
#else
#define SESSION_LANG "en_US.UTF-8"
#define SESSION_CATALOG "en"
#endif
