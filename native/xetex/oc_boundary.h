/* OpenCoconut extension for Tectonic's XeTeX. Included in xetex-shipout.c.
 * Do not serialize memory_word: it contains live pointers, uninitialized
 * padding and allocation-dependent links. Inspect the post-break carry by
 * value. An unsupported node makes *this boundary* ineligible for a cut.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "dpx-fontmap.h"

extern int oc_maps_ready;
int oc_maps_ready;
static const char *oc_focus;
void oc_before_input(const char *name);
static const char *oc_trace, *oc_request;

#include "oc_snapshot.h"

/* For a nested include, let XeTeX finish all earlier chapters while the
 * user types. Wait before opening the real, seekable isolated chapter.
 * Only the host has the write end of this one-byte pipe. */
void oc_before_input(const char *name)
{
    if (!oc_focus)
        return;
    oc_maybe_rewind();
    while (name[0] == '.' && name[1] == '/')
        name += 2;
    size_t n = strlen(name);
    if (!strcmp(name, oc_focus) ||
        (strlen(oc_focus) == n + 4 && !strncmp(name, oc_focus, n) && !strcmp(oc_focus + n, ".tex"))) {
        if (oc_reply >= 0) {
            oc_checkpoint();
            return;
        }
        if (getchar() != 'G')
            _tt_abort("Cancelled chapter input");
        oc_focus = NULL;
    }
}

extern bool oc_boundary_stop;
bool oc_boundary_stop;
static uint64_t oc_state;
static int oc_budget;
static bool oc_valid;

static void oc_begin(void)
{
    extern void oc_reset_names(void);
    oc_reset_names();
    oc_boundary_stop = false;
    oc_trace = getenv("OC_XETEX_TRACE_V1");
    oc_request = oc_trace ? getenv("OC_XETEX_CUT_V1") : NULL;
    oc_focus = oc_request ? getenv("OC_XETEX_FOCUS_V1") : NULL;
    oc_snapshot_init();
    if (oc_request && !in_initex_mode && !oc_maps_ready) {
        /* The parked -r 0 job runs TeX and the PDF driver in one process,
         * with the same read-only bundle and private project files. */
        pdf_init_fontmaps();
        pdf_load_fontmap_file("pdftex.map", FONTMAP_RMODE_APPEND);
        pdf_load_fontmap_file("kanjix.map", FONTMAP_RMODE_APPEND);
        pdf_load_fontmap_file("ckx.map", FONTMAP_RMODE_APPEND);
        oc_maps_ready = 1;
    }
}

static void oc_add(uint64_t x)
{
    oc_state = (oc_state ^ x) * UINT64_C(1099511628211);
    oc_state ^= oc_state >> 32;
}

static void oc_tokens(int32_t q)
{
    while ((q = LLIST_link(q)) != TEX_NULL) {
        if (--oc_budget < 0) {
            oc_valid = false;
            return;
        }
        oc_add(LLIST_info(q));
    }
    oc_add(0x10002);
}

