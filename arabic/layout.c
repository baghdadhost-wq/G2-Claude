#include "layout.h"
#include "forms.h"
enum { LIMIT = 64 };
enum direction { RTL, LTR, NUMBER, NEUTRAL };
struct cluster { uint16_t base; uint8_t mark_start, marks, dir; };

static int letter(unsigned c) {
    return c >= 0x621 && c <= 0x64a && (forms[c - 0x621][0] || c == 0x640);
}
static int connects(unsigned c, unsigned form) {
    return letter(c) && (c == 0x640 || forms[c - 0x621][form]);
}
static unsigned lam_alef(unsigned c) {
    switch (c) {
    case 0x622: return 0xfef5;
    case 0x623: return 0xfef7;
    case 0x625: return 0xfef9;
    case 0x627: return 0xfefb;
    default: return 0;
    }
}
/* Harakat, maddah/hamza above/below and the superscript (dagger) alef. */
static int is_mark(unsigned c) {
    return (c >= 0x64b && c <= 0x655) || c == 0x670;
}
static int number(unsigned c) {
    return (c >= '0' && c <= '9') || (c >= 0x660 && c <= 0x669) || (c >= 0x6f0 && c <= 0x6f9);
}
/* Characters with a glyph in the atlas and a known bidi class. Anything else
 * that is valid UTF-8 (emoji, Persian letters, accented Latin...) becomes
 * REPLACEMENT so one unusual character no longer rejects the whole line. */
enum { REPLACEMENT = '?' };
static int supported(unsigned c) {
    return (c >= 0x20 && c <= 0x7e) || (c >= 0xa0 && c <= 0xff) || (c >= 0x2010 && c <= 0x2027) ||
           c == 0x2039 || c == 0x203a || letter(c) || is_mark(c) || number(c) ||
           c == 0x60c || c == 0x61b || c == 0x61f || c == 0x66b || c == 0x66c;
}
static int latin_letter(unsigned c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= 0xc0 && c <= 0xff && c != 0xd7 && c != 0xf7);
}
static int direction_of(unsigned c) {
    if (letter(c) || c == 0x61f) return RTL;
    if (number(c)) return NUMBER;
    if (latin_letter(c)) return LTR;
    return NEUTRAL;
}
/* Paired brackets take the mirrored glyph when they resolve to RTL. */
static unsigned mirror(unsigned c) {
    switch (c) {
    case '(': return ')'; case ')': return '(';
    case '[': return ']'; case ']': return '[';
    case '{': return '}'; case '}': return '{';
    case '<': return '>'; case '>': return '<';
    case 0xab: return 0xbb; case 0xbb: return 0xab;
    case 0x2039: return 0x203a; case 0x203a: return 0x2039;
    default: return c;
    }
}
/* Strict UTF-8 decoder (no overlongs, surrogates or values above U+10FFFF).
 * Returns the code point and advances *i, or returns -1. */
