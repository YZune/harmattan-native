/* Only these settled pages have spare time after the readback. Leave
 * the keyboard and scrolling samples and every gesture duration intact. */
#ifdef FAJITA_LINUX_739
#define IDLE_SNAP(at, name) {at, IMAGE, #name, 600, 0, 0, 0}
#else
#define IDLE_SNAP SNAP
#endif
    {5100, GLIDE, "lock", 2, 390, 395, 0}, SNAP(6900, unlocked),
    PRESS(7700, 380, 17), SNAP(9700, menu), PRESS(10400, 285, 180), SNAP(11800, louder),
    PRESS(12400, 33, 100), SNAP(13700, silent), PRESS(14200, 411, 100), SNAP(15400, ring),
    PRESS(16000, 94, 180), SNAP(17100, quiet),
    PRESS(17800, 240, 725),
    {19000, VOLUME_KEY, NULL, KEY_VOLUMEDOWN, 1, 0, 0},
    {19100, VOLUME_KEY, NULL, KEY_VOLUMEDOWN, 0, 0, 0}, SNAP(19500, key_down),
    {20100, VOLUME_KEY, NULL, KEY_VOLUMEUP, 1, 0, 0},
    {20200, VOLUME_KEY, NULL, KEY_VOLUMEUP, 0, 0, 0}, SNAP(20700, key_up),
    SNAP(23800, closed),
    OPEN_TILE(24500, CONTACTS_APP), SNAP(26700, book_intro),
    PRESS(27300, 240, 750), SNAP(28800, contacts), PRESS(29300, 49, 816),
    SNAP(32450, form), PRESS(32700, 49, 668), PRESS(33300, 360, 580), PRESS(34000, 119, 581),
    SNAP(35400, name), PRESS(36400, 384, 76), SNAP(39900, saved),
    {40300, MAPS, NULL, 1, 0, 0, 0}, LEAVE(41400), SNAP(43000, contact_home),
    OPEN_TILE(43600, CONTACTS_APP), SNAP(44800, contact_resume),
    {45500, MINIMIZE, NULL, 210, 1, 0, 690}, OPEN_TILE(47400, CONTACTS_APP),
    IDLE_SNAP(51000, contact_reopened), LEAVE(51800),
    OPEN_TILE(53400, GALLERY_APP), SNAP(55900, faces),
    PRESS(56500, 238, 550), SNAP(58400, grid), PRESS(59000, 74, 238),
    IDLE_SNAP(61300, picture), SWIPE(62100, 391, 410, -320, 0), IDLE_SNAP(64000, next),
    PRESS(64900, 230, 390), SNAP(65900, tools), PRESS(66500, 142, 817),
    IDLE_SNAP(67300, favorite), LEAVE(68400), IDLE_SNAP(69900, gallery_home),
    SHOW_LOWER_ROWS(70600)
    OPEN(71600, GUIDE_APP, TILE_X(GUIDE_APP), SCROLLED_Y(GUIDE_APP)),
    IDLE_SNAP(75500, guide), PRESS(76500, 172, 413),
    IDLE_SNAP(78700, chapter), PRESS(79700, 172, 145), IDLE_SNAP(82100, article),
    SWIPE(83300, 204, 671, 0, -426), SNAP(85400, scrolled),
#ifdef PR13_OVERLAY
    /* Keep one second between leaving Guide and scrolling the nine-row
     * launcher. Let the native rebound finish before the original shot. */
    LEAVE(87400), SHOW_UPPER_ROWS(88400)
#else
    LEAVE(88000),
#endif
    IDLE_SNAP(90000, guide_home),
    {91700, GLIDE, "home", HOME_PAN_X, HOME_PAN_Y, -300, 0}, IDLE_SNAP(96700, after_pan),
    SWIPE(98000, 391, 600, -324, 0), IDLE_SNAP(100400, switcher),
    OPEN(101200, CONTACTS_APP, 93, 613), SNAP(103100, switch_to_contacts), LEAVE(104000),
    IDLE_SNAP(105500, after_switch),
    SWIPE(106900, 391, 600, -324, 0), IDLE_SNAP(109100, events),
    SWIPE(110300, 391, 600, -324, 0), IDLE_SNAP(112100, again),
    OPEN_TILE(113000, PHONE_APP), SNAP(116900, phone), LEAVE(117600),
    /* Raise the live window, close it with Nokia Swipe, then reopen it.
     * Check the original process after Messaging has taken the foreground. */
    OPEN_TILE(119500, PHONE_APP), {121400, MINIMIZE, NULL, 210, 1, 0, 690},
    OPEN_TILE(123600, PHONE_APP), LEAVE(125500),
    OPEN_TILE(127500, MESSAGING_APP), SNAP(131200, messages),
    {131800, MAPS, NULL, 0, 0, 0, 0}, LEAVE_UP(132200),
    SHORT_KEY(134300), SHORT_KEY(136400), SNAP(137300, locked_again),
#undef IDLE_SNAP