static void oc_nodes(int32_t p, int depth)
{
    if (depth > 32) {
        oc_valid = false;
        return;
    }
    for (; p != TEX_NULL && oc_valid; p = LLIST_link(p)) {
        if (--oc_budget < 0) {
            oc_valid = false;
            return;
        }
        if (is_char_node(p)) {
            oc_add(0x10000);
            oc_add(CHAR_NODE_font(p));
            oc_add(CHAR_NODE_character(p));
            continue;
        }
        oc_add(NODE_type(p));
        oc_add(NODE_subtype(p));
        switch (NODE_type(p)) {
        case HLIST_NODE:
        case VLIST_NODE:
            oc_add(BOX_width(p));
            oc_add(BOX_height(p));
            oc_add(BOX_depth(p));
            oc_add(BOX_shift_amount(p));
            oc_add(BOX_glue_sign(p));
            oc_add(BOX_glue_order(p));
            oc_add(SYNCTEX_tag(p, BOX_NODE_SIZE));
            oc_add(SYNCTEX_line(p, BOX_NODE_SIZE));
            oc_nodes(BOX_list_ptr(p), depth + 1);
            break;
        case RULE_NODE:
            oc_add(BOX_width(p));
            oc_add(BOX_height(p));
            oc_add(BOX_depth(p));
            break;
        case GLUE_NODE: {
            int32_t q = GLUE_NODE_glue_ptr(p);
            oc_add(BOX_width(q));
            oc_add(GLUE_SPEC_stretch(q));
            oc_add(GLUE_SPEC_shrink(q));
            oc_add(GLUE_SPEC_stretch_order(q));
            oc_add(GLUE_SPEC_shrink_order(q));
            if (GLUE_NODE_leader_ptr(p) != TEX_NULL)
                oc_valid = false;
            break;
        }
        case MARGIN_KERN_NODE:
        case KERN_NODE:
        case MATH_NODE:
            oc_add(BOX_width(p));
            break;
        case PENALTY_NODE:
            oc_add(PENALTY_NODE_penalty(p));
            break;
        case DISC_NODE:
            oc_nodes(DISCRETIONARY_NODE_pre_break(p), depth + 1);
            oc_nodes(DISCRETIONARY_NODE_post_break(p), depth + 1);
            break;
        case LIGATURE_NODE:
            oc_add(LIGATURE_NODE_lig_font(p));
            oc_add(LIGATURE_NODE_lig_char(p));
            break;
        case MARK_NODE:
            oc_add(MARK_NODE_class(p));
            oc_tokens(MARK_NODE_ptr(p));
            break;
        case WHATSIT_NODE:
            switch (NODE_subtype(p)) {
            case GLYPH_NODE:
                oc_add(NATIVE_NODE_font(p));
                oc_add(NATIVE_NODE_glyph(p));
                oc_add(BOX_width(p));
                break;
            case NATIVE_WORD_NODE:
            case NATIVE_WORD_NODE_AT:
                oc_add(NATIVE_NODE_font(p));
                oc_add(BOX_width(p));
                oc_add(NATIVE_NODE_length(p));
                for (int i = 0; i < NATIVE_NODE_length(p); ++i)
                    oc_add(NATIVE_NODE_text(p)[i]);
                break;
            case LANGUAGE_NODE:
                oc_add(LANGUAGE_NODE_what_lang(p));
                oc_add(LANGUAGE_NODE_what_lhm(p));
                oc_add(LANGUAGE_NODE_what_rhm(p));
                break;
            case WRITE_NODE:
            case SPECIAL_NODE:
                if (NODE_subtype(p) == WRITE_NODE)
                    oc_add(mem[p+1].b32.s0);
                oc_tokens(WRITE_NODE_tokens(p));
                break;
            case PDF_SAVE_POS_NODE:
                break;
            default:
                oc_valid = false;
            }
            break;
        default:
            oc_valid = false;
        }
    }
    oc_add(0x10001);
}

/* Called after ship_out, before returning to main_control. Never trust
 * document specials as the control channel. Both paths are selected by
 * the host in the job's private directory, outside the TeX search tree.
 * A trace is restarted on the first physical page of *each* TeX pass.
 */
static void oc_page(void)
{
    oc_maybe_rewind();
    if (!oc_trace || !total_pages || total_pages > 4096)
        return;
    oc_state = UINT64_C(14695981039346656037);
    oc_budget = 32768;
    oc_valid = history < HISTORY_ERROR_ISSUED && output_active;
    oc_add(total_pages);
    oc_add(line);
    oc_add(in_open);
    oc_add(nest_ptr);
    oc_add(insert_penalties);
    oc_add(INTPAR(output_penalty));
    oc_add(DIMENPAR(hsize));
    oc_add(DIMENPAR(vsize));
    oc_add(cur_page_width);
    oc_add(cur_page_height);
    for (int i = 0; i < 10; ++i)
        oc_add(COUNT_REG(i));
    for (int i = 0; page_contents != EMPTY && i < 8; ++i)
        oc_add(page_so_far[i]);
    oc_nodes(LLIST_link(CONTRIB_HEAD), 0);
    oc_nodes(LLIST_link(PAGE_HEAD), 0);
    uint64_t result = oc_valid ? oc_state : 0;

    FILE *fp = fopen(oc_trace, total_pages == 1 ? "wb" : "ab");
    if (!fp)
        return;
    size_t written = fwrite(&result, sizeof result, 1, fp);
    if (fclose(fp) || written != 1 || !oc_request)
        return;

    /* The edit arrives after the input gate, possibly several pages in.
     * Do not require knowing its line number when warming up. */
    fp = fopen(oc_request, "rb");
    if (!fp)
        return;
    uint32_t range[2];
    uint64_t expected;
    if (fread(range, sizeof range, 1, fp) == 1 &&
        range[0] > 0 && range[0] <= range[1] && range[1] <= 4096 &&
        (uint32_t)total_pages >= range[0]) {
        if (fseek(fp, (long)sizeof range + (total_pages - 1) * (long)sizeof expected, SEEK_SET) == 0 &&
            fread(&expected, sizeof expected, 1, fp) == 1 &&
            ((result && result == expected) || (uint32_t)total_pages >= range[1]))
            oc_boundary_stop = true;
    }
    fclose(fp);
}
