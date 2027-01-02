/* A fixed subset of the same touches as the full replays. No commands
 * from the host. Keep the original dwell, gesture and transition spans. */
#if defined(PROBE_WALLPAPER) || defined(PROBE_LOCK)
    SWIPE(5250, 2, 390, 70, 0), SNAP(6250, cancel),
    {6650, GLIDE, "lock", 2, 390, 395, 0}, SNAP(8100, unlocked),
#else
    {5100, GLIDE, "lock", 2, 390, 395, 0}, SNAP(6900, unlocked),
#endif
    /* Retain both standard timed drags, including the Home reversal. */
    {8900, GLIDE, "home", HOME_PAN_X, HOME_PAN_Y, -300, 0}, SNAP(12900, early),
/* The first client returns to the same Home before the next timer starts. */
#ifdef PROBE_FOLLOW
#define HANDOFF(at, label) SNAP(at, label)
#else
#define HANDOFF(at, label) SNAP(at, final_home)
#endif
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
#elif defined(PROBE_SERVICES)
    /* PID 1 launches the next client only after the Home readback. */
    {13200, MAPS, NULL, 0, 0, 0, 0}, SNAP(30000, sync),
    LEAVE(35000), SNAP(39000, sync_home),
    SNAP(55800, share), LEAVE(60800), SNAP(64800, share_home),
    SNAP(81600, transfer), LEAVE(86600), SNAP(90600, final_home),
#elif defined(PROBE_INTERACTION)
    /* Keep Calculator alive across lock, resume, Home and the warm raise. */
    OPEN_TILE(14400, CALC), SNAP(18400, zero),
    SHORT_KEY(19700), SHORT_KEY(21800), SNAP(22700, locked_again),
    SWIPE(23400, 477, 450, -390, 0), SNAP(25200, resumed),
    LEAVE(26600), SNAP(28200, calc_home), OPEN_TILE(29900, CALC), SNAP(31800, raised),
    LEAVE(33100), SNAP(35100, raised_home),
    OPEN_TILE(36400, CLOCK_APP), SNAP(40400, clock),
    {40900, CONTACT, NULL, 443, 590, 1, 0}, SNAP(41200, add_pressed),
    {41700, CONTACT, NULL, 0, 0, 0, 0}, SNAP(43300, alarm),
    {44300, CONTACT, NULL, 384, 72, 1, 0}, SNAP(44600, save_pressed),
    {45100, CONTACT, NULL, 384, 192, 1, 0}, {45300, CONTACT, NULL, 0, 0, 0, 0},
    SNAP(46300, save_released), PRESS(46800, 96, 72), SNAP(48700, cancelled),
    LEAVE(50000), SNAP(52800, clock_home),
    OPEN_TILE(54100, NOTES), SNAP(58000, notes), PRESS(58700, 240, 816),
    SNAP(61100, note), PRESS(61900, 456, 580), PRESS(62500, 408, 580),
    PRESS(63100, 168, 580), PRESS(63700, 216, 580), SNAP(64900, text),
    {65600, MAPS, NULL, 0, 0, 0, 0}, PRESS(65800, 387, 55), SNAP(67900, stored),
#elif defined(PROBE_SHARE)
    {13200, MAPS, NULL, 0, 0, 0, 0}, SNAP(30000, share),
    LEAVE(35000), SNAP(39000, final_home),
#elif defined(PROBE_MEDIA)
    {13200, MAPS, NULL, 0, 0, 0, 0},
    {18800, DEFAULT_ACTION, "/run/action-photo", 0, 0, GALLERY_APP, 0}, SNAP(28300, photo),
    LEAVE(29900), SNAP(33000, photo_home),
    {34200, DEFAULT_ACTION, "/run/action-next", 0, 0, GALLERY_APP, 0}, SNAP(39300, next_photo),
    LEAVE(40600), SNAP(43500, next_home),
    {44600, DEFAULT_ACTION, "/run/action-song", 0, 0, MUSIC_APP, 0}, SNAP(53800, audio),
    LEAVE(55200), SNAP(58100, audio_home),
    {59400, DEFAULT_ACTION, "/run/action-list", 0, 0, MUSIC_APP, 0}, SNAP(63700, list_first),
    SNAP(75400, list_second), LEAVE(77100), SNAP(80200, list_home),
    {81500, DEFAULT_ACTION, "/run/action-again", 0, 0, MUSIC_APP, 0}, SNAP(86300, audio_again),
    LEAVE(88600), SNAP(92500, final_home),
