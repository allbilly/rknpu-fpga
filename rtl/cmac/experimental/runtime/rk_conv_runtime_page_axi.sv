// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Image-A S1 page: AXI4-Lite control page + raw-QWORD capture + runtime engine.
//
// ADDITIVE experimental file (task-13/S1). Instantiates the unchanged
// rk_conv_runtime_core (parameterised core). Execution boundary:
// the page fetches exactly START_AMOUNT little-endian QWORDs from the shared
// window through its memory master and drives them unchanged into
// cmd_valid/cmd_data/cmd_last; no field rewriting and no CPU fix-ups.
//
// Family selection: 52/54-QWORD streams feed the FP16 runtime core; the
// 70-QWORD INT8 layout feeds rk_conv_int8_decode + rk_conv_int8_engine. The
// selected decoder validates every raw word and field; the inactive path sees
// no valid beats.
//
// ABI (byte offsets, AXI4-Lite):
//   0x000 R  DEVICE_ID     0x524B4356 ("RKCV")
//   0x004 R  ABI_VERSION   0x00010000
//   0x008 R  STATUS        [0] busy [1] done [2] error [3] cmd_ready
//                          [15:8] error_code [23:16] cmd_ready/obs
//   0x00C W  COMMAND       bit0 = start (ignored while busy);
//                          bit1 = acknowledge/clear (DONE/ERR -> IDLE)
//   0x010 RW START_ADDRESS shared-window byte address of the QWORD stream
//   0x014 RW START_AMOUNT  number of 64-bit command words: 52/54 (FP16
//                          conv-simple) or 70 (the INT8 layout)
//   0x018 RW JOB_TAG
//   0x01C R  RESULT        [0] done [1] error [7:2] status_code
//                          [15:8] completed_tasks
//   0x020 R  OBSERVATION   [7:0] taps [15:8] core_error_code [24:16] atoms
//                          [31] fp16
//   0x024 R  INPUT_BYTES   0x028 R WEIGHT_BYTES   0x02C R OUTPUT_BYTES
//   0x030 R  JOB_TAG_RD
module rk_conv_runtime_page_axi (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        page_cancel,
    // Shared-memory readiness from the top's arbitration, mirrored into STATUS[4].
    input  logic        memory_ready,
    // AXI4-Lite slave
    input  logic [15:0] s_axil_awaddr,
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
    input  logic [15:0] s_axil_araddr,
    input  logic [2:0]  s_axil_arprot,
    input  logic        s_axil_arvalid,
    output logic        s_axil_arready,
    output logic [31:0] s_axil_rdata,
    output logic [1:0]  s_axil_rresp,
    output logic        s_axil_rvalid,
    input  logic        s_axil_rready,
    // Memory master into the merged-image arbiter (shared 64 KiB window)
    output logic        mem_req_valid,
    input  logic        mem_req_ready,
    output logic        mem_req_write,
    output logic [31:0] mem_req_addr,
    output logic [15:0] mem_req_wdata,
    input  logic        mem_rsp_valid,
    output logic        mem_rsp_ready,
    input  logic [15:0] mem_rsp_rdata,
    input  logic        mem_rsp_error,
    // Page status to the merged top
    output logic        page_busy,
    output logic        page_done,
    output logic        page_error,
    output logic [7:0]  page_error_code,
    // FINDING 6 (2026-11-13): the real completed-task count, not a constant.
    // This page already latches it into `result_q[15:8]` (:389); it simply had
    // no port, so the unified top had to invent `32'd1` for every slot.
    output logic [31:0] completed_tasks
);

    // AXI4-Lite protection signals are accepted for interface compatibility
    // with the merged page bus and are intentionally unused (the page serves
    // only its own 4 KiB control window; data traffic uses mem_*).
    wire unused_prot = s_axil_awprot[0] | s_axil_arprot[0];
    localparam logic [31:0] DEVICE_ID   = 32'h524B_4356;
    localparam logic [31:0] ABI_VERSION = 32'h0001_0000;
    // INT8 family (2026-11-13): the quantized captures carry 70 QWORDs -- the
    // same 50-word CNA body as the 52-word family with 17 registers spliced in
    // (CNA_PAD_CON0/1, the batch-scale ALU block, BS_OW_OP, OUT_CVT_*,
    // RDMA bias/weight) plus a 2-word preamble and 1 padding word. Measured in
    // build/unified-image/int8_stream_alignment.json. 54 refused those streams
    // at the submit gate before any datapath question was asked.
    localparam int unsigned MAX_CMDS    = 70;

    // ---- engine -------------------------------------------------------
    logic        eng_rst_n;
    logic        cmd_valid, cmd_ready, cmd_last;
    logic        core_cmd_ready, int8_cmd_ready;
    logic [63:0] cmd_data;
    logic        core_busy, core_ack, core_frame_done, core_done, core_error;
    logic [7:0]  core_error_code;
    logic        core_mem_req_valid, core_mem_req_ready, core_mem_req_write;
    logic [31:0] core_mem_req_addr;
    logic [15:0] core_mem_req_wdata;
    logic        core_mem_rsp_valid, core_mem_rsp_ready;
    logic [15:0] core_mem_rsp_rdata;
    logic        core_mem_rsp_error;
    logic [31:0] d_in_base, d_w_base, d_out_base;
    logic [31:0] d_in_bytes, d_w_bytes, d_out_bytes;
    logic [8:0]  d_atoms;
    logic [7:0]  d_taps;
    logic        d_fp16;

    // ---- INT8 family (Stage 3b) --------------------------------------
    // The family is selected by the declared stream length: the FP16
    // conv-simple sources are 52 or 54 QWORDs, the quantized captures are the
    // 70-QWORD INT8 layout. The selected decoder still validates every raw
    // word, tag, field and the cmd_last position; no field is rewritten here.
    logic        int8_family_q;
    logic        int8_launched_q;
    logic        int8_start;
    logic        int8_cfg_valid, int8_cfg_ready;
    logic        int8_dec_error;
    logic [7:0]  int8_dec_code;
    logic        int8_depthwise;
    logic [5:0]  int8_in_h, int8_in_w, int8_out_h, int8_out_w;
    logic [6:0]  int8_in_c, int8_out_c, int8_groups;
    logic [2:0]  int8_kernel;
    logic [31:0] int8_input_base, int8_weight_base, int8_bias_base;
    logic [31:0] int8_output_base;
    logic [31:0] int8_cvt_offset, int8_cvt_scale, int8_cvt_shift;
    logic [31:0] int8_bs_cfg, int8_bs_ow, int8_surface_add, int8_dst_stride;
    logic [31:0] int8_rdma_mode;
    logic [7:0]  int8_pc_op;
    logic        int8_busy, int8_done, int8_error;
    logic [7:0]  int8_error_code;
    logic        int8_mem_req_valid, int8_mem_req_ready, int8_mem_req_write;
    logic [31:0] int8_mem_req_addr;
    logic [15:0] int8_mem_req_wdata;
    logic        int8_mem_rsp_valid, int8_mem_rsp_ready;
    logic [15:0] int8_mem_rsp_rdata;

    // The unified conv page keeps the C32 input-reduction width (the READY C32
    // corpus case needs IC=32) with the K dimension right-sized to 8: d_kernels
    // maxes at 8 for OC<=32 (4 c1-blocks x 8), both output stages consume
    // exactly 8 CACC values per frame (cacc_values[255:0]), and the frozen donor
    // (rk_cmac_array_datapath.sv:39) legalises only K in {8,16}. K16 carried 8
    // permanently-masked lanes (~145K LUTs) that made the page miss K480.
    rk_conv_runtime_core #(.ATOMIC_C(32), .ATOMIC_K(8)) core (
        .clk, .rst_n(eng_rst_n),
        .cmd_valid(cmd_valid && !int8_family_q), .cmd_ready(core_cmd_ready),
        .cmd_data, .cmd_last,
        .busy(core_busy), .acknowledged(core_ack),
        .frame_done(core_frame_done), .done(core_done), .error(core_error),
        .error_code(core_error_code),
        .mem_req_valid(core_mem_req_valid), .mem_req_ready(core_mem_req_ready),
        .mem_req_write(core_mem_req_write), .mem_req_addr(core_mem_req_addr),
        .mem_req_wdata(core_mem_req_wdata),
        .mem_rsp_valid(core_mem_rsp_valid), .mem_rsp_ready(core_mem_rsp_ready),
        .mem_rsp_rdata(core_mem_rsp_rdata),
        .mem_rsp_error(core_mem_rsp_error),
        .config_input_base(d_in_base), .config_weight_base(d_w_base),
        .config_output_base(d_out_base),
        .input_bytes(d_in_bytes), .weight_bytes(d_w_bytes),
        .output_bytes(d_out_bytes),
        .obs_total_atoms(d_atoms), .obs_taps(d_taps),
        .obs_output_fp16(d_fp16));

    // INT8 command decoder: the same raw QWORD stream is the boundary; this
    // decoder validates the 70-word canonical layout and yields the geometry,
    // bias pointer and requant fields for the integer engine.
    rk_conv_int8_decode int8_decoder (
        .clk, .rst_n(eng_rst_n),
        .cmd_valid(cmd_valid && int8_family_q), .cmd_ready(int8_cmd_ready),
        .cmd_data, .cmd_last,
        .config_valid(int8_cfg_valid), .config_ready(int8_cfg_ready),
        .error(int8_dec_error), .error_code(int8_dec_code),
        .cfg_depthwise(int8_depthwise),
        .cfg_in_h(int8_in_h), .cfg_in_w(int8_in_w), .cfg_in_c(int8_in_c),
        .cfg_out_h(int8_out_h), .cfg_out_w(int8_out_w),
        .cfg_out_c(int8_out_c),
        .cfg_kernel(int8_kernel), .cfg_groups(int8_groups),
        .cfg_input_base(int8_input_base), .cfg_weight_base(int8_weight_base),
        .cfg_bias_base(int8_bias_base), .cfg_output_base(int8_output_base),
        .cfg_out_cvt_offset(int8_cvt_offset),
        .cfg_out_cvt_scale(int8_cvt_scale),
        .cfg_out_cvt_shift(int8_cvt_shift),
        .cfg_bs_cfg(int8_bs_cfg), .cfg_bs_ow_cfg(int8_bs_ow),
        .cfg_surface_add(int8_surface_add),
        .cfg_dst_stride(int8_dst_stride),
        .cfg_rdma_feature_mode(int8_rdma_mode),
        .cfg_pc_op_enable(int8_pc_op)
    );

    // Integer MAC/bias/requant engine behind the page's 16-bit handshake.
    rk_conv_int8_engine int8_engine (
        .clk, .rst_n(eng_rst_n), .start(int8_start),
        .cfg_depthwise(int8_depthwise),
        .cfg_in_h(int8_in_h), .cfg_in_w(int8_in_w), .cfg_in_c(int8_in_c),
        .cfg_out_h(int8_out_h), .cfg_out_w(int8_out_w),
        .cfg_out_c(int8_out_c), .cfg_kernel(int8_kernel),
        .cfg_input_base(int8_input_base), .cfg_weight_base(int8_weight_base),
        .cfg_bias_base(int8_bias_base), .cfg_output_base(int8_output_base),
        .busy(int8_busy), .done(int8_done), .error(int8_error),
        .error_code(int8_error_code),
        .mem_req_valid(int8_mem_req_valid),
        .mem_req_ready(int8_mem_req_ready),
        .mem_req_write(int8_mem_req_write),
        .mem_req_addr(int8_mem_req_addr),
        .mem_req_wdata(int8_mem_req_wdata),
        .mem_rsp_valid(int8_mem_rsp_valid),
        .mem_rsp_ready(int8_mem_rsp_ready),
        .mem_rsp_rdata(int8_mem_rsp_rdata),
        .mem_rsp_error(mem_rsp_error)
    );

    // ---- page registers ----------------------------------------------
    logic [31:0] reg_start_address, reg_start_amount, reg_job_tag;
    logic [31:0] result_q;
    logic [31:0] obs_q, input_bytes_q, weight_bytes_q, output_bytes_q;
    logic        start_pulse;
    logic        ack_pulse;   // COMMAND[1]: clear DONE/ERR, never a launch

    // ---- sequencer state ---------------------------------------------
    typedef enum logic [2:0] {IDLE, FETCH_REQ, FETCH_RSP, STREAM, RUN, DONE, ERR}
        page_state_t;
    page_state_t st_q;
    logic [63:0] capture [0:MAX_CMDS-1];
    // 7 bits: MAX_CMDS is 70, and a 6-bit index wraps at 64.
    logic [6:0]  fetch_idx, stream_idx, last_index_q;
    logic [31:0] fetch_addr, amount_q;
    // A command word is 64 bits and the memory master port is 16 bits wide (one
    // halfword per beat), so every QWORD needs FOUR beats. The previous form
    // used a single `fetch_hi` flag and captured only two halfwords (32 bits),
    // silently dropping the upper word of every command; the S1 contract bench
    // now catches that (cmd[0] arrived as 0000_0000_1234_cafe instead of
    // a500_5a00_1234_cafe).
    logic [1:0]  fetch_beat;
    logic [63:0] fetch_acc;

    assign page_busy = (st_q == FETCH_REQ) || (st_q == FETCH_RSP) ||
                       (st_q == STREAM) || (st_q == RUN);
    assign page_done  = (st_q == DONE);

    // Job-level status for either family. The selected engine owns the done /
    // error meaning; the INT8 decoder's own error is a job error as well.
    wire        job_busy;
    wire        job_done;
    wire        job_error;
    wire [7:0]  job_error_code;
    assign job_busy  = int8_family_q ? int8_busy : core_busy;
    assign job_done  = int8_family_q ? int8_done : core_done;
    assign job_error = int8_family_q ? (int8_error || int8_dec_error)
                                     : core_error;
    assign job_error_code = int8_family_q
        ? (int8_error ? int8_error_code : int8_dec_code) : core_error_code;

    assign page_error = (st_q == ERR) || job_error || page_cancel;
    // FINDING 6: expose the already-latched task count.
    assign completed_tasks = {24'd0, result_q[15:8]};

    assign page_error_code = page_cancel ? 8'd6 :
                             job_error   ? job_error_code : 8'd0;

    // The selected family receives the raw stream; the inactive decoder sees
    // no valid beats and cannot mutate state.
    assign cmd_ready = int8_family_q ? int8_cmd_ready : core_cmd_ready;
    // The INT8 decoder fires config_valid after the final QWORD. Latch the
    // one-cycle launch into the engine; config_ready then clears the decoder's
    // pending flag.
    assign int8_cfg_ready = (st_q == RUN) && int8_family_q &&
                            int8_cfg_valid && !int8_launched_q;
    assign int8_start = int8_cfg_ready;

    wire fetch_owns_mem = (st_q == FETCH_REQ);
    wire fp16_owns_mem  = !int8_family_q && ((st_q == STREAM) || (st_q == RUN));
    wire int8_owns_mem  = int8_family_q && (st_q == RUN);

    assign mem_req_valid = page_cancel ? 1'b0 :
                           fetch_owns_mem ? 1'b1 :
                           fp16_owns_mem  ? core_mem_req_valid :
                           int8_owns_mem  ? int8_mem_req_valid : 1'b0;
    assign mem_req_write = fetch_owns_mem ? 1'b0 :
                           fp16_owns_mem  ? core_mem_req_write :
                                            int8_mem_req_write;
    assign mem_req_addr  = fetch_owns_mem ? fetch_addr :
                           fp16_owns_mem  ? core_mem_req_addr :
                                            int8_mem_req_addr;
    assign mem_req_wdata = fp16_owns_mem ? core_mem_req_wdata :
                                           int8_mem_req_wdata;
    assign core_mem_req_ready = fp16_owns_mem && mem_req_ready;
    assign int8_mem_req_ready = int8_owns_mem && mem_req_ready;
    assign mem_rsp_ready = int8_owns_mem ? int8_mem_rsp_ready : 1'b1;
    assign core_mem_rsp_valid = fp16_owns_mem && mem_rsp_valid;
    assign core_mem_rsp_rdata = mem_rsp_rdata;
    assign core_mem_rsp_error = mem_rsp_error;
    assign int8_mem_rsp_valid = int8_owns_mem && mem_rsp_valid;
    assign int8_mem_rsp_rdata = mem_rsp_rdata;

    // INT8 observation values: logical operand/result extents in the packed
    // byte layouts the engine reads and writes (the capture buffers themselves
    // are over-allocated; these are the extents the datapath touches).
    wire [31:0] int8_input_bytes =
        32'(int8_in_h) * 32'(int8_in_w) * 32'(int8_in_c);
    wire [31:0] int8_weight_bytes = int8_depthwise
        ? 32'(int8_kernel) * 32'(int8_kernel) *
          32'((int8_out_c + 7'd15) >> 4) * 32'd16
        : 32'((int8_out_c + 7'd31) >> 5) * 32'(int8_kernel) *
          32'(int8_kernel) * 32'd512;
    wire [31:0] int8_output_bytes =
        32'(int8_groups) * 32'(int8_out_w) * 32'(int8_out_h) * 32'd16;
    wire [31:0] obs_in_bytes =
        int8_family_q ? int8_input_bytes : d_in_bytes;
    wire [31:0] obs_w_bytes =
        int8_family_q ? int8_weight_bytes : d_w_bytes;
    wire [31:0] obs_out_bytes =
        int8_family_q ? int8_output_bytes : d_out_bytes;
    wire [8:0] obs_atoms = int8_family_q
        ? 9'(int8_groups * int8_out_w * int8_out_h) : d_atoms;
    wire [7:0] obs_taps = int8_family_q
        ? 8'(int8_kernel * int8_kernel) : d_taps;
    wire obs_fp16 = int8_family_q ? 1'b0 : d_fp16;

    // ---- AXI4-Lite slave ---------------------------------------------
    logic [15:0] awaddr_q, araddr_q;
    logic        aw_pending, w_pending, ar_pending;
    logic [31:0] wdata_q;
    logic [31:0] status_word;

    // STATUS uses the authoritative LSB-anchored rk_job_control layout that
    // every other page in the images publishes (see docs/EW_INT_APERTURE_AUDIT.md
    // and docs/MERGED_INTEGRATION_NOTES.md):
    //   [0] can_submit, [1] active, [2] result_valid, [3] result_error,
    //   [4] memory_ready, [5] core_error, [6] core_busy,
    //   [10:8] fields_valid, [15:11] zero, [23:16] error_code, [31:24] zero.
    // Field widths must total 32: an earlier version concatenated 8+8+5+3+7
    // single bits = 31 bits, shifting every field one position left so that
    // memory_ready landed on [5] instead of [4] (caught by the merged scaffold
    // bench: STATUS read 0x381 while the page was idle with the port free).
    assign status_word = {
        8'd0,                                                // [31:24]
        (st_q == ERR || job_error) ? job_error_code : 8'd0,   // [23:16]
        5'd0,                                                // [15:11]
        3'b111,                                              // [10:8]
        1'b0,                                                // [7]   reserved
        job_busy,                                            // [6]
        job_error,                                           // [5]
        memory_ready,                                        // [4]
        (st_q == ERR || job_error),                          // [3]
        (st_q == DONE) && !job_error,                        // [2]
        page_busy,                                           // [1]
        (st_q == IDLE)                                       // [0]
    };

    function automatic logic [31:0] reg_read(input logic [15:0] addr);
        case (addr[7:0])
            8'h00: reg_read = DEVICE_ID;
            8'h04: reg_read = ABI_VERSION;
            8'h08: reg_read = status_word;
            // The START/doorbell registers must be READABLE: every other page
            // in the images round-trips its writable registers, and a write-only
            // register set breaks host verification (the merged scaffold bench
            // caught it: START_ADDRESS read back 0 after a successful write).
            8'h10: reg_read = reg_start_address;
            8'h14: reg_read = reg_start_amount;
            8'h18: reg_read = reg_job_tag;
            8'h1c: reg_read = result_q;
            8'h20: reg_read = obs_q;
            8'h24: reg_read = input_bytes_q;
            8'h28: reg_read = weight_bytes_q;
            8'h2c: reg_read = output_bytes_q;
            8'h30: reg_read = reg_job_tag;
            default: reg_read = 32'h0;
        endcase
    endfunction

    assign s_axil_awready = !s_axil_bvalid;
    assign s_axil_wready  = !s_axil_bvalid;
    assign s_axil_bresp   = 2'b00;
    assign s_axil_arready = !s_axil_rvalid;
    assign s_axil_rresp   = 2'b00;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            awaddr_q <= '0; araddr_q <= '0; wdata_q <= '0;
            aw_pending <= 1'b0; w_pending <= 1'b0; ar_pending <= 1'b0;
            s_axil_bvalid <= 1'b0; s_axil_rvalid <= 1'b0;
            s_axil_rdata <= '0;
            reg_start_address <= '0; reg_start_amount <= '0;
            reg_job_tag <= '0; start_pulse <= 1'b0; ack_pulse <= 1'b0;
        end else begin
            start_pulse <= 1'b0;
            ack_pulse <= 1'b0;
            // AW and W are independent channels and a host may assert both in
            // the same cycle. Buffer each one separately: the earlier version
            // applied the write only when aw_pending (a registered flag) was
            // already set, so a simultaneous AW+W lost its data and never
            // produced bvalid, deadlocking the AXI write (and the S1 contract
            // bench, which hung with no output).
            if (s_axil_awvalid && s_axil_awready) begin
                awaddr_q <= s_axil_awaddr; aw_pending <= 1'b1;
            end
            if (s_axil_wvalid && s_axil_wready) begin
                wdata_q <= s_axil_wdata; w_pending <= 1'b1;
            end
            if (aw_pending && w_pending) begin
                case (awaddr_q[7:0])
                    8'h0c: begin
                        start_pulse <= wdata_q[0];
                        ack_pulse   <= wdata_q[1];
                    end
                    8'h10: reg_start_address <= wdata_q;
                    8'h14: reg_start_amount  <= wdata_q;
                    8'h18: reg_job_tag       <= wdata_q;
                    default: begin end
                endcase
                aw_pending <= 1'b0; w_pending <= 1'b0;
                s_axil_bvalid <= 1'b1;
            end
            if (s_axil_bvalid && s_axil_bready) s_axil_bvalid <= 1'b0;
            // Read address: capture and return in the same cycle. The previous
            // form captured araddr_q and only read it on the NEXT cycle, so
            // reg_read() used a stale address (the first read of a sequence
            // returned the previous transaction's data or the reset value).
            if (s_axil_arvalid && s_axil_arready) begin
                s_axil_rdata  <= reg_read(s_axil_araddr);
                s_axil_rvalid <= 1'b1;
            end
            if (s_axil_rvalid && s_axil_rready) s_axil_rvalid <= 1'b0;
        end
    end

    // ---- page sequencer ----------------------------------------------
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st_q <= IDLE; eng_rst_n <= 1'b0;
            cmd_valid <= 1'b0; cmd_last <= 1'b0; cmd_data <= '0;
            fetch_idx <= '0; stream_idx <= '0; fetch_addr <= '0;
            amount_q <= '0; fetch_beat <= 2'd0; fetch_acc <= '0;
            last_index_q <= '0;
            int8_family_q <= 1'b0; int8_launched_q <= 1'b0;
            result_q <= '0; obs_q <= '0;
            input_bytes_q <= '0; weight_bytes_q <= '0; output_bytes_q <= '0;
        end else begin
            obs_q <= {obs_fp16, 6'd0, obs_atoms, job_error_code, obs_taps};
            input_bytes_q  <= obs_in_bytes;
            weight_bytes_q <= obs_w_bytes;
            output_bytes_q <= obs_out_bytes;
            cmd_valid <= 1'b0;

            if (page_cancel) begin
                st_q <= IDLE; eng_rst_n <= 1'b0; cmd_valid <= 1'b0;
                result_q <= {12'd0, 8'd0, 2'b00, 1'b0, 1'b1, 8'd6};
            end else begin
                case (st_q)
                    IDLE: begin
                        eng_rst_n <= 1'b0;
                        if (start_pulse) begin
                            // Family gate: the only legal conv-simple stream
                            // lengths are 52/54 QWORDs (FP16) and 70 QWORDs
                            // (the INT8 layout). Anything else is refused at
                            // submit (code 6) instead of being handed to a
                            // decoder that cannot match it.
                            if (((reg_start_amount == 32'd52) ||
                                 (reg_start_amount == 32'd54) ||
                                 (reg_start_amount == 32'd70)) &&
                                ((reg_start_address & 32'h7) == 32'd0) &&
                                (reg_start_address[31:16] == 16'd0)) begin
                                amount_q <= reg_start_amount;
                                // Stream boundary: 52 words -> index 50,
                                // 54 words -> index 53 (the proven leg A/B
                                // harness's CMD_LAST_INDEX).
                                // Stream boundary per family:
                                //   52 words -> cmd_last at index 50 (the
                                //     trailing QWORD is padding)
                                //   54/70 words -> cmd_last at the last index
                                last_index_q <= (reg_start_amount == 32'd52)
                                                ? 7'd50
                                                : (7'(reg_start_amount) - 7'd1);
                                int8_family_q <= (reg_start_amount == 32'd70);
                                int8_launched_q <= 1'b0;
                                fetch_addr <= reg_start_address;
                                fetch_idx <= '0; stream_idx <= '0;
                                fetch_beat <= 2'd0; fetch_acc <= '0;
                                st_q <= FETCH_REQ;
                            end else begin
                                result_q <= {12'd0, 8'd0, 2'b00, 1'b0,
                                             1'b1, 8'd6};
                                st_q <= ERR;
                            end
                        end
                    end
                    FETCH_REQ: if (mem_req_ready) st_q <= FETCH_RSP;
                    FETCH_RSP: if (mem_rsp_valid) begin
                        // Four 16-bit beats per 64-bit command word, little
                        // endian: the first beat is bits[15:0]. fetch_acc holds
                        // the lower three halfwords while the last one arrives.
                        fetch_addr <= fetch_addr + 32'd2;
                        // Little-endian assembly: beat 1 is bits[15:0], beat 2
                        // bits[31:16], beat 3 bits[47:32], beat 4 bits[63:48].
                        // The earlier version PREPENDED each halfword, which put
                        // beat 1 in bits[63:48] and reversed every command word
                        // (the contract bench only matched because it compared
                        // whole words with the same reversal; the 52-QWORD
                        // conv-simple family then failed decoder family
                        // detection with code 3).
                        if (fetch_beat != 2'd3) begin
                            // Place this halfword at (16 * beat) within the word.
                            fetch_acc <= fetch_acc |
                                          (64'(mem_rsp_rdata) << (16 * fetch_beat));
                            fetch_beat <= fetch_beat + 2'd1;
                            st_q <= FETCH_REQ;
                        end else begin
                            fetch_beat <= 2'd0;
                            fetch_acc <= '0;
                            capture[fetch_idx] <= fetch_acc |
                                                  (64'(mem_rsp_rdata) << 48);
                            if ((fetch_idx + 7'd1) == 7'(amount_q)) begin
                                eng_rst_n <= 1'b1;
                                stream_idx <= '0;
                                st_q <= STREAM;
                            end else begin
                                fetch_idx <= fetch_idx + 1;
                                st_q <= FETCH_REQ;
                            end
                        end
                    end
                    STREAM: begin
                        // Present (data, last, valid) TOGETHER and hold them
                        // until the engine accepts the beat. The earlier form
                        // registered data+last one cycle and cleared valid via a
                        // separate branch, so the engine could sample a previous
                        // word or a stale `cmd_last`; that surfaced as decoder
                        // code 3 (cmd_last asserted on the wrong word) for the
                        // 52-QWORD family.
                        //
                        // `cmd_last` is a FRAMING MARKER, not the end of the
                        // transfer. It is asserted at index 50 (52-word family)
                        // or 53 (54-word family); the decoder validates it
                        // against exactly that position. But the decoder only
                        // leaves its STREAM state when it FIRES the word at
                        // index 51 (52 family) / 53 (54 family), so the 52-word
                        // family carries a trailing zero PADDING word at index
                        // 51 that must also be delivered.
                        //
                        // Leaving STREAM on `cmd_last` therefore UNDER-SENDS the
                        // 52-word family by one word: the page jumped to RUN at
                        // index 50, never delivered word 51, and the decoder sat
                        // in STREAM at word_index_q=51 with busy=1 forever. The
                        // job reported `active=1 valid=0 err=0` and hung — the
                        // silent-hang defect recorded in
                        // build/merged-image/RUNTIME_CONV_DEFECT_1x1C1_20261112.md.
                        // The 54-word family was unaffected only because its
                        // marker index (53) happens to be its final word.
                        //
                        // Correct condition: stream EVERY captured word and
                        // leave STREAM after the last one is accepted. A
                        // decoder error (either family) terminates the stream
                        // immediately and moves the page to its acknowledged
                        // ERR state instead of leaving it in STREAM.
                        if (job_error) begin
                            st_q <= ERR;
                        end else if (!cmd_valid && (stream_idx < amount_q)) begin
                            cmd_data <= capture[stream_idx];
                            cmd_last <= (stream_idx == last_index_q);
                            cmd_valid <= 1'b1;
                        end else if (cmd_valid && cmd_ready) begin
                            cmd_valid <= 1'b0;
                            stream_idx <= stream_idx + 1;
                            if ((stream_idx + 7'd1) == 7'(amount_q)) st_q <= RUN;
                        end
                    end
                    RUN: begin
                        if (int8_cfg_ready) int8_launched_q <= 1'b1;
                        if (job_done || job_error) begin
                            result_q <= 32'd0;
                            result_q[0] <= job_done;
                            result_q[1] <= job_error;
                            result_q[15:8] <= (job_done && !job_error)
                                              ? 8'd1 : 8'd0;
                            if (job_error) st_q <= ERR;
                            else st_q <= DONE;
                        end
                    end
                    // COMMAND=2 is the generic acknowledge/clear used by
                    // the dispatcher sequencer (same ABI as rk_job_control /
                    // rk_cmac_job_control). Without it a reused page stayed in
                    // DONE and the single following START only cleared DONE,
                    // so the second conv job never launched (dispatcher code 8).
                    DONE: if (ack_pulse || start_pulse) st_q <= IDLE;
                    ERR:  if (ack_pulse || start_pulse) begin
                        eng_rst_n <= 1'b0; st_q <= IDLE;
                    end
                    default: st_q <= IDLE;
                endcase
            end
        end
    end
endmodule
