// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// rk_op_dispatch_sequencer: turns a dispatched descriptor into the engine page's
// own launch sequence, so ONE descriptor selects the engine.
//
// WHY THIS SHAPE
//   The engine pages in `ypcb_unified_top` each embed their own job-control
//   register file (conv/GEMM/EW/ew-int/pooling all present the same
//   `rk_job_control` ABI). They do NOT expose a separate start port. Rather than
//   rewire five proven pages, this module reuses the interface that already
//   exists: a dispatched job is exactly the writes the host used to perform by
//   hand --
//
//       0x0c <- COMMAND = 2     (acknowledge the PREVIOUS result, if any)
//       0x10 <- START_ADDRESS   (the RAW command BO address, verbatim)
//       0x14 <- START_AMOUNT    (the RAW command QWORD count, verbatim)
//       0x18 <- JOB_TAG
//       0x0c <- COMMAND = 1     (launch)
//
//   -- issued by hardware, to the page the descriptor named, instead of by the
//   host to the page the host's address happened to hit.
//
// WHY THE ACKNOWLEDGE PRE-STEP EXISTS (FINDING 7, 2026-11-13)
//   Every page that latches a result gates its writable registers on
//   `!result_valid` and clears that latch only on COMMAND = 2
//   (`rk_cmac_job_control.sv:46`, `:86-90`; `rk_job_control.sv:84-92`;
//   `rk_ppu_pool_corpus_axi.sv:559`, `:615-620`). The dispatcher, unlike the
//   host, never sent that acknowledge, so a SECOND descriptor naming the same
//   engine found all four launch writes refused, the sequencer raised an error
//   nobody read, and the dispatcher reported its own watchdog code 0x08
//   ("engine claimed busy but never done") for what was really "the engine is
//   still holding your last result". Step 0 re-arms the page.
//
// THE BENIGN-SLVERR RULE (encoded explicitly, never silent)
//   A page refuses COMMAND = 2 when there is nothing to acknowledge (fresh
//   page, already acknowledged, or a page with no result slot at all). That
//   refusal is CORRECT page behaviour, so step 0 tolerates it. This is the
//   ONLY step whose bresp != OKAY is ignored, and it is ignored for one named,
//   documented reason -- not as a general "ignore a register write", which the
//   project rules forbid. Steps 1..4 remain strictly fail-closed.
//   The exception is justified by each target's own contract:
//     * rk_cmac_job_control.sv:86-90 / rk_job_control.sv:84-92 /
//       rk_ppu_pool_corpus_axi.sv:615-620: `write_data == 2` accepted only when
//       `result_valid`; every other case returns SLVERR.
//     * rk_conv_runtime_page_axi.sv:241 decodes 0x0c as `start_pulse <= w[0]`
//       (no acknowledge concept): a write of 2 is stored as an idle value and
//       answered OKAY; SLVERR is equally benign there because the page has no
//       result slot to clear.
//
// BINDING RULES (AGENTS.md)
//   * START_ADDRESS and START_AMOUNT are forwarded VERBATIM. This module does no
//     address arithmetic, no pointer patching, no field rewriting. The engine's
//     own decoder remains the only interpreter of a command stream.
//   * FAIL-CLOSED: an unknown OP is refused before anything is written, and the
//     refusal is visible on the dispatcher's error code. No page is touched.
//   * One job at a time. The sequencer will not start a second sequence.
//
// INTERFACE
//   `desc_*`      : the descriptor from rk_op_dispatch (op/addr/amount/tag +
//                   `desc_valid` pulse when the dispatcher accepts a submit).
//   `page_*`      : an AXI4-Lite master into the engine page's control port. The
//                   top muxes this onto the selected page's AXI slave. It is a
//                   MASTER here, so the page's own job-control registers are
//                   written exactly as the host would have written them.
//   `done`/`error`: the sequence finished (every step answered, step 0 possibly
//                   with the documented benign refusal) or failed with a
//                   specific code.
//   `ack_refused` : step 0 was refused, i.e. the page had no result to
//                   acknowledge (fresh page or a page with no result slot).
//                   Exposed for evidence only; it never blocks a launch.
//
// Error codes: 0x10|step = a page refused that step (step 1..4), 0x1f = write
// timeout, 0x2n = reserved for future step semantics.
//
// No Vivado, no synthesis, no hardware.
module rk_op_dispatch_sequencer #(
    // Writes must not stall forever: a page that never accepts is an error.
    parameter int unsigned WRITE_TIMEOUT_CYCLES = 4096
) (
    input  logic clk, rst_n,

    // ---- descriptor hand-off -------------------------------------------
    input  logic        desc_valid,       // pulse: dispatcher accepted this desc
    input  logic [7:0]  desc_op,
    input  logic [31:0] desc_addr,        // forwarded VERBATIM
    input  logic [31:0] desc_amount,      // forwarded VERBATIM
    input  logic [31:0] desc_tag,
    output logic        desc_ready,       // sequencer is idle

    // ---- which engine page this descriptor targets ---------------------
    // The dispatcher already decided; this module only reports the slot so the
    // top can mux the control writes onto the right page.
    input  logic [3:0]  engine_slot,
    output logic [3:0]  active_slot,

    // Absolute base address of the selected engine page, supplied by the top
    // (e.g. 0x0002_3000 for the EW page). The sequencer adds the register offset
    // to it, because the top's bus decode is ABSOLUTE.
    input  logic [31:0] page_base,

    // ---- control AXI4-Lite master into the engine page -----------------
    // Page-relative addresses (the top maps the page base).
    output logic [31:0] m_axil_awaddr,
    output logic [2:0]  m_axil_awprot,
    output logic        m_axil_awvalid,
    input  logic        m_axil_awready,
    output logic [31:0] m_axil_wdata,
    output logic [3:0]  m_axil_wstrb,
    output logic        m_axil_wvalid,
    input  logic        m_axil_wready,
    input  logic [1:0]  m_axil_bresp,
    input  logic        m_axil_bvalid,
    output logic        m_axil_bready,

    output logic        done,
    output logic        error,
    output logic [7:0]  error_code,
    // The OP this sequencer actually issued (for the top's evidence receipts).
    output logic [7:0]  launched_op,
    // Evidence only (not a control path): step 0 was refused by the page.
    output logic        ack_refused
);
    // Register offsets: the engine pages' own rk_job_control ABI.
    localparam logic [31:0] R_COMMAND    = 32'h0c;
    localparam logic [31:0] R_START_ADDR = 32'h10;
    localparam logic [31:0] R_START_AMNT = 32'h14;
    localparam logic [31:0] R_JOB_TAG    = 32'h18;

    // Command values of the shared ABI.
    localparam logic [31:0] CMD_ACKNOWLEDGE = 32'd2;
    localparam logic [31:0] CMD_SUBMIT      = 32'd1;

    // Sequence step: which register is written next, 0..4 (4 = launch).
    localparam logic [2:0] STEP_ACK    = 3'd0;
    localparam logic [2:0] STEP_ADDR   = 3'd1;
    localparam logic [2:0] STEP_AMOUNT = 3'd2;
    localparam logic [2:0] STEP_TAG    = 3'd3;
    localparam logic [2:0] STEP_LAUNCH = 3'd4;

    logic [2:0] step_q;
    logic       active_q;
    logic [3:0] slot_q;
    logic [7:0]  op_q;
    logic [31:0] addr_q, amount_q, tag_q;
    logic [31:0] wait_q;
    logic        aw_done_q, w_done_q;

    assign desc_ready = !active_q;
    assign launched_op = op_q;
    assign active_slot = active_q ? slot_q : 4'hf;

    // ---- the five writes -------------------------------------------------
    // step 0 -> COMMAND=2 (acknowledge), 1 -> START_ADDRESS, 2 -> START_AMOUNT,
    // 3 -> JOB_TAG, 4 -> COMMAND=1 (submit)
    logic [31:0] step_addr;
    logic [31:0] step_data;
    always_comb begin
        case (step_q)
            STEP_ACK:    begin step_addr = R_COMMAND;    step_data = CMD_ACKNOWLEDGE; end
            STEP_ADDR:   begin step_addr = R_START_ADDR; step_data = addr_q;   end
            STEP_AMOUNT: begin step_addr = R_START_AMNT; step_data = amount_q; end
            STEP_TAG:    begin step_addr = R_JOB_TAG;    step_data = tag_q;    end
            default:     begin step_addr = R_COMMAND;    step_data = CMD_SUBMIT; end
        endcase
    end

    assign m_axil_awaddr  = page_base + step_addr;
    assign m_axil_awprot  = 3'b000;
    assign m_axil_awvalid = active_q && !aw_done_q;
    assign m_axil_wdata   = step_data;
    assign m_axil_wstrb   = 4'hf;
    assign m_axil_wvalid  = active_q && !w_done_q;
    assign m_axil_bready  = active_q;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            step_q <= STEP_ACK; active_q <= 1'b0; slot_q <= 4'hf;
            op_q <= 8'd0;
            addr_q <= 32'd0; amount_q <= 32'd0; tag_q <= 32'd0;
            wait_q <= 32'd0; aw_done_q <= 1'b0; w_done_q <= 1'b0;
            done <= 1'b0; error <= 1'b0; error_code <= 8'd0;
            ack_refused <= 1'b0;
        end else begin
            done <= 1'b0;
            if (!active_q) begin
                aw_done_q <= 1'b0; w_done_q <= 1'b0; step_q <= STEP_ACK;
                wait_q <= 32'd0;
                if (desc_valid) begin
                    active_q <= 1'b1;
                    slot_q <= engine_slot;
                    op_q <= desc_op;
                    addr_q <= desc_addr;       // VERBATIM
                    amount_q <= desc_amount;   // VERBATIM
                    tag_q <= desc_tag;
                    error <= 1'b0; error_code <= 8'd0;
                    ack_refused <= 1'b0;
                end
            end else begin
                // Track the AW/W handshakes for the CURRENT step.
                if (m_axil_awvalid && m_axil_awready) aw_done_q <= 1'b1;
                if (m_axil_wvalid && m_axil_wready) w_done_q <= 1'b1;

                // A write response retires the step.
                if (m_axil_bvalid) begin
                    aw_done_q <= 1'b0; w_done_q <= 1'b0;
                    wait_q <= 32'd0;
                    if (m_axil_bresp != 2'b00 && step_q == STEP_ACK) begin
                        // THE ONE tolerated refusal: the page has no result to
                        // acknowledge. Correct page behaviour (see the banner);
                        // recorded on ack_refused so a receipt can show it, and
                        // the launch proceeds. No other step may be ignored.
                        ack_refused <= 1'b1;
                        step_q <= STEP_ADDR;
                    end else if (m_axil_bresp != 2'b00) begin
                        // A page refused a LAUNCH register. Fail closed and
                        // name the step.
                        active_q <= 1'b0;
                        error <= 1'b1;
                        error_code <= 8'h10 | {5'b0, step_q};
                        done <= 1'b1;
                    end else if (step_q == STEP_LAUNCH) begin
                        // COMMAND=1 accepted: the job is LAUNCHED. The
                        // sequencer's own work is done; the dispatcher tracks
                        // completion.
                        active_q <= 1'b0;
                        done <= 1'b1;
                    end else begin
                        step_q <= step_q + 3'd1;
                    end
                end else if (wait_q >= 32'(WRITE_TIMEOUT_CYCLES)) begin
                    // A page that never answers is an explicit error, never a hang.
                    active_q <= 1'b0;
                    error <= 1'b1;
                    error_code <= 8'h1f;
                    done <= 1'b1;
                end else begin
                    wait_q <= wait_q + 32'('d1);
                end
            end
        end
    end
endmodule