#elif defined(PROBE_LOCAL_ACTIONS)
    /* No app launch taps. The UID 1000 client asks libcontentaction for
     * the two defaults. Inspect its live models before the second capture. */
    {14000, DEFAULT_ACTION, "/run/local-contact", 0, 0, CONTACTS_APP, 0}, SNAP(22500, card),
    LEAVE(23800), SNAP(27000, contact_home),
    {28000, DEFAULT_ACTION, "/run/local-message", 0, 0, MESSAGING_APP, 0},
    {36000, MAPS, NULL, 0, 0, 0, 0}, SNAP(39000, opened),
    /* Messaging's Inbox button marks the displayed group as read. Match
     * History's return and readback intervals without tapping a thread. */
    PRESS(39700, 54, 70), SNAP(42100, updated),
    LEAVE_UP(44300), SNAP(47600, final_home),
#elif defined(PROBE_TRANSFER)
    {13200, MAPS, NULL, 0, 0, 0, 0}, SNAP(30000, transfer),
    LEAVE(35000), SNAP(39000, final_home),
#elif defined(PROBE_CAMERA)
    OPEN_TILE(13800, CAMERA_APP), SNAP(25300, camera_prompt),
    PRESS(26400, 240, 645), {27200, MAPS, NULL, 0, 0, 0, 0}, SNAP(28100, viewfinder),
    /* Stock flash selector. One unlit exposure, then one forced pulse. */
    PRESS(28600, 432, 44), PRESS(29300, 432, 281), SNAP(30200, viewfinder_again),
    PRESS(30900, 240, 794), SNAP(32500, shutter),
    PRESS(33300, 432, 44), PRESS(34100, 432, 209), PRESS(35300, 240, 794),
    LEAVE(39200), SNAP(44700, final_home),
#elif defined(PROBE_TERMINAL)
    PRESS(13600, 380, 17), SNAP(15600, menu), PRESS(16300, 240, 725),
    SWIPE(18200, 240, 720, 0, -260), SNAP(20500, terminal_scrolled),
    OPEN(21200, TERMINAL_APP, TILE_X(TERMINAL_APP), TILE_Y(TERMINAL_APP) - 64),
    {24900, MAPS, NULL, 0, 0, 0, 0}, SNAP(26300, terminal),
    /* Type id and Return with the original Maliit keyboard. */
    PRESS(27500, 360, 580), PRESS(28200, 144, 655), PRESS(28900, 433, 816),
    SNAP(31000, output), LEAVE(32300), SNAP(34600, minimized),
    SWIPE(35500, 391, 600, -324, 0), SNAP(37900, task),
    OPEN(38800, TERMINAL_APP, 95, 225), SNAP(41700, resumed),
    {43000, MINIMIZE, NULL, 210, 1, 0, 690}, SNAP(46400, closed),
    SWIPE(47800, 60, 600, 324, 0), SNAP(50200, launcher),
    /* Closing the last task resets the launcher to the top. */
    SWIPE(51200, 240, 720, 0, -260),
    OPEN(53800, TERMINAL_APP, TILE_X(TERMINAL_APP), TILE_Y(TERMINAL_APP) - 64),
    SNAP(58800, fresh_shell), LEAVE(60000), SWIPE(62100, 240, 420, 0, 260), SNAP(64600, final_home),
#elif defined(PROBE_ANGRYBIRDS)
#ifdef PR13_OVERLAY
    SHOW_LOWER_ROWS(13400) SNAP(15500, game_scrolled),
    {15800, MAPS, NULL, 0, 0, 0, 0},
    OPEN(16600, ANGRY_BIRDS_APP, TILE_X(ANGRY_BIRDS_APP), SCROLLED_Y(ANGRY_BIRDS_APP) + HOME_ROW_PITCH),
