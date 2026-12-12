// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// ============================================================================
// UNIFIED IMAGE TOP (task-9) -- the project's FINAL-GOAL architecture.
//
// ONE image carrying the runtime-conv (RKCV), CMAC GEMM (RKCM), 19 x 4 KiB
// pooling corpus band (RKPP), EW FP16/FDIV page (RKEW) and sparse aperture,
// ew-int page (RKEI) and sparse aperture, plus the RKOP descriptor dispatcher.
// A descriptor selects a slot; the sequencer launches that engine through its
// existing job-control page with the raw command address and amount unchanged.
// This RTL integration is not final-image qualification: no current-source
// synthesis/P&R, bitstream or physical execution is established by this file.
// See plan.md and build/unified-image/ for current simulation/build status.
//
// The engine pages reuse the component modules and bounded split-image work;
// integration changes still require unified-path qualification. Traceability
// (source file + line range of the instantiation this file copies):
//   * conv runtime page        fpga/ypcb_merged_top.sv:392-416
//     (module rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv,
//      decode final sha c9245c9f6c1d5edb6dbae29cf13f61e2fe05163f15a76c552820ff7b6214596c,
//      wrapper final sha 67490f62c84a6f9283a71b6d6befd9153df4cd0979e0bd860a12fbc544a0a43f)
//   * CMAC GEMM page           fpga/ypcb_merged_top.sv:428-453
//   * 3-master memory arbiter  fpga/ypcb_merged_top.sv:252-334 (extended to 4
//     masters; the fix history comments are preserved verbatim below)
//   * 64 KiB window + bridge   fpga/ypcb_merged_top.sv:335-370
//   * USER2 transport/CDC      fpga/ypcb_merged_top.sv:86-104
//   * pooling corpus band      fpga/ypcb_image_b_top.sv:401-432
//   * EW control page          fpga/ypcb_image_b_top.sv:443-477
//   * EW sparse aperture       fpga/ypcb_image_b_top.sv:483-506
//   * ew-int control page      fpga/ypcb_image_b_top.sv:514-541
//   * ew-int sparse aperture   fpga/ypcb_image_b_top.sv:560-585
//   * decode + page bus        fpga/ypcb_merged_top.sv:127-233 and
//                              fpga/ypcb_image_b_top.sv:120-272
//   * AXI transaction front end fpga/ypcb_merged_top.sv:156-233, 478-588
//   * RKOP descriptor page     rtl/rk_op_dispatch.sv + sequencer integration
//
// ---------------------------------------------------------------------------
// D1. UNIFIED ADDRESS MAP (one coherent, pairwise non-overlapping map).
// The split images collided on two ranges: both claimed 0x0000_0000 (shared
// memory window) and both claimed 0x0001_0000 (Image A: conv; Image B:
// pooling band). Resolution: the window keeps 0x0000_0000; conv keeps its
// Image-A base; the 19 x 4 KiB band (0x1_3000 bytes) moves to 0x0004_0000 (a
// 0x2_0000-aligned 0x1_3000-byte window that does not disturb any Image-A
// proven page); the EW/ew-int control pages keep their Image-B bases and both
// apertures keep their absolute captured-device ranges untouched.
//
//   base                 bytes    identity        PAGE_MASK bit   instance
//   0x0000_0000..FFFF     64 KiB   shared window   [0] memory      memory (rk_bram)
//   0x0001_0000..0FFF      4 KiB   RKCV            [1] conv        conv_runtime_page
//   0x0001_1000..1FFF      4 KiB   RKCM            [2] gemm        gemm_page
//   0x0002_3000..3FFF      4 KiB   RKEW            [4] EW page     ew_page
//   0x0002_4000..4FFF      4 KiB   RKEI            [6] ew-int page ew_int_page
//   0x0002_0000..0FFF      4 KiB   RKOP            [8] dispatcher  op_dispatch
//   0x0004_0000..5_2FFF  0x1_3000  RKPP            [3] pool band   pool_band_page
//   0x1000_0000..100F_FFFF 1 MiB dec RKEW           [5] EW aper     ew_aperture_page
//                            (100 KiB physical in six captured banks)
//   0x1100_0000..110F_FFFF 1 MiB dec RKEI           [7] ew-int aper ew_int_aperture_page
//                            (16 KiB physical in four banks)
//   everything else        explicit SLVERR (rk_axil_error_slave), never an alias.
//
// Deliberate holes, each a design decision rather than an accident:
//   * 0x0002_1000..0x0002_2FFF remains unmapped and returns explicit SLVERR.
//     The 0x0002_0000..0x0002_0FFF range is the active RKOP descriptor page.
//   * 0x0002_5000..0x0003_FFFF, 0x0005_3000..0x0FFF_FFFF (and the aperture
//     holes 0x1000_0000..0x1000_0FFF etc.) are unmapped.
//
// ---------------------------------------------------------------------------
// D2. PAGE_MASK -- 9 bits: eight historical identities plus RKOP.
// This top takes `parameter logic [8:0] PAGE_MASK`/`REQUIRED_PAGE_MASK` and self-checks at
// elaboration (initial/$fatal, same pattern as the proven split tops):
//   (a) every REQUIRED bit must be enabled;
//   (b) REQUIRED must be non-empty;
//   (c) no bit outside the nine instantiated identities may be enabled;
//   (d) no RESERVED bit may be set (RESERVED_PAGE_MASK = 9'h000 today: all nine
//       bits are allocated);
//   (e) the fixed map constants (64 KiB window at 0, band at 0x4_0000 spanning
//       0x1_3000, apertures at 0x1000_0000/0x1100_0000) must hold;
//   (f) all page ranges must be pairwise non-overlapping.
// A disabled page decodes to SLVERR (it is still instantiated, exactly like the
// Image A/B presence-gating convention); the build-time REF_NAME gate is what
// enforces that the real module is present in a built image.
//
// ---------------------------------------------------------------------------
// D3. MEMORY ARBITRATION -- four shared-window masters, not six.
// The 64 KiB window is shared by host, conv, GEMM and pool-band, with fixed
// priority host > conv > gemm > pool_band. EW and ew-int do not use this window:
//   * rk_ew_axi's AXI4 burst master (rtl/rk_ew_axi.sv:29-54) passes through
//     rk_ew_axi_bridge and the EW aperture's serialized engine port.
//   * rk_ew_int_page_axi's serialized 16-bit master connects point-to-point to
//     the ew-int aperture, using absolute 0x1100_xxxx addresses.
// Both sparse apertures arbitrate host staging against their engine client;
// see rtl/rk_ew_aperture.sv and rtl/rk_ew_int_aperture.sv.
//
// ---------------------------------------------------------------------------
// D4. APERTURES are separate decoded apertures, NOT low-window masters.
// The EW aperture retains its absolute-address host-staging AXI slave and is
// attached to the EW engine: rk_ew_axi -> rk_ew_axi_bridge -> serialized
// aperture engine port. `ew_page_busy` and `ew_aperture_memory_ready` provide
// the ownership/readiness handshake. The ew-int aperture retains its staging
// slave and connects directly to the ew-int page's serialized master, with the
// page's `memory_ready` taken from the aperture handshake.
//
// ---------------------------------------------------------------------------
// D5. OP DISPATCHER -- the RKOP page is implemented at 0x0002_0000.
// The page accepts OP, raw CMD_ADDR, exact CMD_AMOUNT and TAG. `rk_op_dispatch`
// selects one engine slot; `rk_op_dispatch_sequencer` writes that engine page's
// existing job-control registers. Address and amount are forwarded verbatim;
// no runtime arithmetic/layout repair or command rewriting is performed.
// Dispatcher/page tests are not the same as executing every operation through
// the complete unified top; unified corpus, final build and physical
// qualification remain separate acceptance gates.
// ============================================================================
module ypcb_unified_top #(
    parameter bit LED_ACTIVE_LOW = 1'b0,
    parameter int unsigned RESET_HOLD_CYCLES = 64,
    parameter int unsigned TIMEOUT_CYCLES = 65536,
    parameter int unsigned BRIDGE_TIMEOUT_CYCLES = 65536,
    // Shared host memory window: fixed by the merged plan (docs/MERGED_IMAGE_PLAN.md §3.4).
    parameter logic [31:0] BRAM_BASE = 32'h0000_0000,
    parameter int unsigned BRAM_BYTES = 65536,
    // Nine page identities: eight historical pages plus RKOP (see D2 above).
    // bit0 memory window      bit1 RKCV conv page        bit2 RKCM GEMM page
    // bit3 RKPP pool band     bit4 RKEW EW control page  bit5 RKEW EW aperture
    // bit6 RKEI ew-int page   bit7 RKEI ew-int aperture  bit8 RKOP dispatcher
    // All bits are allocated; RESERVED stays empty/checked.
    parameter logic [8:0] PAGE_MASK = 9'b1_1111_1111,
    parameter logic [8:0] REQUIRED_PAGE_MASK = 9'b1_1111_1111
) (
    input  wire SYS_CLK,
    output wire [2:0] led_3bits_tri_o
);
    // ---- documented map constants (single source of truth for decode) -----
    // Decode and the elaboration checks below both use these, so a base change
    // cannot silently desynchronise the address map from the self-checks.
    localparam logic [31:0] CONV_PAGE_BASE       = 32'h0001_0000;
    localparam logic [31:0] GEMM_PAGE_BASE       = 32'h0001_1000;
    localparam logic [31:0] EW_PAGE_BASE         = 32'h0002_3000;
    localparam logic [31:0] EWINT_PAGE_BASE      = 32'h0002_4000;
    localparam logic [31:0] POOL_BAND_BASE       = 32'h0004_0000;
    localparam int unsigned POOL_BAND_PAGES      = 19;
    localparam int unsigned POOL_BAND_PAGE_BYTES = 4096;
    // The RKOP 0x34 PAGE_INDEX register selects the pool-band corpus page
    // (0..POOL_BAND_PAGES-1). It is latched by the dispatcher for the running
    // descriptor and used both for the sequencer's page base and the band's
    // result selector. Non-pool OPs must leave it at 0 (dispatcher code 0x0a).
    localparam int unsigned POOL_BAND_BYTES      = POOL_BAND_PAGES * POOL_BAND_PAGE_BYTES;
    localparam logic [31:0] EW_APERTURE_BASE     = 32'h1000_0000;
    localparam logic [31:0] EWINT_APERTURE_BASE  = 32'h1100_0000;
    localparam logic [31:0] APERTURE_BYTES       = 32'h0010_0000;  // 1 MiB decoded each

    // ---- PAGE_MASK bit assignment (D2) ------------------------------------
    // Named bit indices are the single source of truth for the mask contract;
    // decode and the elaboration checks both use them, so a re-ordering cannot
    // silently desynchronise the mask semantics from the address decode.
    localparam int unsigned BIT_MEMORY          = 0;  // rk_bram 64 KiB window
    localparam int unsigned BIT_CONV            = 1;  // RKCV runtime conv page
    localparam int unsigned BIT_GEMM            = 2;  // RKCM CMAC GEMM page
    localparam int unsigned BIT_BAND            = 3;  // RKPP pooling corpus band
    localparam int unsigned BIT_EW              = 4;  // RKEW EW control page
    localparam int unsigned BIT_EW_APERTURE     = 5;  // RKEW EW sparse aperture
    localparam int unsigned BIT_EWINT           = 6;  // RKEI ew-int control page
    localparam int unsigned BIT_EWINT_APERTURE  = 7;  // RKEI ew-int sparse aperture
    // All eight bits are allocated, so nothing is reserved today. The mask is
    // retained (and checked) so that a future nine-plus-page image cannot reuse
    // a bit silently.
    localparam int unsigned BIT_DISPATCH        = 8;  // RKOP op-dispatch page
    localparam logic [8:0] RESERVED_PAGE_MASK = 9'h000;
    localparam logic [8:0] ALL_IDENTITIES =
        (9'b1 << BIT_MEMORY) | (9'b1 << BIT_CONV) |
        (9'b1 << BIT_GEMM) | (9'b1 << BIT_BAND) |
        (9'b1 << BIT_EW) | (9'b1 << BIT_EW_APERTURE) |
        (9'b1 << BIT_EWINT) | (9'b1 << BIT_EWINT_APERTURE) |
        (9'b1 << BIT_DISPATCH);

    // ---- transaction targets --------------------------------------------
    // T_MEMORY is the shared window; the seven engine/aperture pages are
    // T_*(2 + slot) so the page bus can be addressed uniformly. Everything not
    // decoded is T_UNMAPPED (explicit SLVERR).
    localparam logic [3:0] T_NONE = 4'd0, T_MEMORY = 4'd1, T_RKCV = 4'd2,
                           T_RKCM = 4'd3, T_RKPP_BAND = 4'd4, T_RKEW = 4'd5,
                           T_EW_APERTURE = 4'd6, T_EWINT = 4'd7,
                           T_EWINT_APERTURE = 4'd8, T_UNMAPPED = 4'd9,
                           T_DISPATCH = 4'd10;
    localparam int unsigned NPAGES = 7;
    localparam int unsigned PG_CONV = 0, PG_GEMM = 1, PG_BAND = 2, PG_EW = 3,
                            PG_EW_APERTURE = 4, PG_EWINT = 5, PG_EWINT_APERTURE = 6;

    // ---- elaboration self-checks (D2) ------------------------------------
    function automatic logic ranges_overlap(
        input logic [31:0] a_base, input logic [32:0] a_bytes,
        input logic [31:0] b_base, input logic [32:0] b_bytes
    );
        ranges_overlap = ({1'b0, a_base} < ({1'b0, b_base} + b_bytes)) &&
                         ({1'b0, b_base} < ({1'b0, a_base} + a_bytes));
    endfunction

    initial begin
        // (a) presence: every required page must be enabled by the mask.
        if ((PAGE_MASK & REQUIRED_PAGE_MASK) != REQUIRED_PAGE_MASK)
            $fatal(1, "unified image: enabled page mask does not cover the required pages");
        // (b) the required set must actually name pages.
        if (REQUIRED_PAGE_MASK == 9'd0)
            $fatal(1, "unified image: REQUIRED_PAGE_MASK is empty");
        // (c) a mask bit may only select an identity this top instantiates.
        if ((PAGE_MASK & ~ALL_IDENTITIES) != 9'd0)
            $fatal(1, "unified image: PAGE_MASK selects a page with no instantiated slot");
        if ((REQUIRED_PAGE_MASK & ~ALL_IDENTITIES) != 9'd0)
            $fatal(1, "unified image: REQUIRED_PAGE_MASK names a page with no instantiated slot");
        // (d) reserved bits: vacuous while all eight bits are allocated (see D2).
        if ((PAGE_MASK & RESERVED_PAGE_MASK) != 9'd0)
            $fatal(1, "unified image: page mask sets reserved bits");
        // (e) fixed map constants.
        if (BRAM_BYTES != 65536 || BRAM_BASE != 32'h0000_0000)
            $fatal(1, "unified image: the shared window is fixed at 64 KiB/0x0000_0000");
        if (POOL_BAND_BYTES != 32'h0001_3000)
            $fatal(1, "unified image: the pooling band must be 19 x 4 KiB = 0x13000 bytes");
        if ((POOL_BAND_BASE & 32'h0001_FFFF) != 32'd0)
            $fatal(1, "unified image: the pooling band must start on a 0x20000 boundary");
        if (EW_APERTURE_BASE != 32'h1000_0000 || EWINT_APERTURE_BASE != 32'h1100_0000)
            $fatal(1, "unified image: the apertures are pinned at 0x1000_0000/0x1100_0000");
        if (APERTURE_BYTES != 32'h0010_0000)
            $fatal(1, "unified image: both apertures decode exactly 1 MiB");
        // (f) the nine decoded address ranges must not overlap each other.
        if (ranges_overlap(BRAM_BASE, 33'(BRAM_BYTES), CONV_PAGE_BASE, 33'd4096))
            $fatal(1, "unified image: memory window overlaps the conv page");
        if (ranges_overlap(BRAM_BASE, 33'(BRAM_BYTES), GEMM_PAGE_BASE, 33'd4096))
            $fatal(1, "unified image: memory window overlaps the GEMM page");
        if (ranges_overlap(CONV_PAGE_BASE, 33'd4096, GEMM_PAGE_BASE, 33'd4096))
            $fatal(1, "unified image: conv and GEMM pages overlap");
        if (ranges_overlap(CONV_PAGE_BASE, 33'd4096, EW_PAGE_BASE, 33'd4096) ||
            ranges_overlap(CONV_PAGE_BASE, 33'd4096, EWINT_PAGE_BASE, 33'd4096) ||
            ranges_overlap(GEMM_PAGE_BASE, 33'd4096, EW_PAGE_BASE, 33'd4096) ||
            ranges_overlap(GEMM_PAGE_BASE, 33'd4096, EWINT_PAGE_BASE, 33'd4096) ||
            ranges_overlap(EW_PAGE_BASE, 33'd4096, EWINT_PAGE_BASE, 33'd4096))
            $fatal(1, "unified image: the 4 KiB control pages overlap each other");
        if (ranges_overlap(POOL_BAND_BASE, 33'(POOL_BAND_BYTES), BRAM_BASE, 33'(BRAM_BYTES)) ||
            ranges_overlap(POOL_BAND_BASE, 33'(POOL_BAND_BYTES), CONV_PAGE_BASE, 33'd4096) ||
            ranges_overlap(POOL_BAND_BASE, 33'(POOL_BAND_BYTES), GEMM_PAGE_BASE, 33'd4096) ||
            ranges_overlap(POOL_BAND_BASE, 33'(POOL_BAND_BYTES), EW_PAGE_BASE, 33'd4096) ||
            ranges_overlap(POOL_BAND_BASE, 33'(POOL_BAND_BYTES), EWINT_PAGE_BASE, 33'd4096))
            $fatal(1, "unified image: the pooling band overlaps another low-window page");
        if (ranges_overlap(EW_APERTURE_BASE, 33'(APERTURE_BYTES), EWINT_APERTURE_BASE, 33'(APERTURE_BYTES)))
            $fatal(1, "unified image: the two apertures overlap");
        if (ranges_overlap(EW_APERTURE_BASE, 33'(APERTURE_BYTES), POOL_BAND_BASE, 33'(POOL_BAND_BYTES)) ||
            ranges_overlap(EWINT_APERTURE_BASE, 33'(APERTURE_BYTES), POOL_BAND_BASE, 33'(POOL_BAND_BYTES)))
            $fatal(1, "unified image: an aperture overlaps the pooling band");
        // (g) the page-bus slot order must match the target encoding (structure).
        if (int'(T_RKCV) != 2 + PG_CONV || int'(T_RKCM) != 2 + PG_GEMM ||
            int'(T_RKPP_BAND) != 2 + PG_BAND || int'(T_RKEW) != 2 + PG_EW ||
            int'(T_EW_APERTURE) != 2 + PG_EW_APERTURE ||
            int'(T_EWINT) != 2 + PG_EWINT ||
            int'(T_EWINT_APERTURE) != 2 + PG_EWINT_APERTURE)
            $fatal(1, "unified image: page slot order does not match the target encoding");
        if (NPAGES != 7)
            $fatal(1, "unified image: the page bus must carry seven engine/aperture pages");
    end

    // ---- clocks, reset, USER2 mailbox transport ---------------------------
    // Identical to the adopted split images (fpga/ypcb_merged_top.sv:76-104,
    // fpga/ypcb_image_b_top.sv:69-97): one sys_clk (AA28 -> IBUF -> BUFG), one
    // USER2 TCK domain (BSCANE2 chain 2), rk_startup_reset. The instance names
    // u_mailbox/u_bscan are preserved because the reviewed
    // fpga/host/mailbox_cdc.tcl constraints address them (and their held/
    // response registers) BY HIERARCHY NAME -- do not rename them.
    wire clk_ib, clk, reset_n;
    wire tck, capture, shift, update, sel, tdi, tdo;

    IBUF u_ibuf50 (.I(SYS_CLK), .O(clk_ib));
    BUFG u_bufg50 (.I(clk_ib), .O(clk));
    rk_startup_reset #(.HOLD_CYCLES(RESET_HOLD_CYCLES)) startup (
        .clk(clk), .request_reset(1'b0), .rst_n(reset_n)
    );

    wire req_valid, req_ready, rsp_valid;
    wire [603:0] req;
    wire [511:0] rsp_data;
    wire [7:0] rsp_status;
    wire [15:0] rsp_seq;
    wire fault;

    // DRCK/RESET/RUNTEST/TMS are BSCANE2 outputs this image does not consume; the
    // unconnected-pin warnings they raise are intentional tie-offs, scoped here so
    // they cannot hide a real accidental disconnection elsewhere in the file.
    /* verilator lint_off PINCONNECTEMPTY */
    (* DONT_TOUCH = "TRUE" *) BSCANE2 #(.JTAG_CHAIN(2)) u_bscan (
        .TCK(tck), .DRCK(), .CAPTURE(capture), .SHIFT(shift), .UPDATE(update),
        .SEL(sel), .TDI(tdi), .TDO(tdo), .RESET(), .RUNTEST(), .TMS()
    );
    /* verilator lint_on PINCONNECTEMPTY */
    (* KEEP_HIERARCHY = "TRUE" *) otpu_jtag_mailbox u_mailbox (
        .clk, .rst(!reset_n), .tck, .capture, .shift, .update, .sel, .tdi,
        .tdo,
        .req_valid, .req_ready, .req,
        .rsp_valid, .rsp_data, .rsp_status, .rsp_seq
    );

    // ---- AXI4-Lite slave from the reviewed bridge -------------------------
    // The bridge's AXI outputs are `b_*` (see the arbiter below); the old
    // s_axil_* aliases were left dead after the arbiter was introduced, so they
    // are gone rather than silently dangling.

    // The JTAG bridge is ONE master on the unified AXI-Lite bus. The op-dispatch
    // sequencer is a SECOND master (it must write the selected engine page's
    // launch registers). A single 2:1 arbiter below presents them to the existing
    // transaction sequencer as one bus, so the transaction sequencer, the decode,
    // the page routing and every proven engine page are left EXACTLY as they were.
    wire [31:0] b_awaddr, b_wdata, b_araddr, b_rdata;
    wire [2:0]  b_awprot, b_arprot;
    wire [3:0]  b_wstrb;
    wire [1:0]  b_bresp, b_rresp;
    wire b_awvalid, b_awready, b_wvalid, b_wready, b_bvalid, b_bready;
    wire b_arvalid, b_arready, b_rvalid, b_rready;

    // ---- streaming host bus (arbitrated) ---------------------------------
    // `vh_*` is what the transaction sequencer now sees. Signals marked vh are
    // driven by the arbiter below, not by the bridge directly.
    wire [31:0] vh_awaddr, vh_wdata, vh_araddr;
    wire [2:0]  vh_awprot, vh_arprot;
    wire [3:0]  vh_wstrb;
    wire        vh_awvalid, vh_wvalid, vh_arvalid, vh_bready, vh_rready;
    wire        vh_awready, vh_wready, vh_arready, vh_bvalid, vh_rvalid;
    wire [1:0]  vh_bresp, vh_rresp;
    wire [31:0] vh_rdata;


    rk_jtag_axil_bridge #(.TIMEOUT_CYCLES(BRIDGE_TIMEOUT_CYCLES)) bridge (
        .clk, .rst_n(reset_n),
        .req_valid, .req_ready, .req,
        .rsp_valid, .rsp_data, .rsp_status, .rsp_seq, .fault,
        .s_axil_awaddr(b_awaddr), .s_axil_awprot(b_awprot),
        .s_axil_awvalid(b_awvalid), .s_axil_awready(b_awready),
        .s_axil_wdata(b_wdata), .s_axil_wstrb(b_wstrb),
        .s_axil_wvalid(b_wvalid), .s_axil_wready(b_wready),
        .s_axil_bresp(b_bresp), .s_axil_bvalid(b_bvalid), .s_axil_bready(b_bready),
        .s_axil_araddr(b_araddr), .s_axil_arprot(b_arprot),
        .s_axil_arvalid(b_arvalid), .s_axil_arready(b_arready),
        .s_axil_rdata(b_rdata), .s_axil_rresp(b_rresp),
        .s_axil_rvalid(b_rvalid), .s_axil_rready(b_rready)
    );



    // ---- unified address decode (D1) --------------------------------------
    // 4 KiB page granularity below 0x000B_0000 + two 1 MiB aperture decodes.
    // A disabled page (PAGE_MASK bit clear) decodes to SLVERR, never to an
    // alias of a neighbouring page.
    function automatic logic [3:0] decode(input logic [31:0] address,
                                          input logic [8:0] mask);
        decode = T_UNMAPPED;
        case (address[31:16])
            16'h0000: decode = mask[BIT_MEMORY] ? T_MEMORY : T_UNMAPPED;
            16'h0001: begin
                case (address[15:12])
                    4'h0: decode = mask[BIT_CONV] ? T_RKCV : T_UNMAPPED;
                    4'h1: decode = mask[BIT_GEMM] ? T_RKCM : T_UNMAPPED;
                    default: decode = T_UNMAPPED;
                endcase
            end
            16'h0002: begin
                // 0x2_0000..0x2_0fff = the OP-DISPATCH command page ("RKOP"):
                // the descriptor written here SELECTS the engine, which is the
                // goal's central requirement. It was already reserved here.
                // 0x2_1000..0x2_2fff stays unmapped (explicit SLVERR).
                // 0x2_3000 = EW page, 0x2_4000 = ew-int page.
                case (address[15:12])
                    4'h0: decode = mask[BIT_DISPATCH] ? T_DISPATCH : T_UNMAPPED;
                    4'h3: decode = mask[BIT_EW] ? T_RKEW : T_UNMAPPED;
                    4'h4: decode = mask[BIT_EWINT] ? T_EWINT : T_UNMAPPED;
                    default: decode = T_UNMAPPED;
                endcase
            end
            16'h0004: decode = mask[BIT_BAND] ? T_RKPP_BAND : T_UNMAPPED;
            16'h0005: decode = (mask[BIT_BAND] && (address[15:0] < 16'h3000))
                                ? T_RKPP_BAND : T_UNMAPPED;
            // EW sparse aperture: 1 MiB decoded, six captured physical banks
            // (docs/EW_APERTURE_AUDIT.md). Holes are explicit SLVERR.
            16'h1000, 16'h1001, 16'h1002, 16'h1003, 16'h1004, 16'h1005,
            16'h1006, 16'h1007, 16'h1008, 16'h1009, 16'h100a, 16'h100b,
            16'h100c, 16'h100d, 16'h100e, 16'h100f:
                decode = (mask[BIT_EW_APERTURE] && (ew_bank(address) != 3'd7))
                         ? T_EW_APERTURE : T_UNMAPPED;
            // ew-int sparse aperture: 1 MiB decoded, four captured 4 KiB banks
            // (docs/EW_INT_APERTURE_AUDIT.md). Holes are explicit SLVERR.
            16'h1100, 16'h1101, 16'h1102, 16'h1103, 16'h1104, 16'h1105,
            16'h1106, 16'h1107, 16'h1108, 16'h1109, 16'h110a, 16'h110b,
            16'h110c, 16'h110d, 16'h110e, 16'h110f:
                decode = (mask[BIT_EWINT_APERTURE] && (ew_int_bank(address) != 3'd7))
                         ? T_EWINT_APERTURE : T_UNMAPPED;
            default: decode = T_UNMAPPED;
        endcase
    endfunction

    // EW captured BO banks (docs/MERGED_IMAGE_PLAN.md §3.5). The nine frozen
    // production command BOs contain these absolute device addresses; the whole
    // 100 KiB physical budget is preserved. Copied unmodified from
    // fpga/ypcb_image_b_top.sv:128-136.
    function automatic logic [2:0] ew_bank(input logic [31:0] address);
        if (address >= 32'h1000_1000 && address < 32'h1000_2000) ew_bank = 3'd0;  // A, 4 KiB
        else if (address >= 32'h1002_0000 && address < 32'h1002_1000) ew_bank = 3'd1;  // B, 4 KiB
        else if (address >= 32'h1004_0000 && address < 32'h1004_1000) ew_bank = 3'd2;  // D, 4 KiB
        else if (address >= 32'h1006_0000 && address < 32'h1006_2000) ew_bank = 3'd3;  // scratch, 8 KiB
        else if (address >= 32'h100e_0000 && address < 32'h100f_0000) ew_bank = 3'd4;  // command, 64 KiB
        else if (address >= 32'h100f_0000 && address < 32'h100f_4000) ew_bank = 3'd5;  // task, 16 KiB
        else ew_bank = 3'd7;  // hole: explicit SLVERR
    endfunction

    // ew-int sparse aperture banks (docs/EW_INT_APERTURE_AUDIT.md): four 4 KiB
    // physical banks A/B/D/C inside the 1 MiB decode; holes are explicit
    // SLVERR/mem_rsp_error and must never alias. Copied unmodified from
    // fpga/ypcb_image_b_top.sv:148-154.
    function automatic logic [2:0] ew_int_bank(input logic [31:0] address);
        if (address >= 32'h1100_1000 && address < 32'h1100_2000) ew_int_bank = 3'd0;  // A
        else if (address >= 32'h1100_2000 && address < 32'h1100_3000) ew_int_bank = 3'd1;  // B
        else if (address >= 32'h1100_3000 && address < 32'h1100_4000) ew_int_bank = 3'd2;  // D
        else if (address >= 32'h1100_4000 && address < 32'h1100_5000) ew_int_bank = 3'd3;  // C
        else ew_int_bank = 3'd7;  // hole: explicit SLVERR / mem_rsp_error
    endfunction

    // ---- AXI4-Lite front end: one transaction at a time -------------------
    // Copied from fpga/ypcb_merged_top.sv:156-233 / 506-588 (proven scaffold
    // front end): the bridge drives one transaction at a time; this block
    // collects AW/W (or AR) into latches, dispatches to exactly one target and
    // forwards that target's response. It does not queue or reorder.
    localparam logic [1:0] W_COLLECT = 2'd0, W_DISPATCH = 2'd1, W_RESPONSE = 2'd2;
    localparam logic [1:0] R_COLLECT = 2'd0, R_DISPATCH = 2'd1, R_RESPONSE = 2'd2;

    logic [1:0] write_state_q, read_state_q;
    logic [31:0] write_addr_q, write_data_q, read_addr_q;
    logic [3:0] write_strb_q;
    logic [2:0] write_prot_q, read_prot_q;
    logic [3:0] write_target_q, read_target_q;

    // ======== OP-DISPATCH COMMAND PAGE ("RKOP") at 0x0002_0000 ==============
    // The goal's central requirement: ONE task descriptor names the op, and the
    // hardware routes the job to the engine that implements it. Before this,
    // selection lived entirely in the host's ADDRESS.
    //
    // Integration shape (deliberately non-invasive): the dispatcher/sequencer
    // form a SECOND AXI-Lite master, arbitrated against the JTAG bridge into the
    // EXISTING transaction sequencer. The decode, the page routing and every
    // proven engine page are untouched.
    localparam int unsigned NENG_DISP = 6;

    wire        disp_awready, disp_wready, disp_bvalid, disp_arready, disp_rvalid;
    wire [1:0]  disp_bresp, disp_rresp;
    wire [31:0] disp_rdata;

    wire [NENG_DISP-1:0]    eng_start_valid, eng_start_ready;
    wire [NENG_DISP*32-1:0] eng_start_address, eng_start_amount;
    wire [31:0]             eng_start_tag;
    wire [NENG_DISP-1:0]    eng_busy_bus, eng_done_bus, eng_error_bus;
    wire [NENG_DISP*8-1:0]  eng_error_code_bus;
    wire [NENG_DISP*32-1:0] eng_completed_tasks_bus;

    wire        disp_irq, disp_busy, disp_done, disp_error;
    wire [7:0]  disp_error_code, disp_engine_code;
    wire [31:0] disp_result_tag, disp_result_tasks;
    wire [31:0] disp_job_page_index;
    wire [7:0]  disp_result_engine;

    // Sequencer AXI master
    // The sequencer is WRITE-ONLY: it issues exactly four AXI writes (START
    // ADDRESS / AMOUNT / TAG / COMMAND) and never a read. There is therefore no
    // seq_ar* path at all -- the arbiter presents "no read request" while it
    // owns the bus, which is the honest model rather than dangling wires.
    wire [31:0] seq_awaddr, seq_wdata;
    wire [2:0]  seq_awprot;
    wire [3:0]  seq_wstrb;
    wire        seq_awvalid, seq_wvalid, seq_bready;
    logic       seq_awready, seq_wready, seq_bvalid;
    logic [1:0] seq_bresp;
    wire        seq_done, seq_error, seq_desc_ready, seq_ack_refused;
    wire [7:0]  seq_error_code;
    wire [3:0]  seq_active_slot;
    logic [3:0] dispatch_seq_slot_q;
    logic       dispatch_seq_complete_q;
    wire        dispatch_seq_failed = seq_done && seq_error;

    // The dispatcher accepts the selected slot before the sequencer has
    // completed the five page writes. Keep stale page IRQ/error state hidden
    // during that window, and retain the accepted slot so a sequencer failure
    // can be reported through that slot's existing result path.
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            dispatch_seq_slot_q <= 4'hf;
            dispatch_seq_complete_q <= 1'b0;
        end else begin
            if (|eng_start_valid) begin
                dispatch_seq_slot_q <= onehot_to_slot(eng_start_valid);
                dispatch_seq_complete_q <= 1'b0;
            end else if (seq_done && !seq_error) begin
                dispatch_seq_complete_q <= 1'b1;
            end
        end
    end

    function automatic logic [2:0] slot_to_page(input logic [3:0] slot);
        begin
            case (slot)
                4'd0: slot_to_page = 3'(PG_CONV);
                4'd1: slot_to_page = 3'(PG_GEMM);
                4'd2: slot_to_page = 3'(PG_EW);
                4'd3: slot_to_page = 3'(PG_EWINT);
                4'd4: slot_to_page = 3'(PG_BAND);
                4'd5: slot_to_page = 3'(PG_EW);
                default: slot_to_page = 3'd7;
            endcase
        end
    endfunction

    function automatic logic [3:0] onehot_to_slot(input logic [NENG_DISP-1:0] v);
        begin
            onehot_to_slot = 4'hf;
            for (int i = 0; i < NENG_DISP; i = i + 1)
                if (v[i]) onehot_to_slot = 4'(i);
        end
    endfunction

    // Absolute base of the engine page the sequencer is driving, from the
    // documented map. The sequencer adds the page-relative register offset.
    function automatic logic [31:0] page_base_of(input logic [3:0] slot);
        begin
            case (slot)
                4'd0: page_base_of = CONV_PAGE_BASE;   // 0x0001_0000
                4'd1: page_base_of = GEMM_PAGE_BASE;   // 0x0001_1000
                4'd2: page_base_of = EW_PAGE_BASE;     // 0x0002_3000
                4'd3: page_base_of = EWINT_PAGE_BASE;  // 0x0002_4000
                4'd4: page_base_of = POOL_BAND_BASE;   // 0x0004_0000
                4'd5: page_base_of = EW_PAGE_BASE;     // FDIV shares the EW page
                default: page_base_of = 32'h0;
            endcase
        end
    endfunction
    // Pool slot 4 is a BAND: the descriptor's latched PAGE_INDEX selects the
    // 4 KiB child window the sequencer writes (and the band's result selector).
    // job_page_index is stable from the dispatcher start pulse through the job.
    wire [31:0] seq_page_base = page_base_of(seq_active_slot) +
        ((seq_active_slot == 4'd4) ? (disp_job_page_index << 12) : 32'd0);

    rk_op_dispatch_sequencer op_dispatch_seq (
        .clk(clk), .rst_n(reset_n),
        .desc_valid(|eng_start_valid),
        .desc_op(8'd0),
        .desc_addr(eng_start_address[31:0]),      // VERBATIM
        .desc_amount(eng_start_amount[31:0]),     // VERBATIM
        .desc_tag(eng_start_tag),                 // VERBATIM
        .desc_ready(seq_desc_ready),      // sequencer's own idle output
        .page_base(seq_page_base),
        .engine_slot(onehot_to_slot(eng_start_valid)),
        .active_slot(seq_active_slot),
        .m_axil_awaddr(seq_awaddr), .m_axil_awprot(seq_awprot),
        .m_axil_awvalid(seq_awvalid), .m_axil_awready(seq_awready),
        .m_axil_wdata(seq_wdata), .m_axil_wstrb(seq_wstrb),
        .m_axil_wvalid(seq_wvalid), .m_axil_wready(seq_wready),
        .m_axil_bresp(seq_bresp), .m_axil_bvalid(seq_bvalid),
        .m_axil_bready(seq_bready),
        .done(seq_done), .error(seq_error), .error_code(seq_error_code),
        .launched_op(),
        // FINDING 7 (2026-11-13): the sequencer now acknowledges the previous
        // result (COMMAND=2) before arming the next job. `ack_refused` is
        // evidence that the page had nothing to acknowledge (fresh page, or a
        // page with no result slot) -- it is observed on the LED aggregate so a
        // stream of silently-refused acknowledges cannot hide.
        .ack_refused(seq_ack_refused)
    );


    logic aw_captured_q, w_captured_q, aw_sent_q, w_sent_q;
    logic ar_captured_q, ar_sent_q;

    wire aw_accept = vh_awvalid && vh_awready;
    wire w_accept = vh_wvalid && vh_wready;
    wire ar_accept = vh_arvalid && vh_arready;

    assign vh_awready = reset_n && (write_state_q == W_COLLECT) && !aw_captured_q;
    assign vh_wready = reset_n && (write_state_q == W_COLLECT) && !w_captured_q;
    assign vh_arready = reset_n && (read_state_q == R_COLLECT) && !ar_captured_q;

    // ---- 2:1 AXI4-Lite arbiter: JTAG bridge vs op-dispatch sequencer -------
    // The grant is LATCHED for the whole transaction so a write cannot be split
    // between masters. JTAG wins ties: it is the host's path.
    //
    // The masters are mutually exclusive by construction: a dispatched job is
    // submitted through T_DISPATCH, and the sequencer only becomes active AFTER
    // that submit is accepted, so host and sequencer never contend for the same
    // cycle in practice. The arbiter still exists so the bus has exactly ONE
    // driver for every signal -- which is what a synthesis DRC will demand.
    logic seq_owns_q;

    // GRANT LATCH BUG (this is what produced the stale mailbox response the
    // scaffold bench reported: seq_got=001f vs seq_want=0020):
    // the first version dropped the grant as soon as the sequencer stopped
    // asserting awvalid/wvalid -- which happens DURING the transaction, right
    // after the AW/W handshake. The response mux then flipped back to the
    // bridge mid-flight and the response was lost / misrouted.
    //
    // A grant must be held for the WHOLE transaction: from the first request
    // until the response is retired (bvalid && bready, or rvalid && rready).
    // The sequencer signals completion through its own `seq_done`.
    wire seq_wants = (seq_active_slot != 4'hf) &&
                     (seq_awvalid || seq_wvalid || seq_bvalid);
    // Only a WRITE response can retire a sequencer transaction.
    wire seq_retired = seq_bvalid && seq_bready;

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) seq_owns_q <= 1'b0;
        else if (!seq_owns_q && seq_wants) seq_owns_q <= 1'b1;
        else if (seq_owns_q && seq_retired) seq_owns_q <= 1'b0;
    end

    // Request mux (latched grant).
    assign vh_awaddr = seq_owns_q ? seq_awaddr : b_awaddr;
    assign vh_awprot = seq_owns_q ? seq_awprot : b_awprot;
    assign vh_awvalid = seq_owns_q ? seq_awvalid : b_awvalid;
    assign vh_wdata = seq_owns_q ? seq_wdata : b_wdata;
    assign vh_wstrb = seq_owns_q ? seq_wstrb : b_wstrb;
    assign vh_wvalid = seq_owns_q ? seq_wvalid : b_wvalid;
    // No read path on the sequencer: while it owns the bus, no AR is issued.
    assign vh_araddr  = b_araddr;
    assign vh_arprot  = b_arprot;
    assign vh_arvalid = b_arvalid && !seq_owns_q;
    // The bridge's b_bready/b_rready are ITS outputs (when it can accept a
    // response); the FSM's vh_*ready are the response-accept signals. Route them
    // in the correct direction: FSM response-ready -> the arbiter's mux input.
    assign vh_bready = seq_owns_q ? seq_bready : b_bready;   // b_bready = bridge output
    assign vh_rready = b_rready;   // only the bridge ever reads

    // Response routing: the FSM's handshake signals go back to the owner.
    assign b_awready = vh_awready && !seq_owns_q;
    assign b_wready  = vh_wready  && !seq_owns_q;
    assign b_arready = vh_arready && !seq_owns_q;
    assign b_bvalid  = vh_bvalid  && !seq_owns_q;
    assign b_bresp   = vh_bresp;
    assign b_rvalid  = vh_rvalid  && !seq_owns_q;
    assign b_rdata   = vh_rdata;
    assign b_rresp   = vh_rresp;

    assign seq_awready = vh_awready && seq_owns_q;
    assign seq_wready  = vh_wready  && seq_owns_q;
    // (no seq_arready: the sequencer never issues a read)
    assign seq_bvalid  = vh_bvalid  && seq_owns_q;
    assign seq_bresp   = vh_bresp;
    // (no seq_rvalid/rdata/rresp: the sequencer is write-only)

    wire dispatch_awvalid = (write_state_q == W_DISPATCH) && !aw_sent_q;

    // The INT8 conv engine is a sequential byte-serial MAC: the captured 5x5
    // C8/OC32 shape needs roughly 0.6-0.9 M shared-memory transactions after
    // the page handshake. Keep the dispatcher watchdog above that (4 M cycles =
    // 84 ms at 50 MHz) while the host-side 30 s job timeout remains the outer
    // bound. FP16/GEMM/pool jobs finish far earlier.
    rk_op_dispatch #(.NENGINES(NENG_DISP), .POOL_PAGES(POOL_BAND_PAGES),
                     .JOB_TIMEOUT_CYCLES(1 << 22)) op_dispatch (
        .clk(clk), .rst_n(reset_n),
        .s_axil_awaddr({20'd0, write_addr_q[11:0]}), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid((write_state_q == W_DISPATCH) && !aw_sent_q && (write_target_q == T_DISPATCH)),
        .s_axil_awready(disp_awready),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid((write_state_q == W_DISPATCH) && !w_sent_q && (write_target_q == T_DISPATCH)),
        .s_axil_wready(disp_wready),
        .s_axil_bresp(disp_bresp), .s_axil_bvalid(disp_bvalid),
        .s_axil_bready(vh_bready && (write_target_q == T_DISPATCH)),
        .s_axil_araddr({20'd0, read_addr_q[11:0]}), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid((read_state_q == R_DISPATCH) && !ar_sent_q && (read_target_q == T_DISPATCH)),
        .s_axil_arready(disp_arready),
        .s_axil_rdata(disp_rdata), .s_axil_rresp(disp_rresp),
        .s_axil_rvalid(disp_rvalid),
        .s_axil_rready(vh_rready && (read_target_q == T_DISPATCH)),
        .eng_start_valid(eng_start_valid), .eng_start_ready(eng_start_ready),
        // The dispatcher drives the SAME verbatim address/amount to every slot;
        // the sequencer consumes the canonical copy from slot 0. The remaining
        // slots are wired but unused by design, not by accident. The tag is
        // forwarded separately because engine pages store it with their result.
        .eng_start_address(eng_start_address), .eng_start_amount(eng_start_amount),
        .eng_start_tag(eng_start_tag),
        .eng_busy(eng_busy_bus), .eng_done(eng_done_bus),
        .eng_error(eng_error_bus), .eng_error_code(eng_error_code_bus),
        .eng_completed_tasks(eng_completed_tasks_bus),
        .irq(disp_irq), .busy(disp_busy), .done(disp_done), .error(disp_error),
        .error_code(disp_error_code), .engine_error_code(disp_engine_code),
        .result_tag(disp_result_tag), .result_tasks(disp_result_tasks),
        .result_engine(disp_result_engine),
        .job_page_index(disp_job_page_index)
    );


    wire dispatch_wvalid = (write_state_q == W_DISPATCH) && !w_sent_q;
    wire dispatch_arvalid = (read_state_q == R_DISPATCH) && !ar_sent_q;

    // ---- dispatcher job bus: engine busy/done/error -----------------------
    // A slot maps to a page that already exposes page_busy / page_done /
    // page_error / page_irq. Slots with no such page stay tied so a job sent
    // there fails closed rather than hanging.
    // Every slot is always ready: the dispatcher's start-ack is about picking a
    // slot, while the SEQUENCER owns the real four-write handshake downstream.
    // Driving bit 0 from the sequencer as well was a multiple-driver error.
    // The result bindings below are qualified by `dispatch_seq_complete_q`, so
    // a page's stale IRQ/error cannot finish a new descriptor before its launch
    // writes complete. A sequencer failure is instead forwarded as the selected
    // slot's error with its exact code in ENG_CODE.
    assign eng_start_ready = {NENG_DISP{1'b1}};

    // FINDING 6 (2026-11-13): real per-page completed-task counts. The pages
    // computed these all along but exported no port, so the top hardcoded 1.
    wire [31:0] conv_completed_tasks, gemm_completed_tasks;
    wire [31:0] ew_completed_tasks, ew_int_completed_tasks;
    // ---- page buses (seven engine/aperture pages) -------------------------
    wire [NPAGES-1:0] page_awvalid, page_awready, page_wvalid, page_wready,
                      page_bvalid, page_arvalid, page_arready, page_rvalid,
                      page_bready, page_rready;
    wire [NPAGES*2-1:0] page_bresp, page_rresp;
    wire [NPAGES*32-1:0] page_rdata;
    wire [NPAGES-1:0] page_busy, page_irq, page_done, page_error;
    wire [NPAGES*8-1:0] page_error_code;
    // Tie each absent status lane independently. GEMM exports its latched
    // error/code, but uses held IRQ (not a separate done output) for completion.
    localparam logic [NPAGES-1:0] PAGE_NO_DONE_LANES =
        (1 << PG_GEMM) | (1 << PG_BAND) | (1 << PG_EW) | (1 << PG_EW_APERTURE) |
        (1 << PG_EWINT_APERTURE);
    localparam logic [NPAGES-1:0] PAGE_NO_ERROR_LANES =
        (1 << PG_EW_APERTURE) | (1 << PG_EWINT_APERTURE);

    // ---- engine busy aggregation -----------------------------------------
    // One job at a time across the shared window. `any_engine_busy` also keeps
    // the host off the shared window while any engine or aperture is active
    // (the Image B aggregate, extended with the conv/GEMM engines Image B did
    // not carry).
    //
    // CORRECTED 2026-11-13: the old note here claimed "rk_ew_axi exports no busy
    // line at all". That is FALSE -- rtl/rk_ew_axi.sv:34 declares
    // `output logic busy` (= core_busy) and this top CONNECTS it (to
    // `ew_page_busy`, which drives the EW aperture's `page_busy` ownership input).
    // The EW control page is still absent from this aggregate because the top
    // deliberately ties page_busy[PG_EW] to 0 (see the assignment after the EW
    // page instance): folding the EW job-active signal into any_engine_busy
    // would gate `host_memory_enable` during every EW job, which is a
    // host-transport availability change that has NOT been characterised against
    // the mailbox bench. Recorded as an open EW integration gap, not papered
    // over. The dispatcher's own single-job latch already prevents a second job
    // from being accepted while one is running, so nothing is unsound meanwhile.
    wire host_mem_busy;
    wire any_engine_busy = page_busy[PG_CONV] | page_busy[PG_GEMM] |
                           page_busy[PG_BAND] | page_busy[PG_EWINT] |
                           page_busy[PG_EW_APERTURE] | page_busy[PG_EWINT_APERTURE];
    wire host_memory_enable = reset_n && !any_engine_busy;

    // Per-engine memory readiness: complement of every OTHER window master's
    // busy plus the host bridge (the proven `ypcb_dual_endpoint_top.sv`
    // mutual-exclusion pattern, and the TODO Image A left for the day the
    // engines exposed independent busy lines -- they do now). A page must NOT
    // include its own busy, or a running page would report memory_ready=0.
    // The apertures are a different memory subsystem (absolute addresses) and
    // are deliberately NOT part of this window's readiness set.
    wire conv_page_memory_ready = reset_n && !host_mem_busy &&
                                  !page_busy[PG_GEMM] && !page_busy[PG_BAND];
    wire gemm_page_memory_ready = reset_n && !host_mem_busy &&
                                  !page_busy[PG_CONV] && !page_busy[PG_BAND];
    wire pool_band_memory_ready = reset_n && !host_mem_busy &&
                                  !page_busy[PG_CONV] && !page_busy[PG_GEMM];

    for (genvar p = 0; p < NPAGES; p = p + 1) begin : page_route
        assign page_awvalid[p] = dispatch_awvalid && (write_target_q == 4'(2 + p));
        assign page_wvalid[p]  = dispatch_wvalid  && (write_target_q == 4'(2 + p));
        assign page_arvalid[p] = dispatch_arvalid && (read_target_q == 4'(2 + p));
        assign page_bready[p]  = vh_bready && (write_state_q == W_RESPONSE) &&
                                 (write_target_q == 4'(2 + p));
        assign page_rready[p]  = vh_rready && (read_state_q == R_RESPONSE) &&
                                 (read_target_q == 4'(2 + p));
    end

    logic page_awready_sel, page_wready_sel, page_bvalid_sel;
    logic [1:0] page_bresp_sel, page_rresp_sel;
    logic page_arready_sel, page_rvalid_sel;
    logic [31:0] page_rdata_sel;
    always_comb begin
        page_awready_sel = 1'b0;
        page_wready_sel = 1'b0;
        page_bvalid_sel = 1'b0;
        page_bresp_sel = 2'b00;
        page_arready_sel = 1'b0;
        page_rvalid_sel = 1'b0;
        page_rdata_sel = 32'd0;
        page_rresp_sel = 2'b00;
        for (integer q = 0; q < NPAGES; q = q + 1) begin
            if (write_target_q == 4'(2 + q)) begin
                page_awready_sel = page_awready[q];
                page_wready_sel = page_wready[q];
                page_bvalid_sel = page_bvalid[q];
                page_bresp_sel = page_bresp[q*2+:2];
            end
            if (read_target_q == 4'(2 + q)) begin
                page_arready_sel = page_arready[q];
                page_rvalid_sel = page_rvalid[q];
                page_rdata_sel = page_rdata[q*32+:32];
                page_rresp_sel = page_rresp[q*2+:2];
            end
        end
    end

    // ---- shared 64 KiB host window (rk_bram + AXI halfword bridge) --------
    wire mem_awready, mem_wready, mem_bvalid, mem_arready, mem_rvalid;
    wire [1:0] mem_bresp, mem_rresp;
    wire [31:0] mem_rdata;
    wire mem_req_valid, mem_req_ready, mem_req_write;
    wire [31:0] mem_req_addr;
    wire [15:0] mem_req_wdata;
    wire mem_rsp_valid, mem_rsp_ready;
    wire [15:0] mem_rsp_rdata;
    wire mem_rsp_error;       // rk_bram response error (driven by rk_bram)

    wire mem_awvalid = dispatch_awvalid && (write_target_q == T_MEMORY);
    wire mem_wvalid = dispatch_wvalid && (write_target_q == T_MEMORY);
    wire mem_arvalid = dispatch_arvalid && (read_target_q == T_MEMORY);
    wire mem_bready = vh_bready && (write_state_q == W_RESPONSE) && (write_target_q == T_MEMORY);
    wire mem_rready = vh_rready && (read_state_q == R_RESPONSE) && (read_target_q == T_MEMORY);

    // ---- shared-memory arbitration (D3) -----------------------------------
    // The 64 KiB halfword window has ONE physical request port. rk_bram itself
    // permits only one outstanding transaction (`req_ready = !rsp_valid ||
    // rsp_ready`), so the arbitration only has to (a) present one master's
    // request at a time and (b) route the response back to whoever owns the
    // outstanding transaction.
    //
    // FIX HISTORY (preserved from fpga/ypcb_merged_top.sv:263-268, do not
    // regress): the first version of this arbiter latched an owner and muxed
    // rsp_ready from the latched owner; that deadlocked the host path because
    // the latched owner's own rsp_ready was still the value from before the
    // transaction began. Tracking the owner of the *outstanding request* (set
    // when the request is accepted) removes that cycle entirely.
    //
    // Fixed priority host > conv > gemm > pool_band. The grant terms depend
    // only on the masters' req_valid lines -- NOT on mem_req_ready or on any
    // response line -- so there is no combinational loop through the grant
    // (the page's own req_valid does not depend on its req_ready, and rk_bram's
    // req_ready depends only on its internal response registers).
    wire host_mem_req_valid, host_mem_req_ready, host_mem_req_write;
    wire [31:0] host_mem_req_addr;
    wire [15:0] host_mem_req_wdata;
    wire host_mem_rsp_valid, host_mem_rsp_ready;
    wire [15:0] host_mem_rsp_rdata;
    wire host_mem_rsp_error;

    wire conv_mem_req_valid, conv_mem_req_ready, conv_mem_req_write;
    wire [31:0] conv_mem_req_addr;
    wire [15:0] conv_mem_req_wdata;
    wire conv_mem_rsp_valid, conv_mem_rsp_ready;
    wire [15:0] conv_mem_rsp_rdata;
    wire conv_mem_rsp_error;

    wire gemm_mem_req_valid, gemm_mem_req_ready, gemm_mem_req_write;
    wire [31:0] gemm_mem_req_addr;
    wire [15:0] gemm_mem_req_wdata;
    wire gemm_mem_rsp_valid, gemm_mem_rsp_ready;
    wire [15:0] gemm_mem_rsp_rdata;
    wire gemm_mem_rsp_error;

    wire band_mem_req_valid, band_mem_req_ready, band_mem_req_write;
    wire [31:0] band_mem_req_addr;
    wire [15:0] band_mem_req_wdata;
    wire band_mem_rsp_valid, band_mem_rsp_ready;
    wire [15:0] band_mem_rsp_rdata;
    wire band_mem_rsp_error;

    wire mem_grant_host = host_mem_req_valid;
    wire mem_grant_conv = !mem_grant_host && conv_mem_req_valid;
    wire mem_grant_gemm = !mem_grant_host && !mem_grant_conv && gemm_mem_req_valid;
    wire mem_grant_band = !mem_grant_host && !mem_grant_conv && !mem_grant_gemm &&
                          band_mem_req_valid;

    assign mem_req_valid = mem_grant_host || mem_grant_conv || mem_grant_gemm || mem_grant_band;
    assign mem_req_write = mem_grant_host ? host_mem_req_write :
                           mem_grant_conv ? conv_mem_req_write :
                           mem_grant_gemm ? gemm_mem_req_write : band_mem_req_write;
    assign mem_req_addr  = mem_grant_host ? host_mem_req_addr :
                           mem_grant_conv ? conv_mem_req_addr :
                           mem_grant_gemm ? gemm_mem_req_addr : band_mem_req_addr;
    assign mem_req_wdata = mem_grant_host ? host_mem_req_wdata :
                           mem_grant_conv ? conv_mem_req_wdata :
                           mem_grant_gemm ? gemm_mem_req_wdata : band_mem_req_wdata;

    assign host_mem_req_ready = mem_grant_host && mem_req_ready;
    assign conv_mem_req_ready = mem_grant_conv && mem_req_ready;
    assign gemm_mem_req_ready = mem_grant_gemm && mem_req_ready;
    assign band_mem_req_ready = mem_grant_band && mem_req_ready;

    // Which master owns the transaction currently in flight: 1 host, 2 conv,
    // 3 gemm, 4 pool band. (Masters 5/6 -- EW, ew-int -- have no low-window
    // port; see D3. Adding one means one more grant term, one owner constant
    // and one rsp term here.)
    localparam logic [2:0] OWNER_HOST = 3'd1, OWNER_CONV = 3'd2,
                           OWNER_GEMM = 3'd3, OWNER_BAND = 3'd4;
    logic [2:0] mem_rsp_owner_q;
    wire mem_req_accept = mem_req_valid && mem_req_ready;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) mem_rsp_owner_q <= OWNER_HOST;   // host owns the port at reset
        else if (mem_req_accept)
            mem_rsp_owner_q <= mem_grant_host ? OWNER_HOST :
                               mem_grant_conv ? OWNER_CONV :
                               mem_grant_gemm ? OWNER_GEMM : OWNER_BAND;
    end

    assign host_mem_rsp_valid = mem_rsp_valid && mem_rsp_owner_q == OWNER_HOST;
    assign conv_mem_rsp_valid = mem_rsp_valid && mem_rsp_owner_q == OWNER_CONV;
    assign gemm_mem_rsp_valid = mem_rsp_valid && mem_rsp_owner_q == OWNER_GEMM;
    assign band_mem_rsp_valid = mem_rsp_valid && mem_rsp_owner_q == OWNER_BAND;
    assign host_mem_rsp_rdata = mem_rsp_rdata;
    assign conv_mem_rsp_rdata = mem_rsp_rdata;
    assign gemm_mem_rsp_rdata = mem_rsp_rdata;
    assign band_mem_rsp_rdata = mem_rsp_rdata;
    assign host_mem_rsp_error = mem_rsp_error;
    assign conv_mem_rsp_error = mem_rsp_error;
    assign gemm_mem_rsp_error = mem_rsp_error;
    assign band_mem_rsp_error = mem_rsp_error;
    assign mem_rsp_ready = (mem_rsp_owner_q == OWNER_HOST) ? host_mem_rsp_ready :
                           (mem_rsp_owner_q == OWNER_CONV) ? conv_mem_rsp_ready :
                           (mem_rsp_owner_q == OWNER_GEMM) ? gemm_mem_rsp_ready :
                                                              band_mem_rsp_ready;

    rk_axil_mem_bridge #(.BASE(BRAM_BASE), .BYTES(33'(BRAM_BYTES))) memory_bridge (
        .clk(clk), .rst_n(reset_n),
        .host_enable(host_memory_enable),
        .busy(host_mem_busy),
        .s_axil_awaddr(write_addr_q), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(mem_awvalid), .s_axil_awready(mem_awready),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(mem_wvalid), .s_axil_wready(mem_wready),
        .s_axil_bresp(mem_bresp), .s_axil_bvalid(mem_bvalid),
        .s_axil_bready(mem_bready),
        .s_axil_araddr(read_addr_q), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(mem_arvalid), .s_axil_arready(mem_arready),
        .s_axil_rdata(mem_rdata), .s_axil_rresp(mem_rresp),
        .s_axil_rvalid(mem_rvalid), .s_axil_rready(mem_rready),
        .mem_req_valid(host_mem_req_valid), .mem_req_ready(host_mem_req_ready),
        .mem_req_write(host_mem_req_write), .mem_req_addr(host_mem_req_addr),
        .mem_req_wdata(host_mem_req_wdata), .mem_rsp_valid(host_mem_rsp_valid),
        .mem_rsp_ready(host_mem_rsp_ready), .mem_rsp_rdata(host_mem_rsp_rdata),
        .mem_rsp_error(host_mem_rsp_error)
    );

    rk_bram #(.BYTES(BRAM_BYTES), .BASE(BRAM_BASE)) memory (
        .clk(clk), .rst_n(reset_n),
        .req_valid(mem_req_valid), .req_ready(mem_req_ready),
        .req_write(mem_req_write), .req_addr(mem_req_addr),
        .req_wdata(mem_req_wdata),
        .rsp_valid(mem_rsp_valid), .rsp_ready(mem_rsp_ready),
        .rsp_rdata(mem_rsp_rdata), .rsp_error(mem_rsp_error),
        // The second physical port stays idle in this architecture: every engine
        // and the host share the arbitrated request port (same choice as the
        // adopted six-page image and both split images).
        /* verilator lint_off PINCONNECTEMPTY */
        .host_valid(1'b0), .host_ready(), .host_write(1'b0),
        .host_addr(32'd0), .host_wdata(16'd0),
        .host_rsp_valid(), .host_rsp_ready(1'b0),
        .host_rdata(), .host_error()
        /* verilator lint_on PINCONNECTEMPTY */
    );

    // ======================================================================
    // PAGE INSTANCES -- each copied unmodified from its proven split image.
    // Control pages receive PAGE-RELATIVE addresses (the convention every
    // proven top uses: fpga/ypcb_dual_endpoint_top.sv:288 and
    // fpga/ypcb_ppu_corpus_top.sv:175 pass `{20'd0, write_address_q[11:0]}`);
    // the two apertures receive ABSOLUTE addresses because their bank decode
    // is defined on captured device addresses.
    // (Image B passed absolute addresses to its control pages -- a scaffold
    // defect, fixed here at the top by the Lead's ruling; the page register
    // blocks decode 0x00/0x0c/0x10 directly and can never match an absolute
    // 0x0002_3xxx.)
    // ======================================================================

    // ---- page-to-page handshake nets (declared before any page instance) --
    // EW aperture staging handshake: `memory_ready` is high only when the
    // aperture has no host transaction pending and no engine transaction in
    // flight (rtl/rk_ew_aperture.sv:309-311). It is the EW page's submit gate.
    wire ew_aperture_memory_ready;
    // ew-int page <-> aperture handshake: aperture `memory_ready` -> page job
    // control, page `page_busy` -> aperture host-access gate
    // (rtl/rk_ew_int_aperture.sv:193-196, 234). This is the proven two-way
    // ownership handshake from Image B (ypcb_image_b_top.sv:512-513).
    wire ew_int_page_mem_ready;
    wire ew_int_page_busy;
    // Page <-> aperture engine bus (16-bit serialized, absolute addresses):
    // the ew-int page is the single client; the aperture supplies the banks.
    // Exactly Image B's point-to-point wiring (ypcb_image_b_top.sv:529-537 <->
    // 575-583). These addresses live at 0x1100_xxxx, i.e. OUTSIDE the 64 KiB
    // window, which is why ew-int must not be a low-window arbiter master (D3).
    wire ew_int_engine_req_valid, ew_int_engine_req_ready;
    wire ew_int_engine_req_write;
    wire [31:0] ew_int_engine_req_addr;
    wire [15:0] ew_int_engine_req_wdata;
    wire ew_int_engine_rsp_valid, ew_int_engine_rsp_ready;
    wire [15:0] ew_int_engine_rsp_rdata;
    wire ew_int_engine_rsp_error;

    // ---- page 0: RKCV runtime-decode conv engine (Image A, proven) --------
    // Source: fpga/ypcb_merged_top.sv:392-416. Wrapper
    // rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv (sha
    // 67490f62...a43f) around the final decoder (sha c9245c9f...4596c).
    // The page owns its own shared-window memory master while fetching the
    // command QWORDs and while the core runs (docs/MERGED_INTEGRATION_NOTES.md §3).
    rk_conv_runtime_page_axi conv_runtime_page (
        .clk(clk), .rst_n(reset_n),
        .page_cancel(!reset_n),
        .memory_ready(conv_page_memory_ready),
        .s_axil_awaddr(write_addr_q[15:0]), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_CONV]), .s_axil_awready(page_awready[PG_CONV]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_CONV]), .s_axil_wready(page_wready[PG_CONV]),
        .s_axil_bresp(page_bresp[PG_CONV*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_CONV]),
        .s_axil_bready(page_bready[PG_CONV]),
        .s_axil_araddr(read_addr_q[15:0]), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_CONV]), .s_axil_arready(page_arready[PG_CONV]),
        .s_axil_rdata(page_rdata[PG_CONV*32+:32]),
        .s_axil_rresp(page_rresp[PG_CONV*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_CONV]),
        .s_axil_rready(page_rready[PG_CONV]),
        .mem_req_valid(conv_mem_req_valid), .mem_req_ready(conv_mem_req_ready),
        .mem_req_write(conv_mem_req_write), .mem_req_addr(conv_mem_req_addr),
        .mem_req_wdata(conv_mem_req_wdata), .mem_rsp_valid(conv_mem_rsp_valid),
        .mem_rsp_ready(conv_mem_rsp_ready), .mem_rsp_rdata(conv_mem_rsp_rdata),
        .mem_rsp_error(conv_mem_rsp_error),
        .page_busy(page_busy[PG_CONV]), .page_done(page_done[PG_CONV]),
        .page_error(page_error[PG_CONV]),
        .page_error_code(page_error_code[PG_CONV*8+:8]),
        .completed_tasks(conv_completed_tasks)
    );

    // ---- page 1: RKCM CMAC GEMM page (Image A, proven) --------------------
    // Source: fpga/ypcb_merged_top.sv:428-453. The page exposes busy/irq and
    // latched error/code; only its absent one-cycle done lane is tied off.
    rk_cmac_gemm_axi #(.TIMEOUT_CYCLES(TIMEOUT_CYCLES)) gemm_page (
        .clk(clk), .rst_n(reset_n), .memory_ready(gemm_page_memory_ready),
        // Window-relative address (low 12 bits): the page is a 4 KiB slave and
        // its job-control decode uses the low byte, so passing the full window
        // address would decode as an unmapped register (rresp=11) and quarantine
        // the host bridge on the FIRST access.
        .s_axil_awaddr({20'd0, write_addr_q[11:0]}), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_GEMM]), .s_axil_awready(page_awready[PG_GEMM]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_GEMM]), .s_axil_wready(page_wready[PG_GEMM]),
        .s_axil_bresp(page_bresp[PG_GEMM*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_GEMM]),
        .s_axil_bready(page_bready[PG_GEMM]),
        .s_axil_araddr({20'd0, read_addr_q[11:0]}), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_GEMM]), .s_axil_arready(page_arready[PG_GEMM]),
        .s_axil_rdata(page_rdata[PG_GEMM*32+:32]),
        .s_axil_rresp(page_rresp[PG_GEMM*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_GEMM]),
        .s_axil_rready(page_rready[PG_GEMM]),
        .irq(page_irq[PG_GEMM]), .busy(page_busy[PG_GEMM]),
        .error(page_error[PG_GEMM]),
        .error_code(page_error_code[PG_GEMM*8+:8]),
        .completed_tasks(gemm_completed_tasks),
        .mem_req_valid(gemm_mem_req_valid), .mem_req_ready(gemm_mem_req_ready),
        .mem_req_write(gemm_mem_req_write), .mem_req_addr(gemm_mem_req_addr),
        .mem_req_wdata(gemm_mem_req_wdata), .mem_rsp_valid(gemm_mem_rsp_valid),
        .mem_rsp_ready(gemm_mem_rsp_ready), .mem_rsp_rdata(gemm_mem_rsp_rdata),
        .mem_rsp_error(gemm_mem_rsp_error)
    );

    // ---- page 2: RKPP 19 x 4 KiB pooling corpus band (Image B) -----------
    // Source: fpga/ypcb_image_b_top.sv:401-432. The wrapper selects the page
    // from the window address and arbitrates the 19 engine memory masters
    // behind one port. It receives the ABSOLUTE window address because its own
    // page selection is defined against BAND_BASE
    // (rtl/ppu/rk_ppu_pool_band_axi.sv:78-83).
    //
    // The band selects on the absolute address, then subtracts BAND_BASE and
    // supplies a page-relative 12-bit child offset. The RKOP PAGE_INDEX register
    // (0x34) is latched by the dispatcher and used both for the sequencer's
    // page base and this result selector; CMD_ADDR remains the raw command-BO
    // address and is never overloaded as a page index.
    wire pool_dispatch_irq, pool_dispatch_error;
    wire [7:0] pool_dispatch_error_code;
    wire [31:0] pool_dispatch_completed_tasks;

    rk_ppu_pool_band_axi #(
        .N_PAGES(POOL_BAND_PAGES),
        .BAND_BASE(POOL_BAND_BASE),
        .MEM_BASE(BRAM_BASE),
        .MEM_BYTES(33'(BRAM_BYTES)),
        .TIMEOUT_CYCLES(TIMEOUT_CYCLES)
    ) pool_band_page (
        .clk(clk), .rst_n(reset_n), .memory_ready(pool_band_memory_ready),
        .dispatch_start_valid(eng_start_valid[4]),
        .dispatch_page_index(disp_job_page_index),
        .s_axil_awaddr(write_addr_q), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_BAND]), .s_axil_awready(page_awready[PG_BAND]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_BAND]), .s_axil_wready(page_wready[PG_BAND]),
        .s_axil_bresp(page_bresp[PG_BAND*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_BAND]),
        .s_axil_bready(page_bready[PG_BAND]),
        .s_axil_araddr(read_addr_q), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_BAND]), .s_axil_arready(page_arready[PG_BAND]),
        .s_axil_rdata(page_rdata[PG_BAND*32+:32]),
        .s_axil_rresp(page_rresp[PG_BAND*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_BAND]),
        .s_axil_rready(page_rready[PG_BAND]),
        .mem_req_valid(band_mem_req_valid),
        .mem_req_ready(band_mem_req_ready),
        .mem_req_write(band_mem_req_write),
        .mem_req_addr(band_mem_req_addr),
        .mem_req_wdata(band_mem_req_wdata),
        .mem_rsp_valid(band_mem_rsp_valid),
        .mem_rsp_ready(band_mem_rsp_ready),
        .mem_rsp_rdata(band_mem_rsp_rdata),
        .mem_rsp_error(band_mem_rsp_error),
        .busy(page_busy[PG_BAND]), .irq(page_irq[PG_BAND]),
        .dispatch_irq(pool_dispatch_irq),
        .dispatch_error(pool_dispatch_error),
        .dispatch_error_code(pool_dispatch_error_code),
        .dispatch_completed_tasks(pool_dispatch_completed_tasks)
    );
    assign page_error[PG_BAND] = pool_dispatch_error;
    assign page_error_code[PG_BAND*8+:8] = pool_dispatch_error_code;


    // ---- EW engine memory path: AXI4 master -> adapter -> aperture engine port
    // This replaces the tie-off pair. `rk_ew_axi` drives a 512-bit AXI4 burst
    // master while `rk_ew_aperture` exposes a serialized 16-bit engine port; with
    // neither converted, the engine's memory path dead-ended and EW-FP16/FDIV
    // could only fail closed. `rk_ew_axi_bridge` (proven 29/29 in both simulators,
    // build/ew-adapter/) is that converter.
    wire [3:0]   ew_m_axi_awid, ew_m_axi_arid, ew_m_axi_bid, ew_m_axi_rid;
    wire [30:0]  ew_m_axi_awaddr, ew_m_axi_araddr;
    wire [7:0]   ew_m_axi_awlen, ew_m_axi_arlen;
    wire [2:0]   ew_m_axi_awsize, ew_m_axi_arsize, ew_m_axi_awprot, ew_m_axi_arprot;
    wire [1:0]   ew_m_axi_awburst, ew_m_axi_arburst, ew_m_axi_bresp, ew_m_axi_rresp;
    wire [3:0]   ew_m_axi_awcache, ew_m_axi_arcache;
    wire         ew_m_axi_awlock, ew_m_axi_arlock;
    wire [511:0] ew_m_axi_wdata, ew_m_axi_rdata;
    wire [63:0]  ew_m_axi_wstrb;
    wire         ew_m_axi_wlast, ew_m_axi_wvalid, ew_m_axi_wready;
    wire         ew_m_axi_awvalid, ew_m_axi_awready;
    wire         ew_m_axi_bvalid, ew_m_axi_bready;
    wire         ew_m_axi_arvalid, ew_m_axi_arready;
    wire         ew_m_axi_rvalid, ew_m_axi_rlast, ew_m_axi_rready;
    // Adapter <-> aperture engine port
    wire         ew_eng_req_valid, ew_eng_req_ready, ew_eng_req_write;
    wire [31:0]  ew_eng_req_addr;
    wire [15:0]  ew_eng_req_wdata;
    wire         ew_eng_rsp_valid, ew_eng_rsp_ready, ew_eng_rsp_error;
    wire [15:0]  ew_eng_rsp_rdata;
    wire         ew_bridge_busy;
    wire         ew_page_error;
    wire [7:0]   ew_page_error_code;

    // EW page job-active (exported by rk_ew_axi). Intended for the aperture's
    // page_busy; see build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md section 4.
    wire ew_page_busy;

    // ---- page 3: RKEW EW/FP16 control page (Image B wiring, preserved) ---
    // Source: fpga/ypcb_image_b_top.sv:443-477. `rk_ew_axi` drives an AXI4
    // master with bursts; in this image it is the page's register/status front
    // end and its memory traffic would have to be served by the EW sparse
    // aperture. There is NO adapter between them in Image B either: the AXI4
    // master is tied off there (ypcb_image_b_top.sv:459-476) and the aperture's
    // engine port is tied off there (ypcb_image_b_top.sv:500-504).
    //
    // UPDATED 2026-11-12: that tie-off pair is REPLACED in this top. `rk_ew_axi`'s
    // `m_axi_*` master now drives `rk_ew_axi_bridge`, which converts to the
    // aperture's serialized engine port, and the aperture's `page_busy` is driven
    // by the page's real job state via the `busy` output added to rk_ew_axi.
    // So the EW-FP16/FDIV memory path is physically CONNECTED here.
    // Still unproven: no EW job has been executed end-to-end through this image.
    // See build/unified-image/EW_ENGINE_FIXES_20261112.md.
    rk_ew_axi #(.TIMEOUT_CYCLES(TIMEOUT_CYCLES), .MAX_TASKS(4095)) ew_page (
        .clk(clk), .rst_n(reset_n), .memory_ready(ew_aperture_memory_ready),
        // Page-relative control address (see the page-instance banner above).
        .s_axil_awaddr({20'd0, write_addr_q[11:0]}), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_EW]), .s_axil_awready(page_awready[PG_EW]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_EW]), .s_axil_wready(page_wready[PG_EW]),
        .s_axil_bresp(page_bresp[PG_EW*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_EW]),
        .s_axil_bready(page_bready[PG_EW]),
        // Page-relative control address (see the page-instance banner above).
        .s_axil_araddr({20'd0, read_addr_q[11:0]}), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_EW]), .s_axil_arready(page_arready[PG_EW]),
        .s_axil_rdata(page_rdata[PG_EW*32+:32]),
        .s_axil_rresp(page_rresp[PG_EW*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_EW]),
        .s_axil_rready(page_rready[PG_EW]),
        .irq(page_irq[PG_EW]),
        .busy(ew_page_busy),
        .completed_tasks(ew_completed_tasks),
        .error(ew_page_error), .error_code(ew_page_error_code),
        // UPDATED 2026-11-12 (this comment used to say the AXI4 master was
        // unused and tied off). It is NO LONGER tied off: every m_axi_* channel
        // below is a real net driven into `rk_ew_axi_bridge`, which converts the
        // burst master to the aperture's serialized 16-bit engine port. The
        // `/* verilator lint_off PINCONNECTEMPTY */` markers are likewise stale
        // (kept harmlessly; there are no empty pins on this instance now).
        // The old note said a future image "must add the AXI -> 64-byte-line
        // adapter and revisit this tie-off" -- that adapter IS
        // rtl/rk_ew_axi_bridge.sv and this is that revisit.
        /* verilator lint_off PINCONNECTEMPTY */
        .m_axi_awid(ew_m_axi_awid), .m_axi_awaddr(ew_m_axi_awaddr), .m_axi_awlen(ew_m_axi_awlen), .m_axi_awsize(ew_m_axi_awsize),
        .m_axi_awburst(ew_m_axi_awburst), .m_axi_awlock(ew_m_axi_awlock), .m_axi_awcache(ew_m_axi_awcache), .m_axi_awprot(ew_m_axi_awprot),
        .m_axi_awqos(), .m_axi_awvalid(ew_m_axi_awvalid), .m_axi_awready(ew_m_axi_awready),
        .m_axi_wdata(ew_m_axi_wdata), .m_axi_wstrb(ew_m_axi_wstrb), .m_axi_wlast(ew_m_axi_wlast), .m_axi_wvalid(ew_m_axi_wvalid),
        .m_axi_wready(ew_m_axi_wready),
        .m_axi_bid(ew_m_axi_bid), .m_axi_bresp(ew_m_axi_bresp), .m_axi_bvalid(ew_m_axi_bvalid),
        .m_axi_bready(ew_m_axi_bready),
        .m_axi_arid(ew_m_axi_arid), .m_axi_araddr(ew_m_axi_araddr), .m_axi_arlen(ew_m_axi_arlen), .m_axi_arsize(ew_m_axi_arsize),
        .m_axi_arburst(ew_m_axi_arburst), .m_axi_arlock(ew_m_axi_arlock), .m_axi_arcache(ew_m_axi_arcache), .m_axi_arprot(ew_m_axi_arprot),
        .m_axi_arqos(ew_m_axi_arqos), .m_axi_arvalid(ew_m_axi_arvalid), .m_axi_arready(ew_m_axi_arready),
        .m_axi_rid(ew_m_axi_rid), .m_axi_rdata(ew_m_axi_rdata), .m_axi_rresp(ew_m_axi_rresp),
        .m_axi_rlast(ew_m_axi_rlast), .m_axi_rvalid(ew_m_axi_rvalid), .m_axi_rready(ew_m_axi_rready)
        /* verilator lint_on PINCONNECTEMPTY */
    );
    assign page_error[PG_EW] = ew_page_error;
    assign page_error_code[PG_EW*8+:8] = ew_page_error_code;
    // rk_ew_axi DOES export busy (rtl/rk_ew_axi.sv:34) and the instance above
    // connects it to `ew_page_busy`, which drives the EW aperture's `page_busy`
    // ownership input -- that is what keeps host staging off the banks during a
    // running EW job. It is deliberately NOT added to `any_engine_busy` here:
    // doing so would gate `host_memory_enable` (and therefore the host bridge's
    // window access) for the whole duration of every EW job, which is a
    // transport-availability change that the mailbox bench has not characterised.
    // The EW page has no separate `done` output; its held result IRQ signals
    // completion. Its existing engine error/code are forwarded separately so
    // RKOP does not mistake a failed page result for success.
    assign page_busy[PG_EW] = 1'b0;

    // ---- page 4: RKEW EW sparse aperture (six banks, 100 KiB) ------------
    // This is a separate decoded aperture at 0x1000_0000, NOT a low-window
    // master. Host staging uses its absolute-address AXI slave on this page bus;
    // the serialized engine port is attached through `ew_bridge` above.
    // ---- EW AXI4 -> aperture adapter (the previously missing converter) ----
    rk_ew_axi_bridge ew_bridge (
        .clk(clk), .rst_n(reset_n),
        .s_axi_awid(ew_m_axi_awid), .s_axi_awaddr(ew_m_axi_awaddr),
        .s_axi_awlen(ew_m_axi_awlen), .s_axi_awsize(ew_m_axi_awsize),
        .s_axi_awburst(ew_m_axi_awburst), .s_axi_awlock(ew_m_axi_awlock),
        .s_axi_awcache(ew_m_axi_awcache), .s_axi_awprot(ew_m_axi_awprot),
        .s_axi_awqos(4'd0), .s_axi_awvalid(ew_m_axi_awvalid),
        .s_axi_awready(ew_m_axi_awready),
        .s_axi_wdata(ew_m_axi_wdata), .s_axi_wstrb(ew_m_axi_wstrb),
        .s_axi_wlast(ew_m_axi_wlast), .s_axi_wvalid(ew_m_axi_wvalid),
        .s_axi_wready(ew_m_axi_wready),
        .s_axi_bid(ew_m_axi_bid), .s_axi_bresp(ew_m_axi_bresp),
        .s_axi_bvalid(ew_m_axi_bvalid), .s_axi_bready(ew_m_axi_bready),
        .s_axi_arid(ew_m_axi_arid), .s_axi_araddr(ew_m_axi_araddr),
        .s_axi_arlen(ew_m_axi_arlen), .s_axi_arsize(ew_m_axi_arsize),
        .s_axi_arburst(ew_m_axi_arburst), .s_axi_arlock(ew_m_axi_arlock),
        .s_axi_arcache(ew_m_axi_arcache), .s_axi_arprot(ew_m_axi_arprot),
        .s_axi_arqos(4'd0), .s_axi_arvalid(ew_m_axi_arvalid),
        .s_axi_arready(ew_m_axi_arready),
        .s_axi_rid(ew_m_axi_rid), .s_axi_rdata(ew_m_axi_rdata),
        .s_axi_rresp(ew_m_axi_rresp), .s_axi_rlast(ew_m_axi_rlast),
        .s_axi_rvalid(ew_m_axi_rvalid), .s_axi_rready(ew_m_axi_rready),
        .engine_req_valid(ew_eng_req_valid), .engine_req_ready(ew_eng_req_ready),
        .engine_req_write(ew_eng_req_write), .engine_req_addr(ew_eng_req_addr),
        .engine_req_wdata(ew_eng_req_wdata),
        .engine_rsp_valid(ew_eng_rsp_valid), .engine_rsp_ready(ew_eng_rsp_ready),
        .engine_rsp_rdata(ew_eng_rsp_rdata), .engine_rsp_error(ew_eng_rsp_error),
        .busy(ew_bridge_busy)
    );

    rk_ew_aperture ew_aperture_page (
        .clk(clk), .rst_n(reset_n),
        // OWNERSHIP: `page_busy` means "the EW page owns the banks, refuse host
        // staging"; `busy` means "the aperture itself is mid-transaction". They
        // are DIFFERENT ports and must be different nets: wiring the aperture's
        // own `busy` back into its `page_busy` input would be a combination
        // loop (busy = ... || page_busy) and would permanently lock staging.
        // OWNERSHIP comes from the EW page's real job state (rk_ew_axi's
        // new `busy` output). This is the two-way handshake the proven ew-int
        // page uses: page busy -> aperture page_busy (refuse host staging while
        // the engine owns the banks), aperture memory_ready -> page memory_ready.
        .page_busy(ew_page_busy),
        .memory_ready(ew_aperture_memory_ready),
        .s_axil_awaddr(write_addr_q), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_EW_APERTURE]),
        .s_axil_awready(page_awready[PG_EW_APERTURE]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_EW_APERTURE]),
        .s_axil_wready(page_wready[PG_EW_APERTURE]),
        .s_axil_bresp(page_bresp[PG_EW_APERTURE*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_EW_APERTURE]),
        .s_axil_bready(page_bready[PG_EW_APERTURE]),
        .s_axil_araddr(read_addr_q), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_EW_APERTURE]),
        .s_axil_arready(page_arready[PG_EW_APERTURE]),
        .s_axil_rdata(page_rdata[PG_EW_APERTURE*32+:32]),
        .s_axil_rresp(page_rresp[PG_EW_APERTURE*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_EW_APERTURE]),
        .s_axil_rready(page_rready[PG_EW_APERTURE]),
        .engine_req_valid(ew_eng_req_valid), .engine_req_ready(ew_eng_req_ready),
        .engine_req_write(ew_eng_req_write), .engine_req_addr(ew_eng_req_addr),
        .engine_req_wdata(ew_eng_req_wdata),
        .engine_rsp_valid(ew_eng_rsp_valid), .engine_rsp_ready(ew_eng_rsp_ready),
        .engine_rsp_rdata(ew_eng_rsp_rdata), .engine_rsp_error(ew_eng_rsp_error),
        .busy(page_busy[PG_EW_APERTURE]), .irq(page_irq[PG_EW_APERTURE])
    );

    // ---- page 5: RKEI ew-int control page (Image B wiring, preserved) ----
    // Source: fpga/ypcb_image_b_top.sv:514-541. Page-form integration proven at
    // page level in tests/tb_ew_int_page.sv (15/15 both-sim replay). Page-
    // relative control address (see the page-instance banner above).
    rk_ew_int_page_axi ew_int_page (
        .clk(clk), .rst_n(reset_n),
        .memory_ready(ew_int_page_mem_ready),
        .page_cancel(1'b0),
        .s_axil_awaddr({4'd0, write_addr_q[11:0]}), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_EWINT]), .s_axil_awready(page_awready[PG_EWINT]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_EWINT]), .s_axil_wready(page_wready[PG_EWINT]),
        .s_axil_bresp(page_bresp[PG_EWINT*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_EWINT]),
        .s_axil_bready(page_bready[PG_EWINT]),
        .s_axil_araddr({4'd0, read_addr_q[11:0]}), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_EWINT]), .s_axil_arready(page_arready[PG_EWINT]),
        .s_axil_rdata(page_rdata[PG_EWINT*32+:32]),
        .s_axil_rresp(page_rresp[PG_EWINT*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_EWINT]),
        .s_axil_rready(page_rready[PG_EWINT]),
        .mem_req_valid(ew_int_engine_req_valid),
        .mem_req_ready(ew_int_engine_req_ready),
        .mem_req_write(ew_int_engine_req_write),
        .mem_req_addr(ew_int_engine_req_addr),
        .mem_req_wdata(ew_int_engine_req_wdata),
        .mem_rsp_valid(ew_int_engine_rsp_valid),
        .mem_rsp_ready(ew_int_engine_rsp_ready),
        .mem_rsp_rdata(ew_int_engine_rsp_rdata),
        .mem_rsp_error(ew_int_engine_rsp_error),
        .page_busy(ew_int_page_busy),
        // Unlike Image B, the completion/error lanes are OBSERVED here (the
        // page already exports them) instead of left dangling.
        .page_done(page_done[PG_EWINT]),
        .page_error(page_error[PG_EWINT]),
        .page_error_code(page_error_code[PG_EWINT*8+:8]),
        .irq(page_irq[PG_EWINT]),
        .completed_tasks(ew_int_completed_tasks)
    );
    assign page_busy[PG_EWINT] = ew_int_page_busy;

    // ---- page 6: RKEI ew-int sparse aperture (four banks, 16 KiB) --------
    // Source: fpga/ypcb_image_b_top.sv:560-585. Decision 4: separate decoded
    // aperture at 0x1100_0000, not a low-window master.
    rk_ew_int_aperture ew_int_aperture_page (
        .clk(clk), .rst_n(reset_n),
        .page_busy(ew_int_page_busy),
        .memory_ready(ew_int_page_mem_ready),
        .s_axil_awaddr(write_addr_q), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(page_awvalid[PG_EWINT_APERTURE]),
        .s_axil_awready(page_awready[PG_EWINT_APERTURE]),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(page_wvalid[PG_EWINT_APERTURE]),
        .s_axil_wready(page_wready[PG_EWINT_APERTURE]),
        .s_axil_bresp(page_bresp[PG_EWINT_APERTURE*2+:2]),
        .s_axil_bvalid(page_bvalid[PG_EWINT_APERTURE]),
        .s_axil_bready(page_bready[PG_EWINT_APERTURE]),
        .s_axil_araddr(read_addr_q), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(page_arvalid[PG_EWINT_APERTURE]),
        .s_axil_arready(page_arready[PG_EWINT_APERTURE]),
        .s_axil_rdata(page_rdata[PG_EWINT_APERTURE*32+:32]),
        .s_axil_rresp(page_rresp[PG_EWINT_APERTURE*2+:2]),
        .s_axil_rvalid(page_rvalid[PG_EWINT_APERTURE]),
        .s_axil_rready(page_rready[PG_EWINT_APERTURE]),
        .engine_req_valid(ew_int_engine_req_valid),
        .engine_req_ready(ew_int_engine_req_ready),
        .engine_req_write(ew_int_engine_req_write),
        .engine_req_addr(ew_int_engine_req_addr),
        .engine_req_wdata(ew_int_engine_req_wdata),
        .engine_rsp_valid(ew_int_engine_rsp_valid),
        .engine_rsp_ready(ew_int_engine_rsp_ready),
        .engine_rsp_rdata(ew_int_engine_rsp_rdata),
        .engine_rsp_error(ew_int_engine_rsp_error),
        .busy(page_busy[PG_EWINT_APERTURE]), .irq(page_irq[PG_EWINT_APERTURE])
    );

    // ---- page status lanes that the engines do not export ---------------
    // Tie each absent lane exactly once. Conv and ew-int export done/error/code;
    // GEMM and EW use held IRQ for completion; EW and the selected pool child
    // now also forward their existing error/code. Only the apertures lack
    // dispatcher result-error lanes.
    for (genvar pg = 0; pg < NPAGES; pg = pg + 1) begin : page_status_tieoff
        if (PAGE_NO_DONE_LANES[pg]) begin : g_done_tie
            assign page_done[pg] = 1'b0;
        end
        if (PAGE_NO_ERROR_LANES[pg]) begin : g_error_tie
            assign page_error[pg] = 1'b0;
            assign page_error_code[pg*8+:8] = 8'd0;
        end
    end

    // The conv runtime page exports `page_done`/`page_error`/`page_error_code`
    // but has NO irq output (unlike the CMAC/EW/aperture pages), so its irq lane
    // is the one bit of `page_irq` with no engine driver. It is driven from the
    // page's own done/error observation so the LED aggregate stays honest and
    // the array bit is not left floating.
    assign page_irq[PG_CONV] = page_done[PG_CONV] | page_error[PG_CONV];

    // ---- unmapped addresses: explicit SLVERR, never a silent alias --------
    // Copied from fpga/ypcb_merged_top.sv:455-476.
    wire err_awvalid = dispatch_awvalid && (write_target_q == T_UNMAPPED);
    wire err_wvalid = dispatch_wvalid && (write_target_q == T_UNMAPPED);
    wire err_arvalid = dispatch_arvalid && (read_target_q == T_UNMAPPED);
    wire err_awready, err_wready, err_bvalid, err_arready, err_rvalid;
    wire [1:0] err_bresp, err_rresp;
    wire [31:0] err_rdata;

    rk_axil_error_slave error_page (
        .clk(clk), .rst_n(reset_n),
        .s_axil_awaddr(write_addr_q), .s_axil_awprot(write_prot_q),
        .s_axil_awvalid(err_awvalid), .s_axil_awready(err_awready),
        .s_axil_wdata(write_data_q), .s_axil_wstrb(write_strb_q),
        .s_axil_wvalid(err_wvalid), .s_axil_wready(err_wready),
        .s_axil_bresp(err_bresp), .s_axil_bvalid(err_bvalid),
        .s_axil_bready(s_axil_bready && (write_state_q == W_RESPONSE) && (write_target_q == T_UNMAPPED)),
        .s_axil_araddr(read_addr_q), .s_axil_arprot(read_prot_q),
        .s_axil_arvalid(err_arvalid), .s_axil_arready(err_arready),
        .s_axil_rdata(err_rdata), .s_axil_rresp(err_rresp),
        .s_axil_rvalid(err_rvalid),
        .s_axil_rready(vh_rready && (read_state_q == R_RESPONSE) && (read_target_q == T_UNMAPPED))
    );

    // ---- dispatch response mux -------------------------------------------
    wire dispatch_awready = (write_target_q == T_DISPATCH) ? disp_awready :
                            (write_target_q == T_MEMORY) ? mem_awready :
                            (write_target_q == T_UNMAPPED) ? err_awready : page_awready_sel;
    wire dispatch_wready = (write_target_q == T_DISPATCH) ? disp_wready :
                           (write_target_q == T_MEMORY) ? mem_wready :
                           (write_target_q == T_UNMAPPED) ? err_wready : page_wready_sel;
    wire dispatch_bvalid = (write_target_q == T_DISPATCH) ? disp_bvalid :
                           (write_target_q == T_MEMORY) ? mem_bvalid :
                           (write_target_q == T_UNMAPPED) ? err_bvalid : page_bvalid_sel;
    wire [1:0] dispatch_bresp = (write_target_q == T_DISPATCH) ? disp_bresp :
                                 (write_target_q == T_MEMORY) ? mem_bresp :
                                 (write_target_q == T_UNMAPPED) ? err_bresp : page_bresp_sel;
    wire dispatch_arready = (read_target_q == T_DISPATCH) ? disp_arready :
                            (read_target_q == T_MEMORY) ? mem_arready :
                            (read_target_q == T_UNMAPPED) ? err_arready : page_arready_sel;
    wire dispatch_rvalid = (read_target_q == T_DISPATCH) ? disp_rvalid :
                           (read_target_q == T_MEMORY) ? mem_rvalid :
                           (read_target_q == T_UNMAPPED) ? err_rvalid : page_rvalid_sel;
    wire [31:0] dispatch_rdata = (read_target_q == T_DISPATCH) ? disp_rdata :
                                 (read_target_q == T_MEMORY) ? mem_rdata :
                                 (read_target_q == T_UNMAPPED) ? err_rdata : page_rdata_sel;
    wire [1:0] dispatch_rresp = (read_target_q == T_DISPATCH) ? disp_rresp :
                                (read_target_q == T_MEMORY) ? mem_rresp :
                                (read_target_q == T_UNMAPPED) ? err_rresp : page_rresp_sel;

    wire dispatch_aw_handshake = dispatch_awvalid && dispatch_awready;
    wire dispatch_w_handshake = dispatch_wvalid && dispatch_wready;
    wire dispatch_ar_handshake = dispatch_arvalid && dispatch_arready;

    // The FSM's responses become the vh_* bus (the arbiter routes them back to
    // whichever master was granted).
    assign vh_bvalid = reset_n && dispatch_bvalid;
    assign vh_bresp  = dispatch_bresp;
    assign vh_rvalid = reset_n && dispatch_rvalid;
    assign vh_rdata  = dispatch_rdata;
    assign vh_rresp  = dispatch_rresp;

    // ---- transaction sequencers ------------------------------------------
    // Copied from fpga/ypcb_merged_top.sv:506-588 (proven; do not reorder).
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            write_state_q <= W_COLLECT;
            read_state_q <= R_COLLECT;
            aw_captured_q <= 1'b0;
            w_captured_q <= 1'b0;
            aw_sent_q <= 1'b0;
            w_sent_q <= 1'b0;
            ar_captured_q <= 1'b0;
            ar_sent_q <= 1'b0;
            write_addr_q <= 32'd0;
            write_data_q <= 32'd0;
            write_strb_q <= 4'd0;
            write_prot_q <= 3'd0;
            write_target_q <= T_NONE;
            read_addr_q <= 32'd0;
            read_prot_q <= 3'd0;
            read_target_q <= T_NONE;
        end else begin
            case (write_state_q)
                W_COLLECT: begin
                    if (aw_accept) begin
                        write_addr_q <= vh_awaddr;
                        write_prot_q <= vh_awprot;
                        write_target_q <= decode(vh_awaddr, PAGE_MASK);
                        aw_captured_q <= 1'b1;
                    end
                    if (w_accept) begin
                        write_data_q <= vh_wdata;
                        write_strb_q <= vh_wstrb;
                        w_captured_q <= 1'b1;
                    end
                    if ((aw_captured_q || aw_accept) && (w_captured_q || w_accept)) begin
                        write_state_q <= W_DISPATCH;
                        aw_sent_q <= 1'b0;
                        w_sent_q <= 1'b0;
                    end
                end
                W_DISPATCH: begin
                    if (dispatch_aw_handshake) aw_sent_q <= 1'b1;
                    if (dispatch_w_handshake) w_sent_q <= 1'b1;
                    if ((aw_sent_q || dispatch_aw_handshake) &&
                        (w_sent_q || dispatch_w_handshake))
                        write_state_q <= W_RESPONSE;
                end
                W_RESPONSE: begin
                    if (vh_bvalid && vh_bready) begin
                        write_state_q <= W_COLLECT;
                        aw_captured_q <= 1'b0;
                        w_captured_q <= 1'b0;
                    end
                end
                default: write_state_q <= W_COLLECT;
            endcase

            case (read_state_q)
                R_COLLECT: begin
                    if (ar_accept) begin
                        read_addr_q <= vh_araddr;
                        read_prot_q <= vh_arprot;
                        read_target_q <= decode(vh_araddr, PAGE_MASK);
                        ar_captured_q <= 1'b1;
                        ar_sent_q <= 1'b0;
                        read_state_q <= R_DISPATCH;
                    end
                end
                R_DISPATCH: begin
                    if (dispatch_ar_handshake) begin
                        ar_sent_q <= 1'b1;
                        read_state_q <= R_RESPONSE;
                    end
                end
                R_RESPONSE: begin
                    if (vh_rvalid && vh_rready) begin
                        read_state_q <= R_COLLECT;
                        ar_captured_q <= 1'b0;
                    end
                end
                default: read_state_q <= R_COLLECT;
            endcase
        end
    end

    // ---- status and LEDs --------------------------------------------------
    // LED0 = conv family, LED1 = any other engine/aperture family or fault,
    // LED2 = heartbeat. The aggregate error line is observed too, so a faulted
    // engine shows on LED1 instead of only in the host-visible status registers.
    wire conv_irq = page_irq[PG_CONV];
    // The op-dispatch page's result/fault lines participate in the same
    // aggregate as the engines: a dispatched job that fails must be visible on
    // the board's LEDs and in the host-visible status, not silently dropped.
    wire disp_fault = disp_error | disp_busy;
    // The dispatch page's result/fault fields are readable by the host through
    // RKOP's own registers (RES_CODE / RES_ENG / ENG_CODE / RES_TAG / RES_TASKS).
    // They are also folded into the LED fault aggregate above, so a failed
    // dispatched job cannot be invisible.
    // FINDING 7 evidence lane: the sequencer's COMMAND=2 pre-step was refused
    // because the page had no result to acknowledge. Normal on a fresh page and
    // normal for pages with no result slot; a page that refuses EVERY
    // acknowledge while running jobs would mean the re-arm path is broken, so
    // the signal is consumed rather than left dangling (UNUSEDSIGNAL).
    wire disp_ack_refused = seq_ack_refused;

    wire [31:0] disp_status_observe = {disp_error_code, disp_engine_code,
                                       disp_result_engine, 8'd0,
                                       disp_result_tag[7:0]};
    wire [32:0] disp_status_ext = {disp_ack_refused, disp_status_observe};


    wire disp_result_tasks_used = |disp_result_tasks;
    wire disp_completion_used = disp_done | disp_result_tasks_used | (|disp_status_ext);
    // The sequencer must return to idle after issuing its launch writes.
    wire disp_seq_stuck = !seq_desc_ready;
    wire other_irq = page_irq[PG_GEMM] | page_irq[PG_BAND] | page_irq[PG_EW] |
                     page_irq[PG_EW_APERTURE] | page_irq[PG_EWINT] |
                     page_irq[PG_EWINT_APERTURE] | disp_irq;
    // `page_error_code` is the per-page sticky fault code (conv page and ew-int
    // page export it). It is OR-reduced into the same aggregate so a fault with
    // a non-zero code but a momentarily-clear `page_error` still shows on LED1 --
    // and so the signal has a real consumer instead of dangling.
    // FINDING 3 (2026-11-13): the sequencer's own failure output was connected
    // and never read, so a launch whose registers a page REFUSED looked exactly
    // like a launched-but-stalled job -- both surfaced as the dispatcher's
    // JOB_TIMEOUT (0x08). Fold it into the sticky fault aggregate.
    wire seq_launch_failed = seq_error && (|seq_error_code);
    wire any_engine_error = (|page_error) | (|page_error_code) | seq_launch_failed;
    // `disp_ack_refused` is deliberately NOT an error: refusing an acknowledge
    // on an idle page is correct page behaviour. It is folded into the
    // status-observe vector below so it has a real reader.


    // Async-assert reset of the SAME edge/signal as every other flop in this
    // file, so the top does not itself mix synchronous and asynchronous uses of
    // `reset_n` (which is what the SYNCASYNCNET lint check reports).
    logic [25:0] heartbeat;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) heartbeat <= 26'd0;
        else heartbeat <= heartbeat + 1'b1;
    end

    assign led_3bits_tri_o = {heartbeat[25],
                              other_irq | any_engine_error | disp_fault | fault,
                              conv_irq | fault}
                             ^ {3{LED_ACTIVE_LOW}};

    // ---- elaboration self-check: address decode probes (simulation only) ---
    // Compiled only with `-DUNIFIED_TOP_PROBES`. Walks a probe table over the
    // unified map and calls the SAME `decode()` function the AXI front end uses,
    // so the report's map table is machine-checked against the RTL that
    // implements it rather than transcribed by hand. Elaboration/simulation
    // only: no hardware and no synthesis cost (`ifdef` off there).
`ifdef UNIFIED_TOP_PROBES
    initial begin
        localparam int unsigned NF_PROBES = 28;
        int unsigned errors;
        logic [3:0] got;
        // (address, expected target); expected values are the localparams, so a
        // decode change that disagrees with the documented map fails here.
        logic [31:0] probes [0:NF_PROBES-1];
        logic [3:0] expects [0:NF_PROBES-1];
        errors = 0;
        // memory window (2), conv (2), GEMM (2), EW page (2), ew-int page (2),
        // pooling band (4: two in each 64 KiB slice), EW banks (4: A + command),
        // ew-int banks (2), ew-int holes (2) = 24 probes.
        probes[0] = 32'h0000_0000;   expects[0] = T_MEMORY;
        probes[1] = 32'h0000_FFFE;   expects[1] = T_MEMORY;
        probes[2] = 32'h0001_0000;   expects[2] = T_RKCV;
        probes[3] = 32'h0001_0FFC;   expects[3] = T_RKCV;
        probes[4] = 32'h0001_1000;   expects[4] = T_RKCM;
        probes[5] = 32'h0001_1FFC;   expects[5] = T_RKCM;
        probes[6] = 32'h0002_3000;   expects[6] = T_RKEW;
        probes[7] = 32'h0002_3FFC;   expects[7] = T_RKEW;
        probes[8] = 32'h0002_4000;   expects[8] = T_EWINT;
        probes[9] = 32'h0002_4FFC;   expects[9] = T_EWINT;
        probes[10] = 32'h0004_0000;  expects[10] = T_RKPP_BAND;
        probes[11] = 32'h0004_FFFC;  expects[11] = T_RKPP_BAND;
        probes[12] = 32'h0005_0000;  expects[12] = T_RKPP_BAND;
        probes[13] = 32'h0005_2FFC;  expects[13] = T_RKPP_BAND;
        probes[14] = 32'h1000_1000;  expects[14] = T_EW_APERTURE;
        probes[15] = 32'h1000_1FFC;  expects[15] = T_EW_APERTURE;
        probes[16] = 32'h100E_0000;  expects[16] = T_EW_APERTURE;
        probes[17] = 32'h100E_FFFC;  expects[17] = T_EW_APERTURE;
        probes[18] = 32'h1100_1000;  expects[18] = T_EWINT_APERTURE;
        probes[19] = 32'h1100_4FFC;  expects[19] = T_EWINT_APERTURE;
        probes[20] = 32'h1100_0000;  expects[20] = T_UNMAPPED;
        probes[21] = 32'h1100_5FFC;  expects[21] = T_UNMAPPED;
        probes[22] = 32'h1000_2000;  expects[22] = T_UNMAPPED;   // EW aperture hole
        probes[23] = 32'h1002_1000;  expects[23] = T_UNMAPPED;   // EW bank-B hole edge
        // OP-dispatch command page ("RKOP"): first/last word decode to it, and
        // the rest of the old Image-B band range stays an explicit hole.
        probes[24] = 32'h0002_0000;  expects[24] = T_DISPATCH;
        probes[25] = 32'h0002_0FFC;  expects[25] = T_DISPATCH;
        probes[26] = 32'h0002_1000;  expects[26] = T_UNMAPPED;
        probes[27] = 32'h0002_2FFC;  expects[27] = T_UNMAPPED;
        for (int unsigned idx = 0; idx < NF_PROBES; idx = idx + 1) begin
            got = decode(probes[idx], PAGE_MASK);
            if (got != expects[idx]) begin
                errors = errors + 1;
                $display("UNIFIED_TOP_PROBE_FAIL addr=0x%08x got=%0d expected=%0d",
                         probes[idx], got, expects[idx]);
            end
        end
        // Deliberate holes that must never alias.
        // CHANGED 2026-11-12: 0x0002_0000 is NO LONGER a hole -- it is the
        // OP-dispatch command page (RKOP), which this top's own address map had
        // reserved for exactly this. 0x0002_1000..0x0002_2FFF remains an
        // explicit hole and is still asserted below.
        if (decode(32'h0002_1000, PAGE_MASK) != T_UNMAPPED ||
            decode(32'h0002_2FFC, PAGE_MASK) != T_UNMAPPED)
            begin errors = errors + 1; $display("UNIFIED_TOP_PROBE_FAIL old-band remainder aliases"); end
        if (decode(32'h0002_0000, PAGE_MASK) != T_DISPATCH)
            begin errors = errors + 1; $display("UNIFIED_TOP_PROBE_FAIL dispatch page not decoded"); end
        if (decode(32'h0001_2000, PAGE_MASK) != T_UNMAPPED ||
            decode(32'h0005_3000, PAGE_MASK) != T_UNMAPPED ||
            decode(32'h000F_FFFC, PAGE_MASK) != T_UNMAPPED ||
            decode(32'h2000_0000, PAGE_MASK) != T_UNMAPPED ||
            decode(32'hFFFF_FFFC, PAGE_MASK) != T_UNMAPPED)
            begin errors = errors + 1; $display("UNIFIED_TOP_PROBE_FAIL an unmapped address decodes"); end
        if (errors == 0)
            $display("UNIFIED_TOP_PROBES PASS probes=%0d holes=7 PAGE_MASK=%b", NF_PROBES, PAGE_MASK);
        else
            $fatal(1, "UNIFIED_TOP_PROBES: %0d decode probe(s) disagree with the documented map",
                   errors);
        $finish;
    end
`endif

    // ---- optional page-presence inventory (simulation only) ---------------
    // `-DUNIFIED_TOP_INVENTORY` prints the page table this instance actually
    // elaborated: slot, mask bit, module identity, base and bytes. It is the
    // machine-checkable half of the report's inventory table and is not
    // compiled into a synthesis build (no SIMULATION define is used there).
`ifdef UNIFIED_TOP_INVENTORY
    initial begin
        $display("UNIFIED_TOP_INVENTORY page_bus_slots=%0d mask_bits=9", NPAGES);
        $display("  mask[0] memory            rk_bram                base=0x%08x bytes=%0d",
                 BRAM_BASE, BRAM_BYTES);
        $display("  mask[1] conv_runtime_page rk_conv_runtime_page_axi base=0x%08x bytes=4096",
                 CONV_PAGE_BASE);
        $display("  mask[2] gemm_page         rk_cmac_gemm_axi        base=0x%08x bytes=4096",
                 GEMM_PAGE_BASE);
        $display("  mask[3] pool_band_page     rk_ppu_pool_band_axi     base=0x%08x bytes=%0d",
                 POOL_BAND_BASE, POOL_BAND_BYTES);
        $display("  mask[4] ew_page            rk_ew_axi               base=0x%08x bytes=4096",
                 EW_PAGE_BASE);
        $display("  mask[5] ew_aperture_page   rk_ew_aperture          base=0x%08x bytes=%0d",
                 EW_APERTURE_BASE, APERTURE_BYTES);
        $display("  mask[6] ew_int_page         rk_ew_int_page_axi      base=0x%08x bytes=4096",
                 EWINT_PAGE_BASE);
        $display("  mask[7] ew_int_aperture_page rk_ew_int_aperture     base=0x%08x bytes=%0d",
                 EWINT_APERTURE_BASE, APERTURE_BYTES);
        $display("  mask[8] op_dispatch       rk_op_dispatch          base=0x%08x bytes=4096",
                 DISPATCH_BASE);
        $display("UNIFIED_TOP_INVENTORY PAGE_MASK=%b REQUIRED=%b RESERVED=%b",
                 PAGE_MASK, REQUIRED_PAGE_MASK, RESERVED_PAGE_MASK);
    end
`endif

    // ---- job-bus bindings (after all page instances) ----------------------
    assign eng_busy_bus[0]  = page_busy[PG_CONV];
    assign eng_done_bus[0]  = dispatch_seq_complete_q && page_done[PG_CONV];
    assign eng_error_bus[0] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd0) ||
        (dispatch_seq_complete_q && page_error[PG_CONV]);
    assign eng_error_code_bus[0*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd0) ?
        seq_error_code : page_error_code[PG_CONV*8 +: 8];
    // FINDING 6: the page's real count, not a constant.
    assign eng_completed_tasks_bus[0*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd0) ?
        32'd0 : conv_completed_tasks;

    assign eng_busy_bus[1]  = page_busy[PG_GEMM];
    // FIXED 2026-11-13: was `page_done[PG_GEMM]`, which is hard-tied to 1'b0
    // because GEMM has no standalone `done` port. Binding completion to a
    // TIED lane makes eng_done[1] the constant 0, so the dispatcher can never
    // observe completion and EVERY GEMM job ends in JOB_TIMEOUT (code 0x08) --
    // exactly the dead-stub class the per-family gates exist to catch, but here
    // in the DELIVERABLE image rather than a bench. The page's real completion
    // is its held `irq`; its terminal error/code are now real status lanes too.
    assign eng_done_bus[1]  = dispatch_seq_complete_q && page_irq[PG_GEMM];
    assign eng_error_bus[1] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd1) ||
        (dispatch_seq_complete_q && page_error[PG_GEMM]);
    assign eng_error_code_bus[1*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd1) ?
        seq_error_code : page_error_code[PG_GEMM*8 +: 8];
    // FINDING 6: the page's real count.
    assign eng_completed_tasks_bus[1*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd1) ?
        32'd0 : gemm_completed_tasks;

    // FINDING 4 (2026-11-13): `page_busy[PG_EW]` is tied to 1'b0 above, so this
    // lane was the CONSTANT 0 and rk_op_dispatch.sv:289 could never refuse a
    // second SUBMIT on the EW slot. The page's real job-active output is
    // `ew_page_busy` (rtl/rk_ew_axi.sv:34), which has exactly one driver -- the
    // page port. Reading it here adds no driver and changes no aggregate.
    assign eng_busy_bus[2]  = ew_page_busy;
    assign eng_done_bus[2]  = dispatch_seq_complete_q && page_irq[PG_EW];
    assign eng_error_bus[2] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd2) ||
        (dispatch_seq_complete_q && page_error[PG_EW]);
    assign eng_error_code_bus[2*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd2) ?
        seq_error_code : page_error_code[PG_EW*8 +: 8];
    // FINDING 6: the page's real count.
    assign eng_completed_tasks_bus[2*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd2) ?
        32'd0 : ew_completed_tasks;

    assign eng_busy_bus[3]  = page_busy[PG_EWINT];
    assign eng_done_bus[3]  = dispatch_seq_complete_q && page_done[PG_EWINT];
    assign eng_error_bus[3] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd3) ||
        (dispatch_seq_complete_q && page_error[PG_EWINT]);
    assign eng_error_code_bus[3*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd3) ?
        seq_error_code : page_error_code[PG_EWINT*8 +: 8];
    // FINDING 6: the page's real count.
    assign eng_completed_tasks_bus[3*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd3) ?
        32'd0 : ew_int_completed_tasks;

    assign eng_busy_bus[4]  = page_busy[PG_BAND];
    // FIXED 2026-11-13: was `page_done[PG_BAND]`, hard-tied to 1'b0 (PG_BAND is
    // in PAGE_NO_DONE_LANES; the band exports busy+irq only,
    // rtl/ppu/rk_ppu_pool_band_axi.sv:68-69,174). A tied completion lane means
    // eng_done[4] is the constant 0 and every pooling job times out with 0x08.
    // The band retains an aggregate IRQ for observers, but RKOP must consume
    // only the page selected by this launch's address. The selected child also
    // exports its sticky error/code and actual completed-task count.
    assign eng_done_bus[4]  = dispatch_seq_complete_q && pool_dispatch_irq;
    assign eng_error_bus[4] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd4) ||
        (dispatch_seq_complete_q && page_error[PG_BAND]);
    assign eng_error_code_bus[4*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd4) ?
        seq_error_code : page_error_code[PG_BAND*8 +: 8];
    assign eng_completed_tasks_bus[4*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd4) ?
        32'd0 : pool_dispatch_completed_tasks;

    // FINDING 4: FDIV shares the EW page, so the same real busy signal. The
    // aggregate `page_busy[PG_EW]` stays tied to 0 on purpose (see the note at
    // the EW page instance): gating host transport for every EW job is an
    // uncharacterised change, and it is not needed for this fix.
    assign eng_busy_bus[5]  = ew_page_busy;
    assign eng_done_bus[5]  = dispatch_seq_complete_q && page_irq[PG_EW];
    assign eng_error_bus[5] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd5) ||
        (dispatch_seq_complete_q && page_error[PG_EW]);
    assign eng_error_code_bus[5*8 +: 8] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd5) ?
        seq_error_code : page_error_code[PG_EW*8 +: 8];
    // FINDING 6: FDIV shares the EW page, so it reports the EW count.
    assign eng_completed_tasks_bus[5*32 +: 32] =
        (dispatch_seq_failed && dispatch_seq_slot_q == 4'd5) ?
        32'd0 : ew_completed_tasks;

endmodule
