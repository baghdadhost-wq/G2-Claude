#ifndef G2_ARABIC_RUNTIME_H
#define G2_ARABIC_RUNTIME_H
#include <stdint.h>

#define RT_LINE_CHARS 40     /* characters per visual line before breaking at a space */
#define RT_MAX_INPUT 16384   /* longer label texts are left untouched */

/* Nonzero if the UTF-8 text contains an Arabic letter that needs shaping. */
int arabic_has_letters(const uint8_t *s, unsigned n);
/* Shape and order a whole (multi-line) text into font private-use code points.
 * Returns bytes written (no terminator) or a negative error; Latin-only lines
 * are copied unchanged. */
int arabic_shape_text(const uint8_t *in, unsigned n, uint8_t *out, unsigned cap);
#endif