#else
    SWIPE(13400, 240, 720, 0, -260), SNAP(15500, game_scrolled),
    {15800, MAPS, NULL, 0, 0, 0, 0},
    OPEN(16600, ANGRY_BIRDS_APP, TILE_X(ANGRY_BIRDS_APP), TILE_Y(ANGRY_BIRDS_APP) - 64),
#endif
    SNAP(26000, startup), SNAP(29500, menu), PRESS(31000, 240, 427),
    SNAP(34000, levels), PRESS(35500, 423, 213), SNAP(39000, tutorial),
    PRESS(40200, 103, 593), SNAP(41100, view), SNAP(45000, stage),
    SWIPE(46400, 172, 202, -40, -90), SNAP(47100, flight), SNAP(50000, landed),
#ifdef PR13_OVERLAY
    LEAVE(51900), SHOW_UPPER_ROWS(54000) SNAP(57000, final_home),
#else
    LEAVE(51900), SWIPE(54000, 240, 420, 0, 260), SNAP(57000, final_home),
#endif
#elif defined(PROBE_APPGL)
    {13200, MAPS, NULL, 0, 0, 0, 0}, SNAP(30000, appgl),
    SNAP(39000, final_home),
#elif defined(PROBE_MAPS)
#define FIRST_END 39000
    {13200, MAPS, NULL, 0, 0, 0, 0}, PRESS(21000, 240, 716), SNAP(28000, maps),
    LEAVE(35000), HANDOFF(FIRST_END, maps_home),
#elif defined(PROBE_MAPS_CLEAN)
    {13200, MAPS, NULL, 0, 0, 0, 0}, OPEN_TILE(13500, MAPS_APP), SNAP(19500, maps_account),
    PRESS(21500, 40, 820), SNAP(25500, maps_cancelled),
    LEAVE(27500), SNAP(31500, maps_home),
    OPEN_TILE(33500, MAPS_APP), SNAP(41500, maps_resume),
    LEAVE(43500), SNAP(47500, maps_home2),
    OPEN_TILE(49500, MAPS_APP), SNAP(57500, maps_relaunch),
    LEAVE(59500), SNAP(63500, final_home),
#elif defined(PROBE_DRIVE_CLEAN)
    {13200, MAPS, NULL, 0, 0, 0, 0}, OPEN_TILE(13500, DRIVE_APP), SNAP(19500, drive_account),
    LEAVE(21500), SNAP(25500, drive_home),
    OPEN_TILE(27500, DRIVE_APP), SNAP(34500, drive_resume),
    PRESS(36500, 40, 820), SNAP(40500, drive_exit_home),
    OPEN_TILE(42500, DRIVE_APP), SNAP(49500, drive_reopen),
    PRESS(51500, 40, 820), SNAP(55500, drive_exit_home2),
    SNAP(59500, final_home),
#elif defined(PROBE_SYNC)
    {13200, MAPS, NULL, 0, 0, 0, 0}, SNAP(30000, sync),
    LEAVE(35000), SNAP(39000, final_home),
#elif defined(PROBE_OFFICE)
#define FIRST_END 71700
    OPEN_TILE(13200, OFFICE_APP), SNAP(19700, documents),
    {20500, MAPS, NULL, 0, 0, 0, 0},
    PRESS(24000, 146, 152), SNAP(31400, first_doc),
    LEAVE(34300), SNAP(37500, pdf_home),
    OPEN_TILE(38900, OFFICE_APP), SNAP(43300, first_list),
    PRESS(44700, 159, 229), SNAP(53600, second_doc),
    LEAVE(56600), SNAP(59800, office_home),
    OPEN_TILE(61100, OFFICE_APP), SNAP(66300, office_return),
    LEAVE(68400), HANDOFF(FIRST_END, documents_home),
