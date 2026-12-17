/* A fixed subset of the same touches as the full replays. No commands
 * from the host. Keep the original dwell, gesture and transition spans. */
#if defined(PROBE_WALLPAPER) || defined(PROBE_LOCK)
    SWIPE(5250, 2, 390, 70, 0), SNAP(6250, cancel),
    {6650, GLIDE, "lock", 2, 390, 395, 0}, SNAP(8100, unlocked),
#else
    {5100, GLIDE, "lock", 2, 390, 395, 0}, SNAP(6900, unlocked),
#endif
    /* Retain both standard timed drags, including the Home reversal. */
    {8900, GLIDE, "home", 390, 690, -300, 0}, SNAP(12900, early),
#ifdef PROBE_WALLPAPER
    SETTINGS(13850), SNAP(16500, settings), {17200, MAPS, NULL, 0, 0, 0, 0},
    SWIPE(17700, 321, 167, -145, 0), SNAP(19100, light),
    PRESS(20200, 223, 430), SNAP(24000, wallpaper),
    PRESS(24500, 228, 186), SNAP(26200, preview),
    LEAVE(26800), SNAP(28200, editor_home),
    SWIPE(28600, 391, 600, -324, 0), OPEN(29700, DCP_APP, 95, 225), SNAP(30600, reopened),
    PRESS(31100, 90, 35), SNAP(33700, discarded),
    PRESS(34300, 228, 186), SNAP(35900, chosen),
    PRESS(36400, 390, 35), SNAP(38500, applied),
#elif defined(PROBE_HISTORY)
    OPEN(13200, PHONE_APP, 69, 100), SNAP(17100, phone),
    PRESS(17800, 80, 818), SNAP(20000, recent), SNAP(23200, call),
    SNAP(32700, caller), SNAP(41200, renamed_call), SNAP(44300, cleared),
    PRESS(45000, 240, 818), LEAVE(46700),
    OPEN(48600, PHONE_APP, 69, 100), {50500, MINIMIZE, NULL, 210, 1, 0, 690},
    OPEN(52700, PHONE_APP, 69, 100), LEAVE(54600),
    OPEN(56600, MESSAGING_APP, 411, 100), SNAP(60300, messages),
    SNAP(65300, sender), SNAP(73800, renamed_sender), SNAP(77900, thread),
    {78600, MAPS, NULL, 0, 0, 0, 0}, SNAP(80900, unread),
    /* Only Messaging opens the unread thread. Revisit its list before
     * checking the existing two-bubble and live-arrival references. */
    PRESS(81800, 140, 190), SNAP(85100, opened), PRESS(85800, 54, 70), SNAP(88200, updated),
    PRESS(88900, 140, 190), SNAP(92200, conversation), SNAP(95400, received),
    SNAP(98600, empty_thread), PRESS(99300, 54, 70), SNAP(101700, inbox),
    LEAVE_UP(102300), SNAP(104500, final_home),
#elif defined(PROBE_PHONE)
    OPEN(13200, PHONE_APP, 69, 100), SNAP(17100, phone), LEAVE(17800),
    OPEN(19700, PHONE_APP, 69, 100), {21600, MINIMIZE, NULL, 210, 1, 0, 690},
    OPEN(23800, PHONE_APP, 69, 100), LEAVE(25700),
    OPEN(27700, MESSAGING_APP, 411, 100), SNAP(31400, messages),
    PRESS(32000, 240, 686), SNAP(35600, compose),
    {36200, MAPS, NULL, 0, 0, 0, 0}, PRESS(36800, 72, 72), SNAP(39200, inbox),
    LEAVE_UP(39800), SNAP(42000, final_home),
#elif defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK)
    OPEN(13200, NOTES, 411, 396), SNAP(17100, notes), PRESS(17800, 240, 816),
    SNAP(20200, note), PRESS(21000, 456, 580), PRESS(21600, 408, 580),
    PRESS(22200, 168, 580), PRESS(22800, 216, 580), SNAP(24000, text),
    {24700, MAPS, NULL, 0, 0, 0, 0}, PRESS(24900, 387, 55), SNAP(27000, stored),
#elif defined(PROBE_CLOCK)
    OPEN(13200, CLOCK_APP, 183, 248), SNAP(17200, clock),
    {17700, CONTACT, NULL, 443, 590, 1, 0}, SNAP(18000, add_pressed),
    {18500, CONTACT, NULL, 0, 0, 0, 0}, SNAP(20100, alarm),
    {20600, MAPS, NULL, 0, 0, 0, 0},
    /* Move off Save before releasing. Cancel must restore the empty list. */
    {21100, CONTACT, NULL, 384, 72, 1, 0}, SNAP(21400, save_pressed),
    {21900, CONTACT, NULL, 384, 192, 1, 0}, {22100, CONTACT, NULL, 0, 0, 0, 0},
    SNAP(23100, save_released), PRESS(23600, 96, 72), SNAP(25500, cancelled),
#elif defined(PROBE_RASTER)
    OPEN(14500, CALC, 297, 396), SNAP(18500, zero),
    PRESS(19700, 240, 680), PRESS(20200, 380, 330), PRESS(20700, 380, 680),
    PRESS(21200, 380, 790), SNAP(22300, five), LEAVE(23100), SNAP(25000, calc_home),
    SETTINGS(26000), SNAP(30300, settings), {31200, MAPS, NULL, 0, 0, 0, 0},
    {32600, GLIDE, "settings", 361, 585, 0, -246},
    {37500, PAN, "middle", 361, 585, 0, -160}, SNAP(40100, settled),
    LEAVE(41200), SNAP(43500, final_home),
#elif defined(PROBE_DENSITY)
    SNAP(13600, dense_home), OPEN(16400, CALC, 297, 396),
    SNAP(20400, zero), SNAP(21400, dense_calc),
    PRESS(23800, 240, 680), PRESS(24300, 380, 330), PRESS(24800, 380, 680),
    PRESS(25300, 380, 790), SNAP(26400, five), LEAVE(27200), SNAP(29100, calc_home),
    SETTINGS(30000), SNAP(33800, settings), SNAP(34800, dense_settings),
    {35800, MAPS, NULL, 0, 0, 0, 0}, LEAVE(37700), SNAP(40000, final_home),
#elif defined(PROBE_LAUNCH)
    OPEN(13200, CALC, 297, 396), SNAP(17200, zero), {17800, MAPS, NULL, 0, 0, 0, 0},
    LEAVE(18600), SNAP(20200, calc_home), OPEN(21900, CALC, 297, 396), SNAP(23800, raised),
#elif defined(PROBE_LOCK)
    OPEN(14400, CALC, 297, 396), SNAP(18400, zero), {19000, MAPS, NULL, 0, 0, 0, 0},
    SHORT_KEY(19700), SHORT_KEY(21800), SNAP(22700, locked_again),
    SWIPE(23400, 477, 450, -390, 0), SNAP(25200, resumed),
#else
#error Missing probe schedule
#endif
