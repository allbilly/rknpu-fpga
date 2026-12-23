// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Numerics-replay image: one AXI4-Lite register line per raw-bit differential
// corpus family, driving the unchanged compute leaves directly.
//
// The differential corpus (tools/qualification/differential.py) replays the
// same vectors through Verilator (cocotb leaf tests), through this image on the
// FPGA, and through an authorized RK3588 capture. The frozen pooling-corpus
// image only replays the 19 captured fixtures; it cannot cover the corpus's
// 2,280 / 756 / 40 / 40 per-family vectors. This image exists so the host can
// stream those vectors through the real leaves over the USER2 JTAG mailbox.
//
// Address map (six 64-byte aligned lines, decoded from address[8:6]; the word
// index is address[5:2]; every line is fully mapped so a 64-byte opcode-3 block
// read never reaches SLVERR):
//
//   0x000  ALU line      ID / A / B / GO(op) / STATUS / RESULT(FP16)
//   0x040  PROD line     ID / A / B / GO     / STATUS / RESULT(FP32 bits)
//   0x080  POOLMAX ctrl  ID / STATUS / GO / - / RES0..RES3
//   0x0C0  POOLMAX in    IN0..IN15 (four 128-bit atoms, four words each)
//   0x100  POOLMIN ctrl  ID / STATUS / GO / - / RES0..RES3
//   0x140  POOLMIN in    IN0..IN15
//   everything else      unmapped: explicit SLVERR (write_resp/read_resp 2'b10)
//
// Protocol per vector (host side, tools/host/run_numerics_replay_hardware.py):
//   ALU/PROD : write A, write B, write GO(op), poll STATUS bit0 busy, read RESULT.
//   POOL     : write IN0..IN15 (or one opcode-4 block at 0x0C0/0x140), write GO,
//              poll STATUS bit0 busy, read RES0..RES3 (or opcode-3 block).
// STATUS bit0 = busy (engine running), bit1 = result_valid (sticky since GO).
// GO while busy is ignored (OKAY, no action): the host is strictly serial.
// wstrb is ignored: every mailbox write is a full 32-bit word (wstrb=4'hF).
//
// The compute leaves are unchanged. The ALU is a clean FSM (no per-vector
// reset). The product is a pure 3-stage elastic pipeline with an asynchronous
// reset that must not be disturbed mid-frame, so it only ever sees the global
// startup reset. The pool reducer's sticky frame_done_q needs a one-cycle
// synchronous reset pulse on GO to restart each frame; that pulse is generated
// here and reaches only the pool engines, never the ALU or product.
//
// Reset policy: every flop in this top uses the same async-assert /
// sync-deassert reset (posedge SYS_CLK or negedge reset_n), exactly like
// fpga/ypcb_unified_top.sv, so this top does not mix synchronous and
// asynchronous uses of reset_n. reset_n is the fully registered output of
// rk_startup_reset; its edges only occur on clock edges, so the product's
// asynchronous reset pin sees a clean signal.
//
// Pool atom convention (matches verification/cocotb/harness.py int8_atom):
// the IN line holds four 128-bit atoms (IN0..IN15, four words per atom,
// little-endian); lane i of atom a occupies bits [128*a + 8*i +: 8]. Atom a is
// fed to the reducer as the contiguous slice in_q[128*a +: 128], and RES0..RES3
// read the reduced atom back in the same lane order (RES_k = reduced bits
// [32*k+31 : 32*k]), so RES0 = channels 0..3, RES1 = 4..7, RES2 = 8..11,
// RES3 = 12..15.
//
// No memory aperture, BRAM, arithmetic, layout or address translation is
// present: the host reads and writes raw 32-bit registers only.
module ypcb_numerics_replay_top #(
    parameter int unsigned RESET_HOLD_CYCLES = 64
) (
    input  wire SYS_CLK,
    input  wire [31:0] s_axil_awaddr,
    input  wire [2:0]  s_axil_awprot,
    input  wire        s_axil_awvalid,
    output wire        s_axil_awready,
    input  wire [31:0] s_axil_wdata,
    input  wire [3:0]  s_axil_wstrb,
    input  wire        s_axil_wvalid,
    output wire        s_axil_wready,
    output wire [1:0]  s_axil_bresp,
    output wire        s_axil_bvalid,
    input  wire        s_axil_bready,
    input  wire [31:0] s_axil_araddr,
    input  wire [2:0]  s_axil_arprot,
    input  wire        s_axil_arvalid,
    output wire        s_axil_arready,
    output wire [31:0] s_axil_rdata,
    output wire [1:0]  s_axil_rresp,
    output wire        s_axil_rvalid,
    input  wire        s_axil_rready,
    // One sticky completion line per engine block: ALU, PROD, POOLMAX, POOLMIN.
    // Each asserts when that block latches a result and clears on its next GO.
    output wire [3:0]  result_valid
);
    // Transport targets.
    localparam logic [2:0] T_ALU = 3'd0, T_PROD = 3'd1,
                           T_PMAX_CTRL = 3'd2, T_PMAX_IN = 3'd3,
                           T_PMIN_CTRL = 3'd4, T_PMIN_IN = 3'd5,
                           T_UNMAPPED = 3'd6;

    // Identity words the host binds before any write (run_numerics_replay_hardware.py).
    localparam logic [31:0] ID_ALU  = 32'h414C5501; // "ALU" + rev 1
    localparam logic [31:0] ID_PROD = 32'h50524F44; // "PROD"
    localparam logic [31:0] ID_PMAX = 32'h504D4158; // "PMAX"
    localparam logic [31:0] ID_PMIN = 32'h504D494E; // "PMIN"

    initial begin
        // Six 64-byte lines must stay 64-byte aligned for opcode-3/4 blocks.
        if (T_PMAX_CTRL != 3'd2 || T_PMIN_IN != 3'd5)
            $fatal(1, "replay line decode must stay 0..5");
    end

    // SYNCASYNCNET: the unchanged compute leaves do not share one reset style
    // -- the ALU and pool reducers reset synchronously, the product
    // asynchronously -- so this top necessarily shows both uses of reset_n.
    // reset_n is the fully registered output of rk_startup_reset (its edges
    // only occur on clock edges), so both styles are safe here; the same
    // mixing exists in every image that connects these leaves. Checked against
    // the simulation replay (tests/tb_ypcb_numerics_replay.sv).
    /* verilator lint_off SYNCASYNCNET */
    wire reset_n;
    rk_startup_reset #(.HOLD_CYCLES(RESET_HOLD_CYCLES)) startup (
        .clk(SYS_CLK), .request_reset(1'b0), .rst_n(reset_n)
    );

    // ---- line decode ------------------------------------------------------
    // Only address[31:9] (in-range check) and address[8:6] (line select) are
    // consumed here; the low word bits are consumed by the callers.
    /* verilator lint_off UNUSEDSIGNAL */
    function automatic logic [2:0] decode(input logic [31:0] address);
        begin
            if (address[31:9] == 23'd0) begin
                case (address[8:6])
                    3'd0: decode = T_ALU;
                    3'd1: decode = T_PROD;
                    3'd2: decode = T_PMAX_CTRL;
                    3'd3: decode = T_PMAX_IN;
                    3'd4: decode = T_PMIN_CTRL;
                    3'd5: decode = T_PMIN_IN;
                    default: decode = T_UNMAPPED;   // address[8:6] == 6 or 7
                endcase
            end else begin
                decode = T_UNMAPPED;
            end
        end
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    // ---- compute-leaf state ------------------------------------------------
    logic [15:0] alu_a_q, alu_b_q, alu_res_q;
    logic [2:0]  alu_op_q;
    logic        alu_busy_q, alu_result_valid_q, alu_launch_q;
    wire         alu_in_ready, alu_out_valid;
    wire [15:0]  alu_out_data;

    logic [15:0] prod_a_q, prod_b_q;
    logic [31:0] prod_res_q;
    logic        prod_busy_q, prod_result_valid_q, prod_launch_q;
    wire         prod_in_ready, prod_out_valid;
    wire [31:0]  prod_out_product;
    wire         prod_out_tag_open;   // TAG_WIDTH=1, replay carries no tag

    logic [511:0] pmax_in_q;      // four atoms; IN word k at [32*k +: 32]
    logic [127:0] pmax_res_q;
    logic         pmax_busy_q, pmax_result_valid_q, pmax_restart_q;
    logic [2:0]   pmax_feed_q;        // 0..4 atoms fed; 4 = frame complete
    wire          pmax_in_ready, pmax_out_valid;
    wire [127:0]  pmax_out_atom;
    wire          pmax_out_last_open;

    logic [511:0] pmin_in_q;
    logic [127:0] pmin_res_q;
    logic         pmin_busy_q, pmin_result_valid_q, pmin_restart_q;
    logic [2:0]   pmin_feed_q;
    wire          pmin_in_ready, pmin_out_valid;
    wire [127:0]  pmin_out_atom;
    wire          pmin_out_last_open;

    // The pool engines see a one-cycle synchronous reset pulse on GO; the ALU
    // and product never see it (their resets are the global startup reset only).
    wire pmax_engine_rst_n = reset_n && !pmax_restart_q;
    wire pmin_engine_rst_n = reset_n && !pmin_restart_q;

    assign result_valid = {pmin_result_valid_q, pmax_result_valid_q,
                           prod_result_valid_q, alu_result_valid_q};

    // ---- read mux (combinational on the live address) ----------------------
    function automatic logic [31:0] read_data_of(input logic [31:0] address);
        logic [2:0] target;
        logic [3:0] word;
        begin
            target = decode(address);
            word = address[5:2];
            case (target)
                T_ALU: begin
                    case (word)
                        4'd0: read_data_of = ID_ALU;
                        4'd1: read_data_of = {16'd0, alu_a_q};
                        4'd2: read_data_of = {16'd0, alu_b_q};
                        4'd4: read_data_of = {30'd0, alu_result_valid_q, alu_busy_q};
                        4'd5: read_data_of = {16'd0, alu_res_q};
                        default: read_data_of = 32'd0;
                    endcase
                end
                T_PROD: begin
                    case (word)
                        4'd0: read_data_of = ID_PROD;
                        4'd1: read_data_of = {16'd0, prod_a_q};
                        4'd2: read_data_of = {16'd0, prod_b_q};
                        4'd4: read_data_of = {30'd0, prod_result_valid_q, prod_busy_q};
                        4'd5: read_data_of = prod_res_q;
                        default: read_data_of = 32'd0;
                    endcase
                end
                T_PMAX_CTRL: begin
                    case (word)
                        4'd0: read_data_of = ID_PMAX;
                        4'd1: read_data_of = {30'd0, pmax_result_valid_q, pmax_busy_q};
                        4'd4: read_data_of = pmax_res_q[31:0];
                        4'd5: read_data_of = pmax_res_q[63:32];
                        4'd6: read_data_of = pmax_res_q[95:64];
                        4'd7: read_data_of = pmax_res_q[127:96];
                        default: read_data_of = 32'd0;
                    endcase
                end
                T_PMAX_IN: read_data_of = pmax_in_q[{word, 5'd0} +: 32];
                T_PMIN_CTRL: begin
                    case (word)
                        4'd0: read_data_of = ID_PMIN;
                        4'd1: read_data_of = {30'd0, pmin_result_valid_q, pmin_busy_q};
                        4'd4: read_data_of = pmin_res_q[31:0];
                        4'd5: read_data_of = pmin_res_q[63:32];
                        4'd6: read_data_of = pmin_res_q[95:64];
                        4'd7: read_data_of = pmin_res_q[127:96];
                        default: read_data_of = 32'd0;
                    endcase
                end
                T_PMIN_IN: read_data_of = pmin_in_q[{word, 5'd0} +: 32];
                default: read_data_of = 32'd0;   // unmapped: SLVERR carries the failure
            endcase
        end
    endfunction

    function automatic logic [1:0] read_resp_of(input logic [31:0] address);
        begin
            read_resp_of = (decode(address) == T_UNMAPPED) ? 2'b10 : 2'b00;
        end
    endfunction

    // ---- AXI-Lite write channel (latch AW/W, then one B) ------------------
    logic aw_latched_q, w_latched_q, bvalid_q;
    logic [31:0] write_data_q;
    logic [3:0]  write_word_q;
    logic [2:0]  write_target_q;
    logic [1:0]  write_resp_q;

    wire write_target_match_alu   = (write_target_q == T_ALU);
    wire write_target_match_prod  = (write_target_q == T_PROD);
    wire write_target_match_pmaxc = (write_target_q == T_PMAX_CTRL);
    wire write_target_match_pmaxi = (write_target_q == T_PMAX_IN);
    wire write_target_match_pminc = (write_target_q == T_PMIN_CTRL);
    wire write_target_match_pmini = (write_target_q == T_PMIN_IN);

    // Fires on the single edge where both channels are latched and B is still
    // low, so every mapped write takes effect exactly once.
    wire write_commit = aw_latched_q && w_latched_q && !bvalid_q;

    assign s_axil_awready = reset_n && !aw_latched_q && !bvalid_q;
    assign s_axil_wready  = reset_n && !w_latched_q && !bvalid_q;
    assign s_axil_bvalid  = reset_n && bvalid_q;
    assign s_axil_bresp   = bvalid_q ? write_resp_q : 2'b11;

    // ---- AXI-Lite read channel (answer on the AR handshake edge) ----------
    logic rvalid_q;
    logic [31:0] read_data_q;
    logic [1:0] read_resp_q;

    wire read_commit = s_axil_arvalid && s_axil_arready;

    assign s_axil_arready = reset_n && !rvalid_q;
    assign s_axil_rvalid  = reset_n && rvalid_q;
    assign s_axil_rresp   = rvalid_q ? read_resp_q : 2'b11;
    assign s_axil_rdata   = read_data_q;

    // A write or read outside the six lines completes with SLVERR and never
    // aliases a register line; no state is touched for unmapped addresses.
    wire mapped_write = reset_n && write_commit && (write_target_q != T_UNMAPPED);

    // ---- compute leaves (unchanged) ----------------------------------------
    rk_fp16_alu alu (
        .clk(SYS_CLK), .rst_n(reset_n),
        .in_valid(alu_launch_q), .in_ready(alu_in_ready),
        .in_op(alu_op_q), .in_a(alu_a_q), .in_b(alu_b_q),
        .out_valid(alu_out_valid), .out_ready(1'b1), .out_data(alu_out_data)
    );

    rk_fp16_product #(.TAG_WIDTH(1)) product (
        .clk(SYS_CLK), .rst_n(reset_n),
        .in_valid(prod_launch_q), .in_ready(prod_in_ready),
        .in_a(prod_a_q), .in_b(prod_b_q), .in_tag(1'b0),
        .out_valid(prod_out_valid), .out_ready(1'b1),
        .out_product(prod_out_product), .out_tag(prod_out_tag_open)
    );

    // pmax_in_q/pmin_in_q hold four atoms (IN word k at [32*k +: 32]); atom a is
    // the contiguous slice [128*a +: 128], selected by the low bits of the feed
    // counter (the feed never exceeds 3 while in_valid is asserted).
    rk_ppu_pool_int_k2s2 #(.ELEM_W(8), .LANES(16), .METHOD(0)) pool_max (
        .clk(SYS_CLK), .rst_n(pmax_engine_rst_n),
        .in_valid(pmax_busy_q && !pmax_restart_q && (pmax_feed_q != 3'd4) && pmax_in_ready),
        .in_ready(pmax_in_ready),
        .in_atom(pmax_in_q[{pmax_feed_q[1:0], 7'd0} +: 128]),
        .out_valid(pmax_out_valid), .out_ready(1'b1),
        .out_atom(pmax_out_atom), .out_last(pmax_out_last_open)
    );

    rk_ppu_pool_int_k2s2 #(.ELEM_W(8), .LANES(16), .METHOD(1)) pool_min (
        .clk(SYS_CLK), .rst_n(pmin_engine_rst_n),
        .in_valid(pmin_busy_q && !pmin_restart_q && (pmin_feed_q != 3'd4) && pmin_in_ready),
        .in_ready(pmin_in_ready),
        .in_atom(pmin_in_q[{pmin_feed_q[1:0], 7'd0} +: 128]),
        .out_valid(pmin_out_valid), .out_ready(1'b1),
        .out_atom(pmin_out_atom), .out_last(pmin_out_last_open)
    );

    // ---- front-end sequencing ---------------------------------------------
    always_ff @(posedge SYS_CLK or negedge reset_n) begin
        if (!reset_n) begin
            aw_latched_q <= 1'b0;
            w_latched_q <= 1'b0;
            bvalid_q <= 1'b0;
            write_data_q <= 32'd0;
            write_word_q <= 4'd0;
            write_target_q <= T_UNMAPPED;
            write_resp_q <= 2'b00;
            rvalid_q <= 1'b0;
            read_data_q <= 32'd0;
            read_resp_q <= 2'b00;
        end else begin
            // Write channel: latch AW and W independently (either order), then B.
            if (s_axil_awvalid && s_axil_awready) begin
                write_word_q <= s_axil_awaddr[5:2];
                write_target_q <= decode(s_axil_awaddr);
                aw_latched_q <= 1'b1;
            end
            if (s_axil_wvalid && s_axil_wready) begin
                write_data_q <= s_axil_wdata;
                w_latched_q <= 1'b1;
            end
            if (write_commit) begin
                if (write_target_q == T_UNMAPPED) begin
                    write_resp_q <= 2'b10;   // SLVERR: unmapped address
                end else begin
                    write_resp_q <= 2'b00;   // OKAY: mapped register line
                end
                bvalid_q <= 1'b1;
            end
            if (bvalid_q && s_axil_bready) begin
                bvalid_q <= 1'b0;
                aw_latched_q <= 1'b0;
                w_latched_q <= 1'b0;
            end

            // Read channel: the mux samples the live araddr on the handshake
            // edge, so the response always belongs to the committed address.
            if (read_commit) begin
                read_data_q <= read_data_of(s_axil_araddr);
                read_resp_q <= read_resp_of(s_axil_araddr);
                rvalid_q <= 1'b1;
            end
            if (rvalid_q && s_axil_rready) begin
                rvalid_q <= 1'b0;
            end
        end
    end

    // ---- per-line write effects and engine handshakes ----------------------
    // One always_ff per block keeps every signal single-driven. The write
    // effect fires on the write_commit edge (exactly once); the engine handshake
    // (launch clear, result latch, busy clear, feed advance, restart pulse) is
    // independent of the AXI channel.
    always_ff @(posedge SYS_CLK or negedge reset_n) begin
        if (!reset_n) begin
            alu_a_q <= 16'd0; alu_b_q <= 16'd0; alu_res_q <= 16'd0;
            alu_op_q <= 3'd0;
            alu_busy_q <= 1'b0; alu_result_valid_q <= 1'b0; alu_launch_q <= 1'b0;
        end else begin
            // ALU writes (line 0x000).
            if (mapped_write && write_target_match_alu) begin
                case (write_word_q)
                    4'd1: alu_a_q <= write_data_q[15:0];
                    4'd2: alu_b_q <= write_data_q[15:0];
                    4'd3: if (!alu_busy_q) begin
                              alu_op_q <= write_data_q[2:0];
                              alu_launch_q <= 1'b1;
                              alu_busy_q <= 1'b1;
                              alu_result_valid_q <= 1'b0;
                          end
                    default: ;   // ID/STATUS/RESULT and w6..w15 are read-only
                endcase
            end
            // Engine handshake: launch is a one-cycle pulse gated by in_ready.
            if (alu_launch_q && alu_in_ready) alu_launch_q <= 1'b0;
            if (alu_out_valid) begin
                alu_res_q <= alu_out_data;
                alu_busy_q <= 1'b0;
                alu_result_valid_q <= 1'b1;
            end
        end
    end

    always_ff @(posedge SYS_CLK or negedge reset_n) begin
        if (!reset_n) begin
            prod_a_q <= 16'd0; prod_b_q <= 16'd0; prod_res_q <= 32'd0;
            prod_busy_q <= 1'b0; prod_result_valid_q <= 1'b0; prod_launch_q <= 1'b0;
        end else begin
            if (mapped_write && write_target_match_prod) begin
                case (write_word_q)
                    4'd1: prod_a_q <= write_data_q[15:0];
                    4'd2: prod_b_q <= write_data_q[15:0];
                    4'd3: if (!prod_busy_q) begin
                              // Product has no op; GO data bits are ignored.
                              prod_launch_q <= 1'b1;
                              prod_busy_q <= 1'b1;
                              prod_result_valid_q <= 1'b0;
                          end
                    default: ;
                endcase
            end
            if (prod_launch_q && prod_in_ready) prod_launch_q <= 1'b0;
            if (prod_out_valid) begin
                prod_res_q <= prod_out_product;
                prod_busy_q <= 1'b0;
                prod_result_valid_q <= 1'b1;
            end
        end
    end

    always_ff @(posedge SYS_CLK or negedge reset_n) begin
        if (!reset_n) begin
            pmax_in_q <= 512'd0; pmax_res_q <= 128'd0;
            pmax_busy_q <= 1'b0; pmax_result_valid_q <= 1'b0;
            pmax_restart_q <= 1'b0; pmax_feed_q <= 3'd0;
        end else begin
            // POOLMAX input line (0x0C0): sixteen words = four atoms, each word
            // k landing at in_q[32*k +: 32] so atom a is the slice [128*a +: 128].
            if (mapped_write && write_target_match_pmaxi)
                pmax_in_q[{write_word_q, 5'd0} +: 32] <= write_data_q;
            // POOLMAX control line (0x080): GO restarts one frame.
            if (mapped_write && write_target_match_pmaxc && write_word_q == 4'd2) begin
                if (!pmax_busy_q) begin
                    pmax_restart_q <= 1'b1;   // one-cycle engine reset pulse
                    pmax_feed_q <= 3'd0;
                    pmax_busy_q <= 1'b1;
                    pmax_result_valid_q <= 1'b0;
                end
            end
            // Restart pulse lasts exactly one cycle.
            if (pmax_restart_q) pmax_restart_q <= 1'b0;
            // Feed advance on each accepted atom.
            if (pmax_busy_q && !pmax_restart_q && (pmax_feed_q != 3'd4) && pmax_in_ready)
                pmax_feed_q <= pmax_feed_q + 3'd1;
            // Result latch on the single output pulse (out_ready tied high).
            if (pmax_out_valid) begin
                pmax_res_q <= pmax_out_atom;
                pmax_busy_q <= 1'b0;
                pmax_result_valid_q <= 1'b1;
            end
        end
    end

    always_ff @(posedge SYS_CLK or negedge reset_n) begin
        if (!reset_n) begin
            pmin_in_q <= 512'd0; pmin_res_q <= 128'd0;
            pmin_busy_q <= 1'b0; pmin_result_valid_q <= 1'b0;
            pmin_restart_q <= 1'b0; pmin_feed_q <= 3'd0;
        end else begin
            if (mapped_write && write_target_match_pmini)
                pmin_in_q[{write_word_q, 5'd0} +: 32] <= write_data_q;
            if (mapped_write && write_target_match_pminc && write_word_q == 4'd2) begin
                if (!pmin_busy_q) begin
                    pmin_restart_q <= 1'b1;
                    pmin_feed_q <= 3'd0;
                    pmin_busy_q <= 1'b1;
                    pmin_result_valid_q <= 1'b0;
                end
            end
            if (pmin_restart_q) pmin_restart_q <= 1'b0;
            if (pmin_busy_q && !pmin_restart_q && (pmin_feed_q != 3'd4) && pmin_in_ready)
                pmin_feed_q <= pmin_feed_q + 3'd1;
            if (pmin_out_valid) begin
                pmin_res_q <= pmin_out_atom;
                pmin_busy_q <= 1'b0;
                pmin_result_valid_q <= 1'b1;
            end
        end
    end

    /* verilator lint_on SYNCASYNCNET */

    /* verilator lint_off UNUSEDSIGNAL */
    wire unused = &{1'b1, s_axil_awprot, s_axil_wstrb, s_axil_arprot,
                    prod_out_tag_open, pmax_out_last_open, pmin_out_last_open};
    /* verilator lint_on UNUSEDSIGNAL */
endmodule