#elif defined(PROBE_FEEDS)
#define FIRST_END 56200
    OPEN_TILE(13200, FEEDS_APP), SNAP(19300, channels),
    {20200, MAPS, NULL, 0, 0, 0, 0}, SNAP(26000, incoming),
    PRESS(27000, 175, 174), SNAP(30300, articles),
    PRESS(31300, 175, 166), SNAP(35500, post),
    PRESS(38100, 44, 818), SNAP(41000, updated),
    LEAVE(45000), SNAP(47800, feed_home),
    OPEN_TILE(49000, FEEDS_APP), SNAP(52400, feed_return),
    LEAVE(53200), HANDOFF(FIRST_END, feeds_home),
#elif defined(PROBE_SEARCH)
    OPEN_TILE(13200, CONTACTS_APP), SNAP(16700, book_intro),
    PRESS(17300, 240, 750), SNAP(18800, contacts), PRESS(19300, 49, 816),
    SNAP(22450, form), PRESS(22700, 49, 668), PRESS(23300, 360, 580), PRESS(24000, 119, 581),
    SNAP(25400, name), PRESS(26400, 384, 76), SNAP(29900, saved),
    LEAVE(31400), SNAP(33000, contact_home),
    /* Let the stock session process pending updates while the display
     * is idle. Resume via the same MCE and Nokia Swipe path as at boot. */
    SHORT_KEY(34500), SHORT_KEY(65600), SNAP(66600, locked_again),
    SWIPE(67500, 477, 450, -390, 0), SNAP(69800, awake),
    OPEN_TILE(72600, SEARCH_APP), SNAP(76900, search),
    /* Use the Chinese catalog's original English alias. The launch
     * tap is on the result row, never on Calculator's Home tile. */
    PRESS(77800, 384, 732), PRESS(78500, 48, 654), PRESS(79200, 216, 580),
    PRESS(79900, 288, 654), PRESS(80600, 96, 654), SNAP(84500, matches),
    OPEN(85500, CALC, 120, 154), SNAP(90300, zero),
    PRESS(91600, 240, 680), PRESS(92100, 380, 330), PRESS(92600, 380, 680),
    PRESS(93100, 380, 790), SNAP(94600, five), LEAVE(95400), SNAP(97900, calc_home),
    OPEN_TILE(102900, SEARCH_APP), SNAP(106800, resumed),
    PRESS(113600, 48, 654), PRESS(114300, 360, 580), PRESS(115000, 119, 581),
    SNAP(120900, person), {122000, MAPS, NULL, 0, 0, 0, 0},
    OPEN(123600, CONTACTS_APP, 120, 154), SNAP(130000, card),
    LEAVE(131700), SNAP(134500, final_home),
#elif defined(PROBE_HISTORY)
    OPEN_TILE(13200, PHONE_APP), SNAP(17100, phone),
    PRESS(17800, 80, 818), SNAP(20000, recent), SNAP(23200, call),
    SNAP(32700, caller), SNAP(41200, renamed_call), SNAP(44300, cleared),
    PRESS(45000, 240, 818), LEAVE(46700),
    OPEN_TILE(48600, PHONE_APP), {50500, MINIMIZE, NULL, 210, 1, 0, 690},
    OPEN_TILE(52700, PHONE_APP), LEAVE(54600),
    OPEN_TILE(56600, MESSAGING_APP), SNAP(60300, messages),
    SNAP(65300, sender), SNAP(73800, renamed_sender), SNAP(77900, thread),
    {78600, MAPS, NULL, 0, 0, 0, 0}, SNAP(80900, unread),
    /* Only Messaging opens the unread thread. Revisit its list before
     * checking the existing two-bubble and live-arrival references. */
    PRESS(81800, 140, 190), SNAP(85100, opened), PRESS(85800, 54, 70), SNAP(88200, updated),
    PRESS(88900, 140, 190), SNAP(92200, conversation), SNAP(95400, received),
    SNAP(98600, empty_thread), PRESS(99300, 54, 70), SNAP(101700, inbox),
    LEAVE_UP(102300), SNAP(104500, final_home),
