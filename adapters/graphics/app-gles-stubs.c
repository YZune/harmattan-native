/* Application GLES adapter uses the same wire client as the compositor.
 * The compositor's internal pixmap texture helpers are inert here. */
void pixmap_unit(unsigned unit) { (void)unit; }
void pixmap_bind(unsigned unit, unsigned id) { (void)unit; (void)id; }
void pixmap_replace(unsigned target) { (void)target; }
void pixmap_deleted(unsigned count, const unsigned *ids) { (void)count; (void)ids; }
int unbinding_pixmap(void) { return 0; }
int retain_window_image(void) { return 0; }
void prepare_pixmaps(void) {}
