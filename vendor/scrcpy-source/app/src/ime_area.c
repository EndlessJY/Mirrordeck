#include "ime_area.h"

#include <math.h>

// Default anchor before the user clicks anywhere in the mirrored frame:
// near the top of the content area, horizontally balanced so the macOS
// candidate bar (which expands rightward from x) sits near top-center.
#define SC_IME_DEFAULT_RX 0.18f
#define SC_IME_DEFAULT_RY 0.08f

#define SC_IME_AREA_WIDTH 1
#define SC_IME_AREA_HEIGHT 24
#define SC_IME_MARGIN_X 16
#define SC_IME_MARGIN_TOP 16
#define SC_IME_MARGIN_BOTTOM 24

static float
clampf(float value, float low, float high) {
    if (value < low) {
        return low;
    }
    if (value > high) {
        return high;
    }
    return value;
}

static int
clampi(int value, int low, int high) {
    if (value < low) {
        return low;
    }
    if (value > high) {
        return high;
    }
    return value;
}

bool
sc_ime_anchor_record_click(struct sc_ime_anchor *anchor,
                           float click_x, float click_y,
                           struct sc_ime_frect content_rect) {
    if (!anchor || content_rect.w <= 0.0f || content_rect.h <= 0.0f) {
        return false;
    }
    if (click_x < content_rect.x || click_x >= content_rect.x + content_rect.w
            || click_y < content_rect.y
            || click_y >= content_rect.y + content_rect.h) {
        return false;
    }

    anchor->rx = clampf((click_x - content_rect.x) / content_rect.w, 0.0f, 1.0f);
    anchor->ry = clampf((click_y - content_rect.y) / content_rect.h, 0.0f, 1.0f);
    anchor->has_click = true;
    return true;
}

bool
sc_ime_compute_text_input_area(const struct sc_ime_anchor *anchor,
                               int window_w, int window_h,
                               struct sc_ime_frect content_rect,
                               struct sc_ime_rect *out_rect) {
    if (!out_rect || window_w <= 0 || window_h <= 0) {
        return false;
    }

    if (content_rect.w <= 0.0f || content_rect.h <= 0.0f) {
        content_rect.x = 0.0f;
        content_rect.y = 0.0f;
        content_rect.w = (float) window_w;
        content_rect.h = (float) window_h;
    }

    int area_w = SC_IME_AREA_WIDTH;
    if (area_w > window_w) {
        area_w = window_w;
    }
    int area_h = SC_IME_AREA_HEIGHT;
    if (window_h >= 4 && area_h > window_h / 2) {
        area_h = window_h / 2;
    }
    if (area_h > window_h) {
        area_h = window_h;
    }
    if (area_h < 1) {
        area_h = 1;
    }

    bool has_click = anchor && anchor->has_click;
    float rx = has_click ? clampf(anchor->rx, 0.0f, 1.0f) : SC_IME_DEFAULT_RX;
    float ry = has_click ? clampf(anchor->ry, 0.0f, 1.0f) : SC_IME_DEFAULT_RY;

    float raw_x = content_rect.x + rx * content_rect.w;
    float raw_y = content_rect.y + ry * content_rect.h;
    if (has_click) {
        // Center the line-height rect vertically around the clicked point so
        // the candidate bar opens cleanly right below/above the text field.
        raw_y -= (float) area_h * 0.5f;
    }

    int avail_w = window_w - area_w;
    int margin_x = SC_IME_MARGIN_X;
    if (margin_x * 2 > avail_w) {
        margin_x = avail_w / 2;
    }
    int min_x = margin_x;
    int max_x = avail_w - margin_x;

    int avail_h = window_h - area_h;
    int margin_top = SC_IME_MARGIN_TOP;
    int margin_bottom = SC_IME_MARGIN_BOTTOM;
    if (margin_top + margin_bottom > avail_h) {
        margin_top = avail_h / 2;
        margin_bottom = avail_h - margin_top;
    }
    int min_y = margin_top;
    int max_y = avail_h - margin_bottom;

    out_rect->x = clampi((int) lroundf(raw_x), min_x, max_x);
    out_rect->y = clampi((int) lroundf(raw_y), min_y, max_y);
    out_rect->w = area_w;
    out_rect->h = area_h;
    return true;
}
