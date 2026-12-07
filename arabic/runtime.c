/* Runtime Arabic for text that reaches the glasses while they run: Even AI
 * replies, Translate output, notifications and anything else shown through
 * lv_label_set_text.
 *
 * The stock lv_label_set_text entry is redirected here (one B.W). Text without
 * Arabic letters is passed through untouched on the first scan, so the boot
 * path and every non-Arabic screen behave exactly as before. Arabic text is
 * shaped and put in visual order by layout.c, each glyph is mapped to the
 * private-use code points that build_arabic_language.py adds to the fallback
 * UI font, long lines are broken at spaces, and the result is handed to the
 * stock setter, which copies it. On any error the original text is used.
 *
 * Freestanding: no libc, no writable globals. Firmware entry points are linked
 * as absolute symbols (see build_arabic_language.py).
 */
#include <stdint.h>
#include "layout.h"
#include "runtime.h"
#include "runtime_glyphs.h"

static int find_base(unsigned cp) {
    unsigned lo = 0, hi = RT_BASES;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (rt_cp[mid] < cp) lo = mid + 1; else hi = mid;
    }
    return lo < RT_BASES && rt_cp[lo] == cp ? (int)lo : -1;
}

/* Index of a combining mark in the runtime glyph table, or -1. Order matches
 * RT_MARKS in build_arabic_language.py. */
static int mark_index(unsigned cp) {
    if (cp >= 0x64b && cp <= 0x655) return (int)(cp - 0x64b);
    if (cp == 0x670) return 11;
    return -1;
}

static unsigned put_utf8(uint8_t *o, unsigned cp) {
    if (cp < 0x80) { o[0] = (uint8_t)cp; return 1; }
    if (cp < 0x800) { o[0] = (uint8_t)(0xc0 | (cp >> 6)); o[1] = (uint8_t)(0x80 | (cp & 63)); return 2; }
    o[0] = (uint8_t)(0xe0 | (cp >> 12));
    o[1] = (uint8_t)(0x80 | ((cp >> 6) & 63));
    o[2] = (uint8_t)(0x80 | (cp & 63));
    return 3;
}

/* U+0621..U+064A except tatweel: the letters that need shaping. */
static int arabic_letter_at(const uint8_t *s, unsigned n, unsigned i) {
    if (i + 1 >= n) return 0;
    if (s[i] == 0xd8) return s[i + 1] >= 0xa1 && s[i + 1] <= 0xbf;
    if (s[i] == 0xd9) return s[i + 1] >= 0x81 && s[i + 1] <= 0x8a;
    return 0;
}

int arabic_has_letters(const uint8_t *s, unsigned n) {
    for (unsigned i = 0; i + 1 < n; ++i)
        if (arabic_letter_at(s, n, i)) return 1;
    return 0;
}

/* Shape one logical chunk (at most 64 characters) into out. */
static int emit_chunk(const uint8_t *in, unsigned n, uint8_t *out, unsigned cap) {
    uint16_t visual[128];
    if (!arabic_has_letters(in, n)) {            /* Latin-only line keeps its order */
        if (n > cap) return -2;
        for (unsigned i = 0; i < n; ++i) out[i] = in[i];
        return (int)n;
    }
    int count = arabic_layout(in, n, visual, 128);
    if (count < 0) return count;
    unsigned w = 0, base_class = 1;
    for (int i = 0; i < count; ++i) {
        unsigned cp = visual[i], code = cp;
        if (mark_index(cp) >= 0) {
            code = RT_PUA_BASE + RT_BASES + (unsigned)mark_index(cp) * 3 + base_class;
        } else {
            int index = find_base(cp);
            if (index >= 0) {
                code = RT_PUA_BASE + (unsigned)index;
                base_class = rt_class[index];
            } else {
                base_class = 1;
            }
        }
        if (cap - w < 3) return -2;
        w += put_utf8(out + w, code);
    }
    return (int)w;
}

static unsigned utf8_len(uint8_t lead) {
    return lead < 0x80 ? 1 : lead < 0xe0 ? 2 : lead < 0xf0 ? 3 : 4;
}

int arabic_shape_text(const uint8_t *in, unsigned n, uint8_t *out, unsigned cap) {
    unsigned w = 0, i = 0;
    while (i <= n) {
        /* One logical line. */
        unsigned end = i;
        while (end < n && in[end] != '\n') ++end;
        unsigned pos = i;
        if (!arabic_has_letters(in + i, end - i)) {     /* Latin line: LVGL wraps it correctly */
            if (end - i > cap - w) return -2;
            for (unsigned k = i; k < end; ++k) out[w++] = in[k];
            pos = end;
        }
        while (pos < end) {
            /* Greedy chunk of whole words, at most RT_LINE_CHARS characters. */
            unsigned chars = 0, cut = pos, scan = pos, last_space = 0;
            while (scan < end && chars < RT_LINE_CHARS) {
                if (in[scan] == ' ') last_space = scan;
                scan += utf8_len(in[scan]);
                if (scan > end) return -1;
                ++chars;
            }
            /* Never split a harakah from its letter. */
            while (scan + 1 < end && ((in[scan] == 0xd9 && in[scan + 1] >= 0x8b && in[scan + 1] <= 0x95) ||
                                      (in[scan] == 0xd9 && in[scan + 1] == 0xb0)))
                scan += 2;
            cut = scan;
            if (scan < end && last_space > pos) cut = last_space;
            int r = emit_chunk(in + pos, cut - pos, out + w, cap - w);
            if (r < 0) return r;
            w += (unsigned)r;
            pos = cut;
            while (pos < end && in[pos] == ' ') ++pos;
            if (pos < end) {
                if (w >= cap) return -2;
                out[w++] = '\n';
            }
        }
        if (end >= n) break;
        if (w >= cap) return -2;
        out[w++] = '\n';
        i = end + 1;
    }
    return (int)w;
}

#ifdef G2_FIRMWARE
void *lv_malloc(unsigned size);
void lv_free(void *p);
void arabic_original_set_text(void *obj, const char *text);

void arabic_set_text(void *obj, const char *text) {
    if (text) {
        const uint8_t *s = (const uint8_t *)text;
        unsigned n = 0;
        while (n < RT_MAX_INPUT && s[n]) ++n;
        if (n < RT_MAX_INPUT && arabic_has_letters(s, n)) {
            unsigned cap = 2 * n + n / 8 + 16;
            uint8_t *buf = lv_malloc(cap + 1);
            if (buf) {
                int r = arabic_shape_text(s, n, buf, cap);
                if (r >= 0) {
                    buf[r] = 0;
                    arabic_original_set_text(obj, (const char *)buf);
                    lv_free(buf);
                    return;
                }
                lv_free(buf);
            }
        }
    }
    arabic_original_set_text(obj, text);
}

/* Re-executes the two stock instructions replaced by the B.W, then continues
 * in the stock function. */
__attribute__((naked)) void arabic_original_set_text(void *obj __attribute__((unused)),
                                                     const char *text __attribute__((unused))) {
    __asm volatile(
        "push {r1, r2, r3, r4, r5, r6, r7, lr}\n"
        "movs r4, r0\n"
        "b.w stock_set_text_continue\n");
}
#endif