#elif defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK)
    OPEN_TILE(13200, NOTES), SNAP(17100, notes), PRESS(17800, 240, 816),
    SNAP(20200, note), PRESS(21000, 456, 580), PRESS(21600, 408, 580),
    PRESS(22200, 168, 580), PRESS(22800, 216, 580), SNAP(24000, text),
    {24700, MAPS, NULL, 0, 0, 0, 0}, PRESS(24900, 387, 55), SNAP(27000, stored),
#elif defined(PROBE_CLOCK)
    OPEN_TILE(13200, CLOCK_APP), SNAP(17200, clock),
    {17700, CONTACT, NULL, 443, 590, 1, 0}, SNAP(18000, add_pressed),
    {18500, CONTACT, NULL, 0, 0, 0, 0}, SNAP(20100, alarm),
    {20600, MAPS, NULL, 0, 0, 0, 0},
    /* Move off Save before releasing. Cancel must restore the empty list. */
    {21100, CONTACT, NULL, 384, 72, 1, 0}, SNAP(21400, save_pressed),
    {21900, CONTACT, NULL, 384, 192, 1, 0}, {22100, CONTACT, NULL, 0, 0, 0, 0},
    SNAP(23100, save_released), PRESS(23600, 96, 72), SNAP(25500, cancelled),
#elif defined(PROBE_RASTER)
    OPEN_TILE(14500, CALC), SNAP(18500, zero),
    PRESS(19700, 240, 680), PRESS(20200, 380, 330), PRESS(20700, 380, 680),
    PRESS(21200, 380, 790), SNAP(22300, five), LEAVE(23100), SNAP(25000, calc_home),
    SETTINGS(26000), SNAP(30300, settings), {31200, MAPS, NULL, 0, 0, 0, 0},
    {32600, GLIDE, "settings", 361, 585, 0, -246},
    {37500, PAN, "middle", 361, 585, 0, -160}, SNAP(40100, settled),
    LEAVE(41200), SNAP(43500, final_home),
#elif defined(PROBE_DENSITY)
    SNAP(13600, dense_home), OPEN_TILE(16400, CALC),
    SNAP(20400, zero), SNAP(21400, dense_calc),
    PRESS(23800, 240, 680), PRESS(24300, 380, 330), PRESS(24800, 380, 680),
    PRESS(25300, 380, 790), SNAP(26400, five), LEAVE(27200), SNAP(29100, calc_home),
    SETTINGS(30000), SNAP(33800, settings), SNAP(34800, dense_settings),
    {35800, MAPS, NULL, 0, 0, 0, 0}, LEAVE(37700), SNAP(40000, final_home),
#elif defined(PROBE_LAUNCH)
    OPEN_TILE(13200, CALC), SNAP(17200, zero), {17800, MAPS, NULL, 0, 0, 0, 0},
    LEAVE(18600), SNAP(20200, calc_home), OPEN_TILE(21900, CALC), SNAP(23800, raised),
#elif defined(PROBE_LOCK)
    OPEN_TILE(14400, CALC), SNAP(18400, zero), {19000, MAPS, NULL, 0, 0, 0, 0},
    SHORT_KEY(19700), SHORT_KEY(21800), SNAP(22700, locked_again),
    SWIPE(23400, 477, 450, -390, 0), SNAP(25200, resumed),
#elif !defined(PROBE_PHONE) && !defined(PROBE_DRIVE) && !defined(PROBE_MAIL) && !defined(PROBE_ACCOUNTS) && !defined(PROBE_VIDEO)
#error Missing probe schedule
#endif

/* Keep the standalone timeline, including its process inspection. In a
 * pair put its first action (13200 ms) 1 s after the captured Home. */