static long decode(const uint8_t *s, unsigned bytes, unsigned *i) {
    unsigned c = s[(*i)++], need, min;
    if (c < 0x80) return c;
    if (c >= 0xc2 && c <= 0xdf) { need = 1; min = 0x80; c &= 0x1f; }
    else if (c >= 0xe0 && c <= 0xef) { need = 2; min = 0x800; c &= 0x0f; }
    else if (c >= 0xf0 && c <= 0xf4) { need = 3; min = 0x10000; c &= 0x07; }
    else return -1;
    if (bytes - *i < need) return -1;
    for (unsigned k = 0; k < need; ++k) {
        unsigned next = s[(*i)++];
        if ((next & 0xc0) != 0x80) return -1;
        c = (c << 6) | (next & 63);
    }
    if (c < min || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff)) return -1;
    return (long)c;
}
int arabic_layout(const uint8_t *input, unsigned bytes, uint16_t *visual, unsigned capacity) {
    if (bytes > LIMIT * 4) return -2;
    if (bytes && !input) return -1;
    struct cluster clusters[LIMIT];
    uint16_t marks[LIMIT];
    unsigned count = 0, used_marks = 0, total = 0;
    int previous_strong = RTL;
    for (unsigned i = 0; i < bytes;) {
        long decoded = decode(input, bytes, &i);
        if (decoded < 0) return -1;
        unsigned c = (unsigned)decoded;
        if (c == '\t') c = ' ';
        else if (c < 0x20 || c == 0x7f) return -1;
        else if (!supported(c)) c = REPLACEMENT;
        if (++total > LIMIT) return -2;
        if (is_mark(c)) {
            if (!count || !letter(clusters[count-1].base)) return -1;
            marks[used_marks++] = c;
            ++clusters[count-1].marks;
            continue;
        }
        int dir = direction_of(c);
        if (dir < 0) return -1;
        if (dir == RTL || dir == LTR) previous_strong = dir;
        else if (dir == NUMBER && c <= '9' && previous_strong == LTR) dir = LTR;
        clusters[count++] = (struct cluster){c, used_marks, 0, dir};
    }
    unsigned write = 0;
    int joins_left = 0;
    for (unsigned i = 0; i < count; ++i) {
        struct cluster cell = clusters[i];
        unsigned next = i+1 < count ? clusters[i+1].base : 0;
        int before = joins_left && connects(cell.base, 1);
        int after = connects(cell.base, 2) && connects(next, 1);
        unsigned ligature = cell.base == 0x644 ? lam_alef(next) : 0;
        if (ligature && !cell.marks && !clusters[i+1].marks) {
            cell.base = ligature + before;
            after = 0;
            ++i;
        } else if (letter(cell.base) && cell.base != 0x640) {
            cell.base = forms[cell.base-0x621][before + 2*after];
        }
        clusters[write++] = cell;
        joins_left = after;
    }
    if (write + used_marks > capacity || ((write || used_marks) && !visual)) return -2;
    /* Preserve numeric punctuation inside a number in the same digit set. */
    for (unsigned i = 1; i + 1 < write; ++i) {
        unsigned cp = clusters[i].base;
        unsigned first = clusters[i-1].base, last = clusters[i+1].base;
        if (number(first) && number(last) &&
            ((first <= '9' && last <= '9') || ((first >> 4) == (last >> 4))) &&
            (cp == '.' || cp == ',' || cp == ':' || cp == 0x60c || cp == 0x66b || cp == 0x66c))
            clusters[i].dir = clusters[i-1].dir;
    }
    /* Bracket pairs (simplified UBA rule N0, RTL paragraph): a pair holding
     * Arabic or a number is RTL; a pair holding only Latin after Latin context
     * is LTR, so "A (b)" stays one Latin run. Unmatched brackets stay neutral. */
    {
        unsigned stack[16], depth = 0;
        for (unsigned i = 0; i < write; ++i) {
            unsigned c = clusters[i].base;
            if (c == '(' || c == '[' || c == '{') {
                if (depth == 16) break;
                stack[depth++] = i;
            } else if ((c == ')' || c == ']' || c == '}') && depth) {
                unsigned open = stack[--depth];
                if (mirror(clusters[open].base) != c) { depth = 0; continue; }
                int has_r = 0, has_l = 0, before = RTL;
                for (unsigned k = open + 1; k < i; ++k) {
                    has_r |= clusters[k].dir == RTL || clusters[k].dir == NUMBER;
                    has_l |= clusters[k].dir == LTR;
                }
                for (unsigned k = open; k-- > 0;)
                    if (clusters[k].dir != NEUTRAL) { before = clusters[k].dir == LTR ? LTR : RTL; break; }
                int dir = has_r ? RTL : has_l ? before : NEUTRAL;
                clusters[open].dir = clusters[i].dir = (uint8_t)dir;
            }
        }
    }
    /* Spaces between Latin words stay inside the LTR span. Numbers are
     * independent spans so Arabic-base numeric fields separated by spaces
     * keep their RTL field order. Other neutrals are outside this subset. */
    for (unsigned i = 0; i < write;) {
        if (clusters[i].dir != NEUTRAL) { ++i; continue; }
        unsigned end = i+1;
        while (end < write && clusters[end].dir == NEUTRAL) ++end;
        int inside = i && end < write && clusters[i-1].dir == LTR && clusters[end].dir == LTR;
        for (; i < end; ++i) clusters[i].dir = inside ? LTR : RTL;
    }
    unsigned out = 0;
    for (unsigned end = write; end;) {
        unsigned start = end-1;
        if (clusters[start].dir != RTL)
            while (start && clusters[start-1].dir != RTL) --start;
        for (unsigned i = start; i < end; ++i) {
            unsigned base = clusters[i].base;
            visual[out++] = clusters[i].dir == RTL ? mirror(base) : base;
            for (unsigned j = 0; j < clusters[i].marks; ++j)
                visual[out++] = marks[clusters[i].mark_start+j];
        }
        end = start;
    }
    return (int)out;
}
