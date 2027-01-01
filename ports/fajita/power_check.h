    /* No reboot operation is compiled into the preview command path. */
    {5100, GLIDE, "lock", 2, 390, 395, 0}, SNAP(6900, unlocked),
    /* Home overflows one screen. Scroll to the clamped bottom, reveal the
     * full resident Power tile and open it from that position. */
#ifdef PR13_OVERLAY
    {7100, GLIDE, "scroll", 240, 720, 0, -600}, SNAP(9300, power_scrolled),
    OPEN(9900, POWER_APP, TILE_X(POWER_APP), SCROLLED_Y(POWER_APP)),
#else
    {7100, GLIDE, "scroll", 240, 720, 0, -260}, SNAP(9300, power_scrolled),
    OPEN(9900, POWER_APP, TILE_X(POWER_APP), TILE_Y(POWER_APP) - 64),
#endif
    SNAP(13100, power), {13900, MAPS, NULL, 0, 0, 0, 0},
    PRESS(15100, 175, 285), SNAP(16200, off), PRESS(17000, 240, 770), SNAP(18200, cancelled),
    PRESS(19600, 175, 285), PRESS(20900, 240, 570), SNAP(22100, off_done), PRESS(22900, 240, 770),
    PRESS(24100, 175, 408), SNAP(25300, restart), PRESS(26300, 240, 570), SNAP(27600, restart_done),
    PRESS(28700, 240, 770), PRESS(30100, 175, 534), SNAP(31300, fastboot),
    PRESS(32700, 240, 570), SNAP(33900, fastboot_done), PRESS(35300, 240, 770),
    PRESS(36700, 175, 285), SNAP(38000, waiting), SNAP(50500, expired),
#ifdef PR13_OVERLAY
    LEAVE(51800), SNAP(56000, power_home),
    OPEN(57300, POWER_APP, TILE_X(POWER_APP), SCROLLED_Y(POWER_APP)), SNAP(59800, raised),
    LEAVE(61000), {62000, GLIDE, "scroll_back", 240, 110, 0, 600}, SNAP(64000, final_home),
#else
    LEAVE(51800), {53200, GLIDE, "scroll_back", 240, 420, 0, 260}, SNAP(56000, power_home),
    OPEN_TILE(57300, POWER_APP), SNAP(59800, raised),
    LEAVE(61000), SNAP(63000, final_home),
#endif
    {64300, GLIDE, "home", HOME_PAN_X, HOME_PAN_Y, -300, 0},
    SHORT_KEY(71000), SHORT_KEY(72200), SNAP(73100, locked_again),
    /* A hold on the lock screen must not request shutdown. */
    {73900, KEY, NULL, 1, 0, 0, 0}, SNAP(75000, locked_pressed), SNAP(75900, locked_held),
    SNAP(78900, standby), SHORT_KEY(80700), SNAP(82200, after_key),
    SWIPE(83200, 2, 390, 395, 0), SNAP(85800, back_home),
    {87300, KEY, NULL, 1, 0, 0, 0}, SNAP(88400, holding),
    SNAP(89400, shutdown), SNAP(90050, logo), SNAP(91100, blank), SNAP(93800, end),
