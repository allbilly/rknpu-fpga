// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// RKNPU op dispatcher: ONE task descriptor selects the engine that runs it.
//
// WHY THIS EXISTS
//   Before this module, engine selection lived entirely in the HOST's address:
//   the driver wrote whichever 4 KiB job-control page it wanted (conv at
//   0x0001_0000, GEMM at 0x0001_1000, EW at 0x0002_3000, ew-int at 0x0002_4000,
//   the pooling band at 0x0004_0000). The hardware had NO notion of "op" -- only
//   "which register page got written". Two engines could not be addressed by one
//   descriptor, and the driver had to know the engine layout.
//
//   This module inverts that: the host writes ONE descriptor page, and the
//   hardware routes the job to the engine the descriptor names. That is the
//   "command processor takes a task descriptor" element of the project goal.
//
// CONTRACT (descriptor, 4 x 32-bit words; written via a rk_job_control-shaped
// register page, or pre-staged in the shared window)
//   word 0  OP          engine selector, see RK_OP_* below
//   word 1  CMD_ADDR    address of the RAW command BO (passed through verbatim)
//   word 2  CMD_AMOUNT  exact QWORD count of that command BO (verbatim)
//   word 3  TAG         echoed on completion
//   word 4  PAGE_INDEX  OP_POOL only: 0..N_POOL_PAGES-1 band page selector.
//                       It is a SEPARATE register (0x34), not part of CMD_ADDR;
//                       the raw command address remains verbatim. It must be 0
//                       for every non-pool OP (0x0a otherwise).
//
// BINDING RULES (AGENTS.md), enforced here rather than documented and hoped for:
//   * The descriptor carries the RAW command BO address and QWORD count
//     VERBATIM. This module performs NO address arithmetic, NO pointer patching,
//     NO field rewriting and NO layout fix-up. The engine's own decoder remains
//     the only interpreter of a command stream. (The host does the pointer
//     patching at staging time, exactly as it does today -- see
//     tools/merged/stage_ew_page_case.py and job.json "patches".)
//   * FAIL-CLOSED: an unknown OP, a zero CMD_AMOUNT, a CMD_ADDR that is not
//     word-aligned, a re-submit while busy, or an engine reporting it cannot
//     accept the job -> an explicit STICKY error with a specific code. Nothing is
//     silently ignored, defaulted, or aliased to some "reasonable" engine.
//   * One job at a time (the same mutual exclusion the per-engine pages already
//     enforce). Multi-job pipelining is NOT implied.
//
// ERROR CODES (RESULT_CODE / status bit 6 sticky)
//   0x00  no error (job completed, or idle)
//   0x01  unknown OP                (fail-closed; no engine was started)
//   0x02  CMD_AMOUNT == 0           (a command BO of length 0 is meaningless)
//   0x03  CMD_ADDR not word aligned (word-granular BO contract)
//   0x04  OP not routable in this build (engine page not instantiated)
//   0x05  re-submit while a job is in flight
//   0x06  engine refused start (start_ready low for longer than the watchdog)
//   0x07  selected engine/page path failed (ENG_CODE forwards the engine or
//         launch-sequencer reason)
//   0x08  completion watchdog: engine claimed busy but never done/error
//   0x09  PAGE_INDEX out of range for OP_POOL
//   0x0a  PAGE_INDEX nonzero for a non-pool OP (fail-closed, not ignored)
//
// The selected path's detailed code is NOT overwritten by 0x07; it is forwarded
// in ENG_CODE so an engine fault or refused page-launch write stays diagnosable.
// Code 0x07 marks "the selected execution path failed"; the forwarded code says
// why.
//
// No Vivado, no synthesis, no hardware. Simulation-proven; this file does not
// claim board behaviour.
module rk_op_dispatch #(
    // Engine instance count: each entry is one routable engine slot.
    parameter int unsigned NENGINES = 6,
    // Number of pooling-band corpus pages (one 4 KiB page each). The pool OP
    // range-checks PAGE_INDEX against this; the top passes the band's N_PAGES.
    parameter int unsigned POOL_PAGES = 19,
    // "No engine can accept a job for this long" -> explicit refusal.
    parameter int unsigned START_TIMEOUT_CYCLES = 4096,
    // "Engine claims busy but never finishes" -> explicit timeout.
    parameter int unsigned JOB_TIMEOUT_CYCLES = 1 << 20
) (
    input  logic clk, rst_n,

    // ---- control page (rk_job_control-shaped AXI4-Lite slave) --------------
    // Addresses are page-relative; the top maps the page base.
    input  logic [31:0] s_axil_awaddr,
    input  logic [2:0]  s_axil_awprot,
    input  logic        s_axil_awvalid,
    output logic        s_axil_awready,
    input  logic [31:0] s_axil_wdata,
    input  logic [3:0]  s_axil_wstrb,
    input  logic        s_axil_wvalid,
    output logic        s_axil_wready,
    output logic [1:0]  s_axil_bresp,
    output logic        s_axil_bvalid,
    input  logic        s_axil_bready,
    input  logic [31:0] s_axil_araddr,
    input  logic [2:0]  s_axil_arprot,
    input  logic        s_axil_arvalid,
    output logic        s_axil_arready,
    output logic [31:0] s_axil_rdata,
    output logic [1:0]  s_axil_rresp,
    output logic        s_axil_rvalid,
    input  logic        s_axil_rready,

    // ---- job bus, one bundle per engine --------------------------------
    // Exactly one engine's start_valid is asserted per job; every engine's
    // start_address/amount receive the descriptor's VERBATIM values.
    output logic [NENGINES-1:0]      eng_start_valid,
    input  logic [NENGINES-1:0]      eng_start_ready,
    output logic [NENGINES*32-1:0]   eng_start_address,
    output logic [NENGINES*32-1:0]   eng_start_amount,
    output logic [31:0]              eng_start_tag,
    input  logic [NENGINES-1:0]      eng_busy,
    input  logic [NENGINES-1:0]      eng_done,
    input  logic [NENGINES-1:0]      eng_error,
    input  logic [NENGINES*8-1:0]    eng_error_code,
    input  logic [NENGINES*32-1:0]   eng_completed_tasks,

    output logic        irq,
    output logic        busy,
    output logic        done,          // one-cycle pulse on completion
    output logic        error,         // sticky until COMMAND=2 (clears)
    output logic [7:0]  error_code,    // see the table above
    output logic [7:0]  engine_error_code,  // detailed engine/page-path reason
    output logic [31:0] result_tag,
    output logic [31:0] result_tasks,
    output logic [7:0]  result_engine,  // which engine (index) ran, for proof
    // Latched PAGE_INDEX for the running descriptor. It is stable from the
    // dispatcher's start pulse through completion; the top uses it both for the
    // sequencer's pool-band page base and the band's result selector.
    output logic [31:0] job_page_index
);
    // OP encoding. Values are ABI: they are part of the contract the host and
    // the receipts agree on, so they must never be renumbered casually.
    localparam logic [7:0] OP_CONV   = 8'd0;
    localparam logic [7:0] OP_POOL   = 8'd1;
    localparam logic [7:0] OP_GEMM   = 8'd2;
    localparam logic [7:0] OP_EW_FP16= 8'd3;
    localparam logic [7:0] OP_EW_INT = 8'd4;
    localparam logic [7:0] OP_FDIV   = 8'd5;
    localparam logic [7:0] OP_MAX    = 8'd5;

    // ---- engine slot index the dispatcher routes each OP to --------------
    // A slot maps 1:1 onto a bundle in the job bus. -1 means "not routable here".
    // The top binds slot -> concrete engine; this module only needs the index.
    localparam int SLOT_NONE = -1;

    // ---- control page register offsets (page-relative, rk_job_control shape)
    localparam logic [31:0] R_DEVICE_ID  = 32'h00;
    localparam logic [31:0] R_ABI        = 32'h04;
    localparam logic [31:0] R_STATUS     = 32'h08;
    localparam logic [31:0] R_COMMAND    = 32'h0c;
    localparam logic [31:0] R_OP         = 32'h10;
    localparam logic [31:0] R_CMD_ADDR   = 32'h14;
    localparam logic [31:0] R_CMD_AMOUNT = 32'h18;
    localparam logic [31:0] R_TAG        = 32'h1c;
    localparam logic [31:0] R_RES_TAG    = 32'h20;
    localparam logic [31:0] R_RES_TASKS  = 32'h24;
    localparam logic [31:0] R_RES_CODE   = 32'h28;
    localparam logic [31:0] R_RES_ENGINE = 32'h2c;
    localparam logic [31:0] R_ENG_CODE   = 32'h30;
    localparam logic [31:0] R_PAGE_INDEX = 32'h34;

    localparam logic [31:0] DEVICE_ID = 32'h524b4f50;  // "RKOP" -- op dispatch page
    localparam logic [31:0] ABI_VERSION = 32'h0001_0000;

    // ---- register file ---------------------------------------------------
    logic        have_aw, have_w, bvalid, rvalid;
    logic [31:0] write_address, write_data;
    logic [2:0]  write_prot;
    logic [3:0]  write_strobe;
    logic [7:0]  op_q;
    logic [31:0] cmd_addr_q, cmd_amount_q, tag_q;
    logic [31:0] page_index_q, job_page_index_q;
    logic        have_op_q, have_addr_q, have_amount_q;

    logic        busy_q;
    logic [2:0]  eng_sel_q;      // which slot is running (0..NENGINES-1)
    logic [7:0]  op_q_running;   // OP being executed (for completion checks)

    logic        err_q;
    logic [7:0]  err_code_q, eng_code_q;
    logic [31:0] res_tag_q, res_tasks_q;
    logic [7:0]  res_engine_q;
    logic        done_q;

    logic        launch_pending_q;  // start handshake in flight
    logic [31:0] start_wait_q;   // watchdog for an engine refusing to start
    logic [31:0] job_wait_q;     // watchdog for an engine that never completes

    // ---- OP -> slot routing (THE dispatcher decision) ---------------------
    // This is deliberately a pure, fully-specified function of OP. Anything
    // outside 0..OP_MAX maps to SLOT_NONE and is refused with code 0x01.
    function automatic int slot_for_op(input logic [7:0] op);
        begin
            slot_for_op = SLOT_NONE;
            case (op)
                OP_CONV:    slot_for_op = 0;
                OP_GEMM:    slot_for_op = 1;
                OP_EW_FP16: slot_for_op = 2;
                OP_EW_INT:  slot_for_op = 3;
                OP_POOL:    slot_for_op = 4;
                OP_FDIV:    slot_for_op = 5;
                default:    slot_for_op = SLOT_NONE;
            endcase
        end
    endfunction

    // Slot indices are constants, so the range check is a compile-time property
    // of the routing table rather than a wish: if NENGINES is reduced below the
    // highest slot the dispatcher would route to, that slot is reported as
    // unroutable (code 0x04) instead of driving a non-existent bundle.
    function automatic logic slot_is_present(input int slot);
        begin
            slot_is_present = (slot != SLOT_NONE) && (slot < NENGINES);
        end
    endfunction

    // ---- AXI4-Lite slave (single outstanding transaction) -----------------
    assign s_axil_awready = rst_n && !have_aw && !bvalid;
    assign s_axil_wready  = rst_n && !have_w  && !bvalid;
    assign s_axil_arready = rst_n && !rvalid;
    assign s_axil_bvalid  = rst_n && bvalid;
    assign s_axil_rvalid  = rst_n && rvalid;

    wire writable = !busy_q;      // no descriptor edit mid-flight

    // Status word layout (documented, not incidental):
    //   [0] busy          [1] done(sticky until clear)  [2] error(sticky)
    //   [3] have_op       [4] have_addr  [5] have_amount
    //   [6] error bit (alias of [2], for drivers that read one sticky bit)
    //   [15:8] error_code
    // Exactly 32 bits: 16 + 8 + 8. (Counted explicitly; an earlier attempt
    // produced 34/35 bits because the flag field was miscounted.)
    //   [31:16] zero, [15:8] error_code,
    //   [7] err_q, [6] err_q alias, [5] done_q, [4] busy_q,
    //   [3] have_op_q, [2] have_addr_q, [1] have_amount_q, [0] reserved
    wire [31:0] status_word = {16'b0, err_code_q,
                               err_q, err_q, done_q, busy_q,
                               have_op_q, have_addr_q, have_amount_q,
                               1'b0};

    // ---- job bus drive ----------------------------------------------------
    // Address/amount go to EVERY slot verbatim (the selected one consumes them);
    // only the selected slot sees start_valid.
    for (genvar e = 0; e < NENGINES; e = e + 1) begin : g_bus
        assign eng_start_address[e*32 +: 32] = cmd_addr_q;
        assign eng_start_amount[e*32 +: 32] = cmd_amount_q;
    end
    assign eng_start_tag = tag_q;
    // Start is a handshake, not a level: assert until the engine takes it.
    assign eng_start_valid = launch_pending_q ? (NENGINES'(1) << eng_sel_q) : '0;

    // ---- sequencing -------------------------------------------------------
    // (launch_pending_q drives eng_start_valid above, so it is declared earlier
    // in the original ordering; kept here for readability.)
    int         sel_slot;         // combinational routing result

    always_comb begin
        sel_slot = slot_for_op(op_q);
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            have_aw <= 1'b0; have_w <= 1'b0; bvalid <= 1'b0; rvalid <= 1'b0;
            write_address <= '0; write_data <= '0; write_prot <= '0; write_strobe <= '0;
            s_axil_bresp <= 2'b00; s_axil_rresp <= 2'b00; s_axil_rdata <= 32'h0;
            op_q <= 8'd0; cmd_addr_q <= 32'd0; cmd_amount_q <= 32'd0; tag_q <= 32'd0;
            page_index_q <= 32'd0; job_page_index_q <= 32'd0;
            have_op_q <= 1'b0; have_addr_q <= 1'b0; have_amount_q <= 1'b0;
            busy_q <= 1'b0; eng_sel_q <= 3'd0; op_q_running <= 8'd0;
            launch_pending_q <= 1'b0;
            err_q <= 1'b0; err_code_q <= 8'd0; eng_code_q <= 8'd0;
            res_tag_q <= 32'd0; res_tasks_q <= 32'd0; res_engine_q <= 8'd0;
            done_q <= 1'b0;
            start_wait_q <= 32'd0; job_wait_q <= 32'd0;
        end else begin
            if (s_axil_bvalid && s_axil_bready) bvalid <= 1'b0;
            if (s_axil_rvalid && s_axil_rready) rvalid <= 1'b0;

            if (s_axil_awvalid && s_axil_awready) begin
                have_aw <= 1'b1; write_address <= s_axil_awaddr;
                write_prot <= s_axil_awprot;
            end
            if (s_axil_wvalid && s_axil_wready) begin
                have_w <= 1'b1; write_data <= s_axil_wdata;
                write_strobe <= s_axil_wstrb;
            end

            // ---------------- write decode ----------------
            if (have_aw && have_w && !bvalid) begin
                have_aw <= 1'b0; have_w <= 1'b0; bvalid <= 1'b1;
                s_axil_bresp <= 2'b00;
                if (write_prot != 3'b000 || write_strobe != 4'hf) begin
                    s_axil_bresp <= 2'b10;
                end else begin
                    case (write_address)
                        R_COMMAND: begin
                            if (write_data == 32'd1) begin
                                // SUBMIT. Validate fail-closed BEFORE starting.
                                if (busy_q) begin
                                    // Refused: report SLVERR, not OKAY.
                                    s_axil_bresp <= 2'b10;
                                    err_q <= 1'b1; err_code_q <= 8'd5;
                                end else if (!have_op_q || !have_addr_q || !have_amount_q) begin
                                    err_q <= 1'b1; err_code_q <= 8'd1; // incomplete desc
                                end else if (op_q > OP_MAX) begin
                                    // Unknown OP: explicit refusal, by name.
                                    err_q <= 1'b1; err_code_q <= 8'd1;
                                end else if (cmd_amount_q == 32'd0) begin
                                    err_q <= 1'b1; err_code_q <= 8'd2;
                                end else if (cmd_addr_q[1:0] != 2'b00) begin
                                    err_q <= 1'b1; err_code_q <= 8'd3;
                                end else if (!slot_is_present(sel_slot)) begin
                                    err_q <= 1'b1; err_code_q <= 8'd4;
                                end else if ((op_q == OP_POOL) &&
                                             (page_index_q >= 32'(POOL_PAGES))) begin
                                    err_q <= 1'b1; err_code_q <= 8'd9;
                                end else if ((op_q != OP_POOL) &&
                                             (page_index_q != 32'd0)) begin
                                    err_q <= 1'b1; err_code_q <= 8'd10;
                                end else if (eng_busy[3'(sel_slot)]) begin
                                    // The engine is already running someone
                                    // else's job: this build allows one job at
                                    // a time, so refuse explicitly.
                                    err_q <= 1'b1; err_code_q <= 8'd5;
                                end else begin
                                    // ACCEPT: latch the chosen engine and launch.
                                    busy_q <= 1'b1;
                                    eng_sel_q <= 3'(sel_slot);
                                    op_q_running <= op_q;
                                    job_page_index_q <= page_index_q;
                                    launch_pending_q <= 1'b1;
                                    err_q <= 1'b0; err_code_q <= 8'd0;
                                    eng_code_q <= 8'd0; done_q <= 1'b0;
                                    res_tag_q <= 32'd0; res_tasks_q <= 32'd0;
                                    res_engine_q <= 8'(sel_slot);
                                    start_wait_q <= 32'd0; job_wait_q <= 32'd0;
                                end
                            end else if (write_data == 32'd2) begin
                                // CLEAR the completed result and its error bit.
                                // Refused while busy: a driver must not clear a
                                // result out from under a running job.
                                if (busy_q) begin
                                    s_axil_bresp <= 2'b10;
                                end else begin
                                    err_q <= 1'b0; err_code_q <= 8'd0;
                                    eng_code_q <= 8'd0; done_q <= 1'b0;
                                    res_tag_q <= 32'd0; res_tasks_q <= 32'd0;
                                    res_engine_q <= 8'd0;
                                    have_op_q <= 1'b0; have_addr_q <= 1'b0;
                                    have_amount_q <= 1'b0;
                                    op_q <= 8'd0; cmd_addr_q <= 32'd0;
                                    cmd_amount_q <= 32'd0; tag_q <= 32'd0;
                                    page_index_q <= 32'd0; job_page_index_q <= 32'd0;
                                end
                            end else begin
                                // Any other COMMAND value is an explicit refusal,
                                // never a silent no-op (AGENTS.md).
                                s_axil_bresp <= 2'b10;
                                err_q <= 1'b1; err_code_q <= 8'd1;
                            end
                        end
                        R_OP: begin
                            if (writable) begin
                                op_q <= write_data[7:0];
                                // A value above OP_MAX stays latched so SUBMIT can
                                // refuse it explicitly by name (code 0x01), rather
                                // than being clamped to a valid op here.
                                have_op_q <= 1'b1;
                            end else s_axil_bresp <= 2'b10;
                        end
                        R_CMD_ADDR: begin
                            if (writable) begin
                                cmd_addr_q <= write_data; have_addr_q <= 1'b1;
                            end else s_axil_bresp <= 2'b10;
                        end
                        R_CMD_AMOUNT: begin
                            if (writable) begin
                                cmd_amount_q <= write_data; have_amount_q <= 1'b1;
                            end else s_axil_bresp <= 2'b10;
                        end
                        R_TAG: begin
                            if (writable) tag_q <= write_data;
                            else s_axil_bresp <= 2'b10;
                        end
                        R_PAGE_INDEX: begin
                            if (writable) page_index_q <= write_data;
                            else s_axil_bresp <= 2'b10;
                        end
                        R_DEVICE_ID, R_ABI, R_STATUS, R_RES_TAG, R_RES_TASKS,
                        R_RES_CODE, R_RES_ENGINE, R_ENG_CODE: begin
                            s_axil_bresp <= 2'b10;   // read-only
                        end
                        default: s_axil_bresp <= 2'b11;
                    endcase
                end
            end

            // ---------------- read decode ----------------
            if (s_axil_arvalid && s_axil_arready) begin
                rvalid <= 1'b1; s_axil_rresp <= 2'b00; s_axil_rdata <= 32'h0;
                if (s_axil_arprot != 3'b000) s_axil_rresp <= 2'b10;
                else case (s_axil_araddr)
                    R_DEVICE_ID:  s_axil_rdata <= DEVICE_ID;
                    R_ABI:        s_axil_rdata <= ABI_VERSION;
                    R_STATUS:     s_axil_rdata <= status_word;
                    R_OP:         s_axil_rdata <= {24'b0, op_q};
                    R_CMD_ADDR:   s_axil_rdata <= cmd_addr_q;
                    R_CMD_AMOUNT: s_axil_rdata <= cmd_amount_q;
                    R_TAG:        s_axil_rdata <= tag_q;
                    R_RES_TAG:    s_axil_rdata <= res_tag_q;
                    R_RES_TASKS:  s_axil_rdata <= res_tasks_q;
                    R_RES_CODE:   s_axil_rdata <= {24'b0, err_code_q};
                    R_RES_ENGINE: s_axil_rdata <= {24'b0, res_engine_q};
                    R_ENG_CODE:   s_axil_rdata <= {24'b0, eng_code_q};
                    R_PAGE_INDEX: s_axil_rdata <= page_index_q;
                    R_COMMAND:    s_axil_rresp <= 2'b10;   // write-only
                    default:      s_axil_rresp <= 2'b11;
                endcase
            end

            // ---------------- launch / completion ----------------
            if (launch_pending_q && eng_start_ready[eng_sel_q]) begin
                launch_pending_q <= 1'b0;
            end

            if (busy_q && launch_pending_q) begin
                // Watchdog: an engine that never asserts start_ready is a
                // configuration error, not a hang we may ignore.
                if (start_wait_q >= 32'(START_TIMEOUT_CYCLES)) begin
                    busy_q <= 1'b0; launch_pending_q <= 1'b0;
                    err_q <= 1'b1; err_code_q <= 8'd6;
                end else begin
                    start_wait_q <= start_wait_q + 32'd1;
                end
            end

            if (busy_q && !launch_pending_q) begin
                // Sanity: the slot that reports completion must be the slot the
                // dispatcher routed this OP to. If the wiring ever disagrees,
                // that is a configuration error, not a silent success.
                if (slot_is_present(slot_for_op(op_q_running)) &&
                    (slot_for_op(op_q_running) != int'(eng_sel_q))) begin
                    busy_q <= 1'b0; done_q <= 1'b1;
                    err_q <= 1'b1; err_code_q <= 8'd4;
                end else if (eng_error[eng_sel_q]) begin
                    busy_q <= 1'b0; done_q <= 1'b1;
                    err_q <= 1'b1; err_code_q <= 8'd7;
                    eng_code_q <= eng_error_code[eng_sel_q*8 +: 8];
                    res_tag_q <= tag_q;
                    res_tasks_q <= eng_completed_tasks[eng_sel_q*32 +: 32];
                    res_engine_q <= 8'(eng_sel_q);
                end else if (eng_done[eng_sel_q]) begin
                    busy_q <= 1'b0; done_q <= 1'b1;
                    res_tag_q <= tag_q;
                    res_tasks_q <= eng_completed_tasks[eng_sel_q*32 +: 32];
                    res_engine_q <= 8'(eng_sel_q);
                end else if (job_wait_q >= 32'(JOB_TIMEOUT_CYCLES)) begin
                    busy_q <= 1'b0; done_q <= 1'b1;
                    err_q <= 1'b1; err_code_q <= 8'd8;
                    res_engine_q <= 8'(eng_sel_q);
                end else begin
                    job_wait_q <= job_wait_q + 32'd1;
                end
            end
        end
    end

    // ---- outputs ----------------------------------------------------------
    assign busy = busy_q;
    assign done = done_q;
    assign error = err_q;
    assign error_code = err_code_q;
    assign engine_error_code = eng_code_q;
    assign result_tag = res_tag_q;
    assign result_tasks = res_tasks_q;
    assign result_engine = res_engine_q;
    assign job_page_index = job_page_index_q;
    assign irq = rst_n && (done_q || err_q);
endmodule
