// SPDX-License-Identifier: GPL-2.0-only
/* RM-696 TouchSense uploads one cycle of pulse-density data per effect.
 * The two halves have opposite polarity. A balanced carrier is silent.
 * The PMI8998 supplies its own carrier and brake at the board resonance. */
#define VIBRA_SLOTS 32
#define VIBRA_WORDS 306
#define VIBRA_MS 6
#define VIBRA_MAX_STEPS 18

static inline int vibra_steps(const unsigned char *wave, bool *brake)
{
	int i, delta = 0;

	for (i = 0; i < VIBRA_WORDS; ++i)
		delta += __builtin_popcount(wave[i]) -
			 __builtin_popcount(wave[i + VIBRA_WORDS]);
	/* The largest forward cycle in the PR1.3 bank differs by 1558
	 * set bits. Negative cycles request braking, never reverse drive.
	 * Cap even malformed data at 18 steps of 116 mV. */
	*brake = delta < 0;
	if (delta <= 0)
		return 0;
	if (delta >= 1558)
		return VIBRA_MAX_STEPS;
	/* Rounding down would discard the softest positive sample. */
	return (delta * VIBRA_MAX_STEPS + 1557) / 1558;
}
