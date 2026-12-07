#ifndef G2_ARABIC_LAYOUT_H
#define G2_ARABIC_LAYOUT_H
#include <stdint.h>

/* One logical UTF-8, Arabic-base line to visual left-to-right glyph order.
 * Nonnegative result is the number of UTF-16 code units written. Valid UTF-8
 * outside the supported set is shown as '?', tab as a space, and RTL brackets
 * are mirrored. Output is untouched on error: -1 malformed UTF-8, control
 * character or a leading combining mark, -2 more than 64 characters or output
 * capacity exceeded. */
int arabic_layout(const uint8_t *input, unsigned bytes, uint16_t *visual, unsigned capacity);
#endif
