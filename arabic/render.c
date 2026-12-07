#include "render.h"
struct glyph {
    uint16_t cp, offset;
    int8_t left, top;
    uint8_t width, height, advance;
};
#include "atlas.h"

static const struct glyph *lookup(uint16_t cp) {
    unsigned lo = 0, hi = sizeof glyphs / sizeof glyphs[0];
    while (lo < hi) {
        unsigned mid = lo + (hi - lo) / 2;
        if (glyphs[mid].cp < cp) lo = mid + 1;
        else hi = mid;
    }
    return lo < sizeof glyphs / sizeof glyphs[0] && glyphs[lo].cp == cp ? &glyphs[lo] : 0;
}

static void composite(const struct arabic_surface *s, const struct glyph *g, int x, int y) {
    unsigned pitch = (g->width + 1u) / 2u;
    for (unsigned row = 0; row < g->height; ++row) {
        int yy = y + (int)row;
        if (yy < 0 || yy >= s->height) continue;
        for (unsigned col = 0; col < g->width; ++col) {
            int xx = x + (int)col;
            if (xx < 0 || xx >= s->width) continue;
            unsigned pair = ink[g->offset + row*pitch + col/2];
            uint8_t intensity = (uint8_t)(17 * ((col & 1) ? pair & 15 : pair >> 4));
            uint8_t *dst = s->pixels + (unsigned)yy*s->stride + (unsigned)xx;
            if (*dst < intensity) *dst = intensity;
        }
    }
}

static int render_line(const uint8_t *input, unsigned bytes, const struct arabic_surface *s, int draw) {
    if (!s || !s->pixels || !s->width || !s->height || s->width > 576 || s->height > 288 ||
        s->stride < s->width || s->size < (uint32_t)s->height*s->stride || s->baseline > s->height)
        return -1;
    uint16_t visual[64];
    int count = arabic_layout(input, bytes, visual, 64);
    if (count < 0) return count;
    const struct glyph *resolved[64];
    int advance = 0;
    for (int i = 0; i < count; ++i) {
        resolved[i] = lookup(visual[i]);
        if (!resolved[i]) return -1;
        if (!((visual[i] >= 0x64b && visual[i] <= 0x655) || visual[i] == 0x670)) advance += resolved[i]->advance;
    }
    if (advance > s->width) return -2;
    if (!draw) return advance;
    int pen = s->width - advance, center = pen, upper = 0, lower = 0;
    for (int i = 0; i < count; ++i) {
        const struct glyph *g = resolved[i];
        if ((visual[i] >= 0x64b && visual[i] <= 0x655) || visual[i] == 0x670) {
            int below = visual[i] == 0x64d || visual[i] == 0x650;
            int y = below ? lower : upper - g->height;
            composite(s, g, center - g->width/2, y);
            if (below) lower += g->height; else upper = y;
        } else {
            int x = pen + g->left, y = s->baseline + g->top;
            composite(s, g, x, y);
            center = x + g->width/2;
            upper = y;
            lower = y + g->height;
            pen += g->advance;
        }
    }
    return advance;
}

int arabic_render(const uint8_t *input, unsigned bytes, const struct arabic_surface *s) {
    return render_line(input, bytes, s, 1);
}

int arabic_paragraph(const uint8_t *input, unsigned bytes, const struct arabic_surface *s,
                     unsigned line_height) {
    /* Keep a bounded plan so an unsupported late word cannot partially paint. */
    struct span { unsigned short begin, end; } lines[16];
    if ((bytes && !input) || !line_height || line_height > 288 ||
        render_line(0, 0, s, 0) < 0 || s->baseline >= line_height) return -1;
    if (bytes > 1024) return -2;
    if (!bytes) return 0;
    unsigned pos = 0, count = 0;
    do {
        if (count == 16 || (count + 1)*line_height > s->height) return -2;
        while (pos < bytes && input[pos] == ' ') ++pos;
        unsigned begin = pos, end = pos;
        while (pos < bytes && input[pos] != '\n') {
            unsigned word_end = pos;
            while (word_end < bytes && input[word_end] != ' ' && input[word_end] != '\n')
                ++word_end;
            int width = render_line(input + begin, word_end - begin, s, 0);
            if (width == -2 && end > begin) break;
            if (width < 0) return width;
            end = word_end;
            pos = word_end;
            while (pos < bytes && input[pos] == ' ') ++pos;
        }
        lines[count++] = (struct span){begin, end};
        if (pos == bytes) break;
        if (input[pos] == '\n') ++pos;
    } while (1);
    struct arabic_surface row = *s;
    row.height = line_height;
    row.size = line_height * s->stride;
    for (unsigned i = 0; i < count; ++i) {
        row.pixels = s->pixels + i*row.size;
        render_line(input + lines[i].begin, lines[i].end - lines[i].begin, &row, 1);
    }
    return (int)count;
}
