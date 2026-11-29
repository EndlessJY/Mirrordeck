#ifndef SC_IME_AREA_H
#define SC_IME_AREA_H

#include <stdbool.h>

// LANADB: compute the macOS/SDL text input area (IME candidate window anchor)
// from either the default top-of-frame fallback or the last left-click ratio
// inside the rendered content rectangle.

struct sc_ime_frect {
    float x;
    float y;
    float w;
    float h;
};

struct sc_ime_rect {
    int x;
    int y;
    int w;
    int h;
};

struct sc_ime_anchor {
    bool has_click;
    float rx;
    float ry;
};

bool
sc_ime_anchor_record_click(struct sc_ime_anchor *anchor,
                           float click_x, float click_y,
                           struct sc_ime_frect content_rect);

bool
sc_ime_compute_text_input_area(const struct sc_ime_anchor *anchor,
                               int window_w, int window_h,
                               struct sc_ime_frect content_rect,
                               struct sc_ime_rect *out_rect);

#endif
