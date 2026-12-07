#ifndef G2_ARABIC_RENDER_H
#define G2_ARABIC_RENDER_H
#include "layout.h"

/* An owned, tightly packed 8-bit scanline surface, including stride padding.
 * Draw one RTL-base line at the right edge. Existing pixels are composited.
 * Returns advance in pixels or a negative error with no destination writes. */
struct arabic_surface {
    uint8_t *pixels;
    uint32_t size;
    uint16_t width, height, stride, baseline;
};
int arabic_render(const uint8_t *input, unsigned bytes, const struct arabic_surface *surface);
/* Greedy whole-word wrapping at ASCII spaces and explicit LF breaks. Returns
 * the row count. Input/output must not overlap. Word overflow returns -2. */
int arabic_paragraph(const uint8_t *input, unsigned bytes, const struct arabic_surface *surface,
                     unsigned line_height);
#endif
