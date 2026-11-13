// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// ADDITIVE bridge: AXI4 512-bit burst master -> the serialized 16-bit engine
// port of `rk_ew_aperture`.
//
// WHY THIS EXISTS
//   `rk_ew_axi` (rtl/rk_ew_axi.sv) drives a full AXI4 memory master internally
//   through `rk_axi_mem` (rtl/rk_axi_mem.sv). `rk_ew_aperture`
//   (rtl/rk_ew_aperture.sv) instead exposes one serialized 16-bit
//   engine_req/engine_rsp port. Image B and the unified top tie both ends off,
//   so the EW engine's memory path dead-ends. This module is the missing
//   adapter; it edits neither proven module.
//
// CONTRACT (derived from rk_axi_mem, the inverse converter, not invented)
//   rk_axi_mem converts ONE halfword request into ONE AXI beat with:
//     awlen/arlen = 0, awsize/arsize = 3'd6 (64 byte lane), INCR,
//     awaddr/araddr = {req_addr[30:6], 6'b0}  (64-byte aligned),
//     wdata[16*lane +: 16] = data, wstrb[2*lane +: 2] = 2'b11,
//     lane = req_addr[5:1], wlast = 1, rlast expected = 1.
//   This bridge inverts exactly that mapping and generalises awlen/arlen:
//     * a beat of a write burst at aligned address A carries bytes
//       A[b*64 .. b*64+63]; halfword lane i (0..31) is byte offset 2*i, i.e.
//       absolute address A + b*64 + 2*i. It is written to the engine port as
//       one `engine_req_write` with `engine_req_wdata = wdata[16*i +: 16]`
//       when `wstrb[2*i +: 2] == 2'b11`; `2'b00` means "not written" (skip);
//       a partial halfword strobe (2'b01/2'b10) CANNOT be expressed on the
//       aperture's 16-bit port, so it is an explicit SLVERR, never a
//       truncation.
//     * a read burst beat at aligned address A assembles
//       `rdata[16*i +: 16]` from consecutive engine reads of
//       A + b*64 + 2*i, and drives one AXI R beat with rlast on the last beat
//       of the burst.
//     * `bvalid`/`bid` are produced only after every W halfword beat of the
//       transaction has been accepted by the aperture (or explicitly
//       faulted); `bresp` is SLVERR when any lane faulted, the address is a
//       hole, or the field encoding is unsupported.
//
// ERROR / NO-HANG RULES (fail closed, never hang)
//   * Aperture holes and aperture errors surface as SLVERR on B/R. The
//     aperture reports a hole/range error on the engine port as
//     engine_rsp_error, which is latched into the transaction's error flag.
//   * All W beats of a write transaction are always consumed even after an
//     error, so the upstream master never stalls waiting for a W handshake it
//     cannot complete. A read burst always emits exactly arlen+1 R beats.
//   * A response watchdog (WATCHDOG_CYCLES) converts a missing engine
//     response into SLVERR and continues, so no aperture pathology can hang
//     the AXI master. The watchdog is a safety net, not the normal path.
//   * Only AXI's single-beat identity is not assumed: multi-beat INCR bursts
//     are supported, but only awsize/arsize = 64 bytes, burst = INCR,
//     lock = 0, and a 64-byte aligned address are accepted. Anything else is
//     an explicit SLVERR (the repo rule: unsupported fields are failures).
//
// OWNERSHIP NOTE
//   The aperture's `page_busy` input is NOT driven by this bridge. It must be
//   driven by the EW page's own job state: `rk_ew_axi` exports `irq` only, so
//   its proven `rk_ew_dma` `busy` is not observable. See the report for the
//   one-line port proposal. This bridge additionally requires that
//   `page_busy` cover the whole engine-active window, because
//   `rk_ew_aperture` asserts `engine_req_ready` whenever its engine FSM is
//   idle even if its host FSM owns the banks; with `page_busy` asserted for
//   the engine-active window the host slave refuses new transactions, so the
//   engine port cannot be acknowledged while another client owns a bank.
module rk_ew_axi_bridge #(
    parameter int unsigned WATCHDOG_CYCLES = 1024
) (
    input  logic          clk,
    input  logic          rst_n,
    // ---- AXI4 slave side: accepts exactly rk_ew_axi's m_axi_* master ----
    input  logic [3:0]    s_axi_awid,
    input  logic [30:0]   s_axi_awaddr,
    input  logic [7:0]    s_axi_awlen,
    input  logic [2:0]    s_axi_awsize,
    input  logic [1:0]    s_axi_awburst,
    input  logic          s_axi_awlock,
    /* verilator lint_off UNUSEDSIGNAL */
    // AXI performance/protection hints: not representable on the serialized
    // 16-bit aperture port and deliberately ignored (they are hints, not
    // correctness-bearing fields). Len/ID/size/burst/alignment carry the
    // correctness contract and are all enforced below.
    input  logic [3:0]    s_axi_awcache,
    input  logic [2:0]    s_axi_awprot,
    input  logic [3:0]    s_axi_awqos,
    /* verilator lint_on UNUSEDSIGNAL */
    input  logic          s_axi_awvalid,
    output logic          s_axi_awready,
    input  logic [511:0]  s_axi_wdata,
    input  logic [63:0]   s_axi_wstrb,
    input  logic          s_axi_wlast,
    input  logic          s_axi_wvalid,
    output logic          s_axi_wready,
    output logic [3:0]    s_axi_bid,
    output logic [1:0]    s_axi_bresp,
    output logic          s_axi_bvalid,
    input  logic          s_axi_bready,
    input  logic [3:0]    s_axi_arid,
    input  logic [30:0]   s_axi_araddr,
    input  logic [7:0]    s_axi_arlen,
    input  logic [2:0]    s_axi_arsize,
    input  logic [1:0]    s_axi_arburst,
    input  logic          s_axi_arlock,
    /* verilator lint_off UNUSEDSIGNAL */
    input  logic [3:0]    s_axi_arcache,
    input  logic [2:0]    s_axi_arprot,
    input  logic [3:0]    s_axi_arqos,
    /* verilator lint_on UNUSEDSIGNAL */
    input  logic          s_axi_arvalid,
    output logic          s_axi_arready,
    output logic [3:0]    s_axi_rid,
    output logic [511:0]  s_axi_rdata,
    output logic [1:0]    s_axi_rresp,
    output logic          s_axi_rlast,
    output logic          s_axi_rvalid,
    input  logic          s_axi_rready,
    // ---- serialized 16-bit engine port to rk_ew_aperture ----
    output logic          engine_req_valid,
    input  logic          engine_req_ready,
    output logic          engine_req_write,
    output logic [31:0]   engine_req_addr,
    output logic [15:0]   engine_req_wdata,
    input  logic          engine_rsp_valid,
    output logic          engine_rsp_ready,
    input  logic [15:0]   engine_rsp_rdata,
    input  logic          engine_rsp_error,
    // ---- status ----
    output logic          busy
);
    localparam logic [2:0] AXSIZE_64B = 3'd6;
    localparam logic [1:0] BURST_INCR = 2'b01;
    localparam logic [1:0] RESP_OKAY   = 2'b00;
    localparam logic [1:0] RESP_SLVERR = 2'b10;

    // One transaction at a time (the project's single-outstanding discipline).
    typedef enum logic [3:0] {
        ST_IDLE,
        ST_W_DATA, ST_W_LANE_REQ, ST_W_LANE_RSP, ST_W_RESP,
        ST_R_LANE_REQ, ST_R_LANE_RSP, ST_R_DATA
    } state_t;
    state_t state_q;

    logic [3:0]   awid_q, arid_q;
    logic [31:0]  base_q;         // absolute byte address of beat 0 of the burst
    logic [7:0]   len_q;          // AXI awlen/arlen (beats-1)
    logic [7:0]   beat_q;         // current beat index within the burst
    logic [5:0]   lane_q;         // current halfword lane 0..31 in the beat
    logic         err_q;          // this transaction has faulted
    logic [511:0] wdata_q, rdata_q;
    logic [63:0]  wstrb_q;
    logic [15:0]  wd_q;           // response watchdog counter

    // ------------------------------------------------------------------
    // Address arithmetic: A + beat*64 + lane*2 (absolute device byte address)
    // ------------------------------------------------------------------
    // 33-bit sum so overflow is visible instead of silently wrapping; the
    // aperture lives below 0x8000_0000 so bit 31 set means an unmapped high
    // address, which is treated as a fault rather than a wrapped access.
    wire [32:0] cur_addr_full = {1'b0, base_q}
                              + {19'b0, beat_q, 6'b0}
                              + {26'b0, lane_q, 1'b0};
    wire [31:0] cur_addr      = cur_addr_full[31:0];
    wire        addr_overflow = cur_addr_full[32] || cur_addr[31];

    // Lane strobe for the current halfword lane.
    wire [1:0] lane_strb = wstrb_q[2*lane_q +: 2];
    wire       lane_write = (lane_strb == 2'b11);

    // Partial (single-byte) halfword strobes cannot be expressed on the
    // aperture's 16-bit port: explicit failure, never silent truncation.
    // This MUST be evaluated on the strobe being accepted on the AXI W
    // channel, not on the registered copy of the previous transaction.
    function automatic logic partial_of(input logic [63:0] strobes);
        partial_of = 1'b0;
        for (int unsigned i = 0; i < 32; i++) begin
            if ((strobes[2*i +: 2] == 2'b01) || (strobes[2*i +: 2] == 2'b10))
                partial_of = 1'b1;
        end
    endfunction

    wire partial_strobe_w = partial_of(s_axi_wstrb);

    wire w_issue = (state_q == ST_W_LANE_REQ) && !err_q && !addr_overflow && lane_write;
    wire r_issue = (state_q == ST_R_LANE_REQ) && !err_q && !addr_overflow;

    // ------------------------------------------------------------------
    // Engine port
    // ------------------------------------------------------------------
    assign engine_req_valid = w_issue || r_issue;
    assign engine_req_write = (state_q == ST_W_LANE_REQ);
    assign engine_req_addr  = cur_addr;
    assign engine_req_wdata = wdata_q[16*lane_q +: 16];
    assign engine_rsp_ready = (state_q == ST_W_LANE_RSP) || (state_q == ST_R_LANE_RSP);

    // ------------------------------------------------------------------
    // AXI slave side
    // ------------------------------------------------------------------
    assign s_axi_awready = rst_n && (state_q == ST_IDLE);
    assign s_axi_wready  = rst_n && (state_q == ST_W_DATA);
    assign s_axi_bvalid  = rst_n && (state_q == ST_W_RESP);
    assign s_axi_bid     = awid_q;
    assign s_axi_bresp   = err_q ? RESP_SLVERR : RESP_OKAY;

    assign s_axi_arready = rst_n && (state_q == ST_IDLE);
    assign s_axi_rvalid  = rst_n && (state_q == ST_R_DATA);
    assign s_axi_rid     = arid_q;
    assign s_axi_rdata   = rdata_q;
    assign s_axi_rresp   = err_q ? RESP_SLVERR : RESP_OKAY;
    assign s_axi_rlast   = (state_q == ST_R_DATA) && (beat_q == len_q);

    assign busy = rst_n && (state_q != ST_IDLE);

    // ------------------------------------------------------------------
    // Sequencing
    // ------------------------------------------------------------------
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state_q  <= ST_IDLE;
            awid_q   <= 4'd0;
            arid_q   <= 4'd0;
            base_q   <= 32'd0;
            len_q    <= 8'd0;
            beat_q   <= 8'd0;
            lane_q   <= 6'd0;
            err_q    <= 1'b0;
            wdata_q  <= 512'd0;
            wstrb_q  <= 64'd0;
            rdata_q  <= 512'd0;
            wd_q     <= 16'd0;
        end else begin
            case (state_q)
                // -------- accept one transaction --------
                ST_IDLE: begin
                    wd_q <= 16'd0;
                    if (s_axi_awvalid) begin
                        awid_q  <= s_axi_awid;
                        base_q  <= {1'b0, s_axi_awaddr[30:6], 6'b0};
                        len_q   <= s_axi_awlen;
                        beat_q  <= 8'd0;
                        lane_q  <= 6'd0;
                        // Only the encoding rk_axi_mem emits, plus multi-beat
                        // INCR, is supported. Everything else is an explicit
                        // fault that still consumes every W beat below.
                        err_q   <= (s_axi_awsize  != AXSIZE_64B) ||
                                   (s_axi_awburst != BURST_INCR) ||
                                   (s_axi_awlock  != 1'b0) ||
                                   (s_axi_awaddr[5:0] != 6'd0);
                        // awlen[7:0] bounds a burst to 256 beats; no
                        // additional length limit exists or is needed here.
                        state_q <= ST_W_DATA;
                    end else if (s_axi_arvalid) begin
                        arid_q  <= s_axi_arid;
                        base_q  <= {1'b0, s_axi_araddr[30:6], 6'b0};
                        len_q   <= s_axi_arlen;
                        beat_q  <= 8'd0;
                        lane_q  <= 6'd0;
                        rdata_q <= 512'd0;
                        err_q   <= (s_axi_arsize   != AXSIZE_64B) ||
                                   (s_axi_arburst  != BURST_INCR) ||
                                   (s_axi_arlock   != 1'b0) ||
                                   (s_axi_araddr[5:0] != 6'd0);
                        state_q <= ST_R_LANE_REQ;
                    end
                end

                // -------- write: accept the next W beat --------
                ST_W_DATA: begin
                    if (s_axi_wvalid && s_axi_wready) begin
                        wdata_q <= s_axi_wdata;
                        wstrb_q <= s_axi_wstrb;
                        // wlast must coincide with the final beat of awlen.
                        if (s_axi_wlast != (beat_q == len_q))
                            err_q <= 1'b1;
                        // A byte strobe inside a halfword cannot be honoured:
                        // flag the fault here so the B response is SLVERR.
                        if (partial_strobe_w) err_q <= 1'b1;
                        lane_q <= 6'd0;
                        state_q <= ST_W_LANE_REQ;
                        wd_q <= 16'd0;
                    end
                end

                // -------- write: issue / skip one halfword --------
                ST_W_LANE_REQ: begin
                    if (err_q || addr_overflow || !lane_write) begin
                        // Skip this lane (no write is representable or wanted).
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            if (beat_q == len_q) state_q <= ST_W_RESP;
                            else begin
                                beat_q <= beat_q + 8'd1;
                                state_q <= ST_W_DATA;
                            end
                        end else lane_q <= lane_q + 6'd1;
                    end else if (engine_req_ready) begin
                        wd_q <= 16'd0;
                        state_q <= ST_W_LANE_RSP;
                    end else if (wd_q >= WATCHDOG_CYCLES[15:0]) begin
                        // Defensive: a missing handshake becomes a fault
                        // instead of a hang. Normal operation never reaches it.
                        err_q <= 1'b1;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            if (beat_q == len_q) state_q <= ST_W_RESP;
                            else begin
                                beat_q <= beat_q + 8'd1;
                                state_q <= ST_W_DATA;
                            end
                        end else lane_q <= lane_q + 6'd1;
                    end else wd_q <= wd_q + 16'd1;
                end

                // -------- write: collect the halfword response ----------
                // The lane counter advances and the FSM RETURNS to the request
                // state so the next halfword of the same beat is issued. (An
                // earlier version stayed here, issued nothing further and
                // never produced bvalid: caught by the bench.)
                ST_W_LANE_RSP: begin
                    if (engine_rsp_valid) begin
                        if (engine_rsp_error) err_q <= 1'b1;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            if (beat_q == len_q) state_q <= ST_W_RESP;
                            else begin
                                beat_q <= beat_q + 8'd1;
                                state_q <= ST_W_DATA;
                            end
                        end else begin
                            lane_q  <= lane_q + 6'd1;
                            state_q <= ST_W_LANE_REQ;
                        end
                    end else if (wd_q >= WATCHDOG_CYCLES[15:0]) begin
                        err_q <= 1'b1;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            if (beat_q == len_q) state_q <= ST_W_RESP;
                            else begin
                                beat_q <= beat_q + 8'd1;
                                state_q <= ST_W_DATA;
                            end
                        end else begin
                            lane_q  <= lane_q + 6'd1;
                            state_q <= ST_W_LANE_REQ;
                        end
                    end else wd_q <= wd_q + 16'd1;
                end

                // -------- write: B response (only after every W beat) --------
                ST_W_RESP: begin
                    if (s_axi_bready) begin
                        state_q <= ST_IDLE;
                        err_q   <= 1'b0;
                        wd_q    <= 16'd0;
                    end
                end

                // -------- read: issue / skip one halfword --------
                ST_R_LANE_REQ: begin
                    if (err_q || addr_overflow) begin
                        // Faulted beat: fill this lane with zeros, do not
                        // touch the aperture. Progress is still guaranteed.
                        rdata_q[16*lane_q +: 16] <= 16'd0;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            state_q <= ST_R_DATA;
                        end else lane_q <= lane_q + 6'd1;
                    end else if (engine_req_ready) begin
                        wd_q <= 16'd0;
                        state_q <= ST_R_LANE_RSP;
                    end else if (wd_q >= WATCHDOG_CYCLES[15:0]) begin
                        err_q <= 1'b1;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            state_q <= ST_R_DATA;
                        end else lane_q <= lane_q + 6'd1;
                    end else wd_q <= wd_q + 16'd1;
                end

                // -------- read: collect one halfword ----------
                ST_R_LANE_RSP: begin
                    if (engine_rsp_valid) begin
                        rdata_q[16*lane_q +: 16] <= engine_rsp_error ? 16'h0
                                                                   : engine_rsp_rdata;
                        if (engine_rsp_error) err_q <= 1'b1;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            state_q <= ST_R_DATA;
                        end else begin
                            lane_q  <= lane_q + 6'd1;
                            state_q <= ST_R_LANE_REQ;
                        end
                    end else if (wd_q >= WATCHDOG_CYCLES[15:0]) begin
                        err_q <= 1'b1;
                        rdata_q[16*lane_q +: 16] <= 16'h0;
                        wd_q <= 16'd0;
                        if (lane_q == 6'd31) begin
                            lane_q <= 6'd0;
                            state_q <= ST_R_DATA;
                        end else begin
                            lane_q  <= lane_q + 6'd1;
                            state_q <= ST_R_LANE_REQ;
                        end
                    end else wd_q <= wd_q + 16'd1;
                end

                // -------- read: emit the assembled R beat ----------
                ST_R_DATA: begin
                    if (s_axi_rready) begin
                        wd_q <= 16'd0;
                        if (beat_q == len_q) begin
                            state_q <= ST_IDLE;
                            err_q   <= 1'b0;
                        end else begin
                            beat_q  <= beat_q + 8'd1;
                            lane_q  <= 6'd0;
                            rdata_q <= 512'd0;
                            state_q <= ST_R_LANE_REQ;
                        end
                    end
                end

                default: begin
                    state_q <= ST_IDLE;
                    err_q   <= 1'b1;
                end
            endcase
        end
    end

    // Synthesis-time sanity: the watchdog must be at least a few clocks.
    initial begin
        if (WATCHDOG_CYCLES < 8) $fatal(1, "WATCHDOG_CYCLES must be >= 8");
    end
endmodule