#ifdef PROBE_FOLLOW
#define FOLLOW(at) (FIRST_END + 1000 + at - 13200)
#define INSPECT(at) {FOLLOW(at), MAPS, NULL, 1, 0, 0, 0}
#else
#define FOLLOW(at) at
#define INSPECT(at) {at, MAPS, NULL, 0, 0, 0, 0}
#endif
#if defined(PROBE_DRIVE)
    INSPECT(13200), OPEN_TILE(FOLLOW(13500), DRIVE_APP), SNAP(FOLLOW(24000), drive_terms),
    PRESS(FOLLOW(26000), 354, 781), SNAP(FOLLOW(34000), drive), LEAVE(FOLLOW(40000)),
#ifdef PROBE_NAVIGATION_COMMS
    SNAP(FOLLOW(46000), drive_home),
#else
    SNAP(FOLLOW(46000), final_home),
#endif
#endif

#ifdef PROBE_PHONE
/* In the four-client run Drive returns at 72800 ms. The schedule test
 * compares every shifted action and inspection with the individual runs. */
#ifdef PROBE_NAVIGATION_COMMS
#undef FIRST_END
#define FIRST_END 72800
#define PHONE(at) FOLLOW(at)
#define PHONE_INSPECT 2
#else
#define PHONE(at) at
#define PHONE_INSPECT 0
#endif
    OPEN_TILE(PHONE(13200), PHONE_APP), SNAP(PHONE(17100), phone), LEAVE(PHONE(17800)),
    OPEN_TILE(PHONE(19700), PHONE_APP), {PHONE(21600), MINIMIZE, NULL, 210, 1, 0, 690},
    OPEN_TILE(PHONE(23800), PHONE_APP), LEAVE(PHONE(25700)),
    OPEN_TILE(PHONE(27700), MESSAGING_APP), SNAP(PHONE(31400), messages),
    PRESS(PHONE(32000), 240, 686), SNAP(PHONE(35600), compose),
    {PHONE(36200), MAPS, NULL, PHONE_INSPECT, 0, 0, 0}, PRESS(PHONE(36800), 72, 72), SNAP(PHONE(39200), inbox),
    LEAVE_UP(PHONE(39800)), HANDOFF(PHONE(42000), phone_home),
#undef PHONE_INSPECT
#undef PHONE
#undef FIRST_END
#ifdef PROBE_NAVIGATION_COMMS
#define FIRST_END 102600
#undef INSPECT
#define INSPECT(at) {FOLLOW(at), MAPS, NULL, 3, 0, 0, 0}
#else
#define FIRST_END 42000
#endif
#endif
#undef HANDOFF
#if defined(PROBE_MAIL)
    OPEN_TILE(FOLLOW(13200), MAIL_APP), SNAP(FOLLOW(28000), mail),
    PRESS(FOLLOW(30000), 240, 758), SNAP(FOLLOW(38000), mail_accounts),
    INSPECT(40500), LEAVE(FOLLOW(43000)), SNAP(FOLLOW(47000), final_home),
#elif defined(PROBE_ACCOUNTS)
    OPEN_TILE(FOLLOW(13200), ACCOUNTS_APP), SNAP(FOLLOW(25000), accounts),
    PRESS(FOLLOW(27000), 240, 680), SNAP(FOLLOW(33000), providers),
    SWIPE(FOLLOW(35000), 240, 650, 0, -400), SNAP(FOLLOW(41000), providers_more),
    PRESS(FOLLOW(43000), 180, 622), SNAP(FOLLOW(52000), email_setup),
    INSPECT(53500), PRESS(FOLLOW(56500), 38, 818), SNAP(FOLLOW(62500), email_return),
    LEAVE(FOLLOW(64500)), SNAP(FOLLOW(68500), final_home),
#elif defined(PROBE_VIDEO)
    OPEN_TILE(FOLLOW(13200), VIDEO_APP), SNAP(FOLLOW(27000), videos),
    INSPECT(28500),
    PRESS(FOLLOW(30000), 240, 240), SNAP(FOLLOW(32000), playing_a),
    SNAP(FOLLOW(35000), playing_b),
    LEAVE(FOLLOW(50000)), SNAP(FOLLOW(54000), final_home),
#endif
#undef FIRST_END
#undef INSPECT
#undef FOLLOW
