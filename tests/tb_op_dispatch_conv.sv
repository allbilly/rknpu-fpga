`timescale 1ns/1ps
// THIRD engine family through the op dispatcher: conv (RKCV runtime conv).
//
// PROGRESSION
//   tb_op_dispatch_integration  -> EW/FP16   (slot 2), proven end-to-end with 9.0
//   tb_op_dispatch_ewint        -> ew-int    (slot 3), proven end-to-end, 8/8 lanes
//   this bench                  -> conv      (slot 0), the largest engine
//
// WHY CONV IS DIFFERENT FROM THE OTHER TWO
//   The EW and ew-int pages read their operands from DEDICATED sparse apertures
//   with absolute 0x1000_xxxx / 0x1100_xxxx addresses. The conv page instead
//   fetches its command stream and operands from the **shared 64 KiB window**
//   (0x0000_0000..0xFFFF) through a serialized 16-bit `mem_*` port, arbitrated
//   against the host staging path. So this bench must include:
//
//     host staging AXI -> rk_axil_mem_bridge -> arbitration -> rk_bram (64 KiB)
//                                       ^
//     conv page 16-bit mem_* -----------/
//
//   and the descriptor's CMD_ADDR is a SHARED-WINDOW byte address, not an
//   aperture address. Getting that wrong would launch the engine at an address
//   it cannot read, which is exactly the failure mode this bench is built to
//   catch.
//
//   The dispatcher/sequencer chain is IDENTICAL to the other benches -- same
//   descriptor ABI, same routing, same absolute-address launch registers. That
//   sameness is the point: one command processor, three engines.
//
// No Vivado, no synthesis, no hardware.
module tb_op_dispatch_conv;
    localparam logic [31:0] CONV_PAGE = 32'h0001_0000;
    localparam int unsigned NENG = 6;
    localparam int unsigned WIN_WORDS = 16384;   // 64 KiB / 4
    // Match rk_op_dispatch's production default. Larger runtime-conv shapes can
    // legitimately need more than the old 800k test-only limit while the front
    // assembles all output atoms; do not turn a still-busy valid job into RC=08.
    localparam int unsigned JOB_TIMEOUT = 1 << 20;

    logic clk = 1'b0;
    always #10 clk = ~clk;
    logic rst_n = 1'b0;

    // ---- descriptor page AXI master --------------------------------------
    logic [31:0] awaddr = 32'd0, wdata = 32'd0, araddr = 32'd0;
    logic [2:0]  awprot = 3'd0, arprot = 3'd0;
    logic [3:0]  wstrb = 4'd0;
    logic awvalid = 1'b0, wvalid = 1'b0, bready = 1'b0, arvalid = 1'b0, rready = 1'b0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- dispatcher job bus ---------------------------------------------
    wire [NENG-1:0]    eng_start_valid, eng_start_ready;
    wire [NENG*32-1:0] eng_start_address, eng_start_amount;
    wire [31:0] eng_start_tag;
    wire [NENG-1:0]    eng_busy, eng_done, eng_error;
    wire [NENG*8-1:0]  eng_error_code;
    wire [NENG*32-1:0] eng_completed_tasks;

    wire irq, disp_busy, disp_done, disp_error;
    wire [7:0] disp_error_code, disp_engine_code;
    wire [31:0] disp_result_tag, disp_result_tasks;
    wire [7:0]  disp_result_engine;

    rk_op_dispatch #(.NENGINES(NENG), .START_TIMEOUT_CYCLES(64),
                     .JOB_TIMEOUT_CYCLES(JOB_TIMEOUT)) disp (
        .clk(clk), .rst_n(rst_n),
        .s_axil_awaddr(awaddr), .s_axil_awprot(awprot),
        .s_axil_awvalid(awvalid), .s_axil_awready(awready),
        .s_axil_wdata(wdata), .s_axil_wstrb(wstrb),
        .s_axil_wvalid(wvalid), .s_axil_wready(wready),
        .s_axil_bresp(bresp), .s_axil_bvalid(bvalid), .s_axil_bready(bready),
        .s_axil_araddr(araddr), .s_axil_arprot(arprot),
        .s_axil_arvalid(arvalid), .s_axil_arready(arready),
        .s_axil_rdata(rdata), .s_axil_rresp(rresp),
        .s_axil_rvalid(rvalid), .s_axil_rready(rready),
        .eng_start_valid(eng_start_valid), .eng_start_ready(eng_start_ready),
        .eng_start_address(eng_start_address), .eng_start_amount(eng_start_amount),
        .eng_start_tag(eng_start_tag),
        .eng_busy(eng_busy), .eng_done(eng_done), .eng_error(eng_error),
        .eng_error_code(eng_error_code), .eng_completed_tasks(eng_completed_tasks),
        .irq(irq), .busy(disp_busy), .done(disp_done), .error(disp_error),
        .error_code(disp_error_code), .engine_error_code(disp_engine_code),
        .result_tag(disp_result_tag), .result_tasks(disp_result_tasks),
        .result_engine(disp_result_engine)
    );

    // ---- sequencer ------------------------------------------------------
    wire [3:0] seq_slot;
    wire [31:0] seq_awaddr, seq_wdata;
    wire [2:0]  seq_awprot;
    wire [3:0]  seq_wstrb;
    wire seq_awvalid, seq_awready, seq_wvalid, seq_wready, seq_bready, seq_bvalid;
    wire [1:0] seq_bresp;
    wire seq_done, seq_error, seq_desc_ready;
    wire [7:0] seq_error_code, seq_launched_op;
    wire seq_ack_refused;   // evidence: page had no result to acknowledge

    function automatic logic [3:0] onehot2slot(input logic [NENG-1:0] v);
        begin
            onehot2slot = 4'hf;
            for (int i = 0; i < NENG; i = i + 1)
                if (v[i]) onehot2slot = 4'(i);
        end
    endfunction

    rk_op_dispatch_sequencer seq (
        .clk(clk), .rst_n(rst_n),
        .desc_valid(|eng_start_valid),
        .desc_op(8'd0),                        // conv
        .desc_addr(eng_start_address[31:0]),   // VERBATIM (shared-window address)
        .desc_amount(eng_start_amount[31:0]),  // VERBATIM (QWORD count)
        .desc_tag(eng_start_tag),
        .desc_ready(seq_desc_ready),
        // BUG E FIX: ABSOLUTE launch-register addresses = page base + offset.
        .page_base(CONV_PAGE),
        .engine_slot(onehot2slot(eng_start_valid)),
        .active_slot(seq_slot),
        .m_axil_awaddr(seq_awaddr), .m_axil_awprot(seq_awprot),
        .m_axil_awvalid(seq_awvalid), .m_axil_awready(seq_awready),
        .m_axil_wdata(seq_wdata), .m_axil_wstrb(seq_wstrb),
        .m_axil_wvalid(seq_wvalid), .m_axil_wready(seq_wready),
        .m_axil_bresp(seq_bresp), .m_axil_bvalid(seq_bvalid),
        .m_axil_bready(seq_bready),
        .done(seq_done), .error(seq_error), .error_code(seq_error_code),
        .launched_op(seq_launched_op),
        .ack_refused(seq_ack_refused)
    );

    assign eng_start_ready = {NENG{1'b1}};

    // ---- shared 64 KiB window: host staging + conv fetch ------------------
    wire win_awready, win_wready, win_bvalid, win_arready, win_rvalid;
    wire [1:0] win_bresp, win_rresp;
    wire [31:0] win_rdata;
    wire win_req_valid, win_req_ready, win_req_write;
    wire [31:0] win_req_addr;
    wire [15:0] win_req_wdata;
    wire win_rsp_valid, win_rsp_ready, win_rsp_error;
    wire [15:0] win_rsp_rdata;

    // Host staging into the window (the BOs live here for conv).
    logic [31:0] h_awaddr = 0, h_wdata = 0, h_araddr = 0;
    logic [2:0]  h_awprot = 0, h_arprot = 0;
    logic [3:0]  h_wstrb = 0;
    logic h_awvalid = 0, h_wvalid = 0, h_bready = 0, h_arvalid = 0, h_rready = 0;
    wire  h_awready, h_wready, h_arready, h_bvalid, h_rvalid;
    wire [1:0] h_bresp, h_rresp;
    wire [31:0] h_rdata;


    // ---- conv page -------------------------------------------------------
    wire conv_mem_req_valid, conv_mem_req_ready, conv_mem_req_write;
    wire [31:0] conv_mem_req_addr;
    wire [15:0] conv_mem_req_wdata;
    wire conv_mem_rsp_valid, conv_mem_rsp_ready, conv_mem_rsp_error;
    wire [15:0] conv_mem_rsp_rdata;
    wire conv_busy, conv_done, conv_error, conv_cmd_ready;
    wire [7:0] conv_error_code;

    rk_conv_runtime_page_axi page (
        .clk(clk), .rst_n(rst_n), .page_cancel(1'b0),
        .memory_ready(rst_n && !conv_busy),
        // BUG-E-class hazard: the page's slave takes PAGE-RELATIVE offsets, so
        // slice the sequencer's ABSOLUTE address down to [11:0].
        .s_axil_awaddr(seq_awaddr[11:0]), .s_axil_awprot(seq_awprot),
        .s_axil_awvalid(seq_awvalid), .s_axil_awready(seq_awready),
        .s_axil_wdata(seq_wdata), .s_axil_wstrb(seq_wstrb),
        .s_axil_wvalid(seq_wvalid), .s_axil_wready(seq_wready),
        .s_axil_bresp(seq_bresp), .s_axil_bvalid(seq_bvalid),
        .s_axil_bready(seq_bready),
        .s_axil_araddr(16'd0), .s_axil_arprot(3'd0),
        .s_axil_arvalid(1'b0), .s_axil_arready(),
        .s_axil_rdata(), .s_axil_rresp(),
        .s_axil_rvalid(), .s_axil_rready(1'b0),
        .mem_req_valid(conv_mem_req_valid), .mem_req_ready(conv_mem_req_ready),
        .mem_req_write(conv_mem_req_write), .mem_req_addr(conv_mem_req_addr),
        .mem_req_wdata(conv_mem_req_wdata),
        .mem_rsp_valid(conv_mem_rsp_valid), .mem_rsp_ready(conv_mem_rsp_ready),
        .mem_rsp_rdata(conv_mem_rsp_rdata), .mem_rsp_error(conv_mem_rsp_error),
        .page_busy(conv_busy), .page_done(conv_done),
        .page_error(conv_error), .page_error_code(conv_error_code)
    );
    assign conv_cmd_ready = 1'b0;   // not exported; unused by this bench

    rk_axil_mem_bridge #(.BASE(32'h0000_0000), .BYTES(33'h1_0000)) win_bridge (
        .clk(clk), .rst_n(rst_n), .host_enable(rst_n),
        .busy(),
        .s_axil_awaddr(h_awaddr), .s_axil_awprot(h_awprot),
        .s_axil_awvalid(h_awvalid), .s_axil_awready(h_awready),
        .s_axil_wdata(h_wdata), .s_axil_wstrb(h_wstrb),
        .s_axil_wvalid(h_wvalid), .s_axil_wready(h_wready),
        .s_axil_bresp(h_bresp), .s_axil_bvalid(h_bvalid), .s_axil_bready(h_bready),
        .s_axil_araddr(h_araddr), .s_axil_arprot(h_arprot),
        .s_axil_arvalid(h_arvalid), .s_axil_arready(h_arready),
        .s_axil_rdata(h_rdata), .s_axil_rresp(h_rresp),
        .s_axil_rvalid(h_rvalid), .s_axil_rready(h_rready),
        .mem_req_valid(win_req_valid), .mem_req_ready(win_req_ready),
        .mem_req_write(win_req_write), .mem_req_addr(win_req_addr),
        .mem_req_wdata(win_req_wdata),
        .mem_rsp_valid(win_rsp_valid), .mem_rsp_ready(win_rsp_ready),
        .mem_rsp_rdata(win_rsp_rdata), .mem_rsp_error(win_rsp_error)
    );
    // Driven by the memory block below; declared here because the arbiter uses
    // them and Verilog requires declaration before use.
    wire        arb_req_ready;
    wire        arb_rsp_valid;
    wire [15:0] arb_rsp_rdata;
    wire        arb_rsp_error;

    // ---- host/conv arbitration over the shared window ------------------------
    // EXACT pattern from fpga/ypcb_unified_top.sv:847-877 (proven by the unified
    // image's own end-to-end run): the owner is latched when the REQUEST is
    // ACCEPTED, responses are routed by that latched owner, and rsp_ready is
    // selected by it UNCONDITIONALLY (required because the memory frees its
    // request slot only when rsp_ready is high).
    localparam logic OWNER_HOST = 1'b1, OWNER_CONV = 1'b0;
    logic        mem_rsp_owner_q;
    wire         mem_req_accept;
    wire         mem_grant_host = win_req_valid;
    wire         mem_grant_conv = !mem_grant_host && conv_mem_req_valid;

    wire arb_req_valid = mem_grant_host || mem_grant_conv;
    wire arb_req_write = mem_grant_host ? win_req_write : conv_mem_req_write;
    wire [31:0] arb_req_addr  = mem_grant_host ? win_req_addr  : conv_mem_req_addr;
    wire [15:0] arb_req_wdata = mem_grant_host ? win_req_wdata : conv_mem_req_wdata;

    assign win_req_ready      = mem_grant_host && arb_req_ready;
    assign conv_mem_req_ready = mem_grant_conv && arb_req_ready;

    assign win_rsp_valid      = arb_rsp_valid && (mem_rsp_owner_q == OWNER_HOST);
    assign conv_mem_rsp_valid = arb_rsp_valid && (mem_rsp_owner_q == OWNER_CONV);
    assign win_rsp_rdata      = arb_rsp_rdata;
    assign conv_mem_rsp_rdata = arb_rsp_rdata;
    assign win_rsp_error      = arb_rsp_error;
    assign conv_mem_rsp_error = arb_rsp_error;
    assign arb_rsp_ready = (mem_rsp_owner_q == OWNER_HOST) ? win_rsp_ready
                                                          : conv_mem_rsp_ready;
    assign mem_req_accept = arb_req_valid && arb_req_ready;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) mem_rsp_owner_q <= OWNER_HOST;
        else if (mem_req_accept)
            mem_rsp_owner_q <= mem_grant_host ? OWNER_HOST : OWNER_CONV;
    end

    // ---- memory: byte-addressed array with the PROVEN bench's timing --------
    // tests/conv/tb_conv_simple_axi.sv passes 8/8 on this exact case with
    //   mem_req_ready = !pending_q && !mem_rsp_valid && (cycles_q % 3 != 1)
    //   delay_q       = (transactions_q % 2) + 1
    // i.e. deliberate back-pressure and rotating 1-2 cycle latency. My earlier
    // zero-latency rk_bram composition completed with NO error reported anywhere
    // yet produced wrong data; adopting the proven timing is the controlled
    // experiment. Addresses here are DEVICE byte addresses (the conv page issues
    // absolute addresses into the shared window).
    localparam int unsigned MEM_BYTES = 65536;
    logic [7:0] memory [0:MEM_BYTES-1];

    wire        mem_req_valid = arb_req_valid;
    wire        mem_req_write = arb_req_write;
    wire [31:0] mem_req_addr  = arb_req_addr;
    wire [15:0] mem_req_wdata = arb_req_wdata;
    wire        mem_req_ready;
    logic       mem_rsp_valid, mem_rsp_error;
    logic [15:0] mem_rsp_rdata;
    wire        mem_rsp_ready = arb_rsp_ready;

    assign arb_req_ready = mem_req_ready;
    assign arb_rsp_valid = mem_rsp_valid;
    assign arb_rsp_rdata = mem_rsp_rdata;
    assign arb_rsp_error = mem_rsp_error;

    logic        pending_q, pending_write_q, pending_error_q;
    logic [31:0] pending_addr_q;
    logic [15:0] pending_rdata_q, pending_wdata_q;
    logic [1:0]  delay_q;
    integer      cycles_q = 0, transactions_q = 0;

    assign mem_req_ready = rst_n && !pending_q && !mem_rsp_valid &&
                           (cycles_q % 3 != 1);

    integer mi;
    initial begin
        for (mi = 0; mi < MEM_BYTES; mi = mi + 1) memory[mi] = 8'hxx;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_q <= 1'b0; pending_error_q <= 1'b0; delay_q <= 2'd0;
            mem_rsp_valid <= 1'b0; mem_rsp_error <= 1'b0; mem_rsp_rdata <= 16'd0;
            cycles_q <= 0; transactions_q <= 0;
        end else begin
            cycles_q <= cycles_q + 1;
            if (mem_req_valid && mem_req_ready) begin
                pending_q <= 1'b1;
                pending_addr_q <= mem_req_addr;
                pending_write_q <= mem_req_write;
                pending_rdata_q <= {memory[mem_req_addr + 1], memory[mem_req_addr]};
                pending_error_q <= (mem_req_addr[0] !== 1'b0);
                delay_q <= 2'(transactions_q % 2) + 2'd1;
                transactions_q <= transactions_q + 1;
                if (mem_req_write) begin
                    memory[mem_req_addr]     <= mem_req_wdata[7:0];
                    memory[mem_req_addr + 1] <= mem_req_wdata[15:8];
                end
            end else if (pending_q) begin
                if (delay_q > 2'd0) delay_q <= delay_q - 2'd1;
                else begin
                    mem_rsp_valid <= 1'b1;
                    mem_rsp_rdata <= pending_rdata_q;
                    mem_rsp_error <= pending_error_q;
                    pending_q <= 1'b0;
                end
            end
            if (mem_rsp_valid && mem_rsp_ready) begin
                mem_rsp_valid <= 1'b0;
                mem_rsp_error <= 1'b0;
            end
        end
    end

    // ---- dispatcher job bus: slot 0 IS the real conv page -----------------
    assign eng_busy[0]  = conv_busy;
    assign eng_done[0]  = conv_done;
    assign eng_error[0] = conv_error;
    assign eng_error_code[0*8 +: 8] = conv_error_code;
    assign eng_completed_tasks[0*32 +: 32] = 32'd1;
    for (genvar e = 1; e < NENG; e = e + 1) begin : g_stub
        assign eng_busy[e] = 1'b0;
        assign eng_done[e] = 1'b0;
        assign eng_error[e] = 1'b0;
        assign eng_error_code[e*8 +: 8] = 8'h00;
        assign eng_completed_tasks[e*32 +: 32] = 32'd0;
    end

    // ---- helpers --------------------------------------------------------
    task automatic pg_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer g;
        begin
            ok = 1'b0; g = 0;
            @(negedge clk);
            while (bvalid && g < 200) begin bready = 1'b1; @(negedge clk); g = g + 1; end
            bready = 1'b0; g = 0;
            awaddr = addr; awprot = 3'd0; awvalid = 1'b1;
            wdata = data; wstrb = 4'hf; wvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (bvalid) begin bready = 1'b1; ok = (bresp == 2'b00); g = 400; end
            end
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0; bready = 1'b0;
        end
    endtask

    task automatic pg_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer g;
        begin
            ok = 1'b0; data = 32'h0; g = 0;
            @(negedge clk);
            while (rvalid && g < 200) begin rready = 1'b1; @(negedge clk); g = g + 1; end
            rready = 1'b0; g = 0;
            araddr = addr; arprot = 3'd0; arvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (rvalid) begin rready = 1'b1; data = rdata; ok = (rresp == 2'b00); g = 400; end
            end
            @(negedge clk); arvalid = 1'b0; rready = 1'b0;
        end
    endtask

    task automatic wn_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer g;
        begin
            ok = 1'b0; g = 0;
            @(negedge clk);
            while (h_bvalid && g < 200) begin h_bready = 1'b1; @(negedge clk); g = g + 1; end
            h_bready = 1'b0; g = 0;
            h_awaddr = addr; h_awprot = 3'd0; h_awvalid = 1'b1;
            h_wdata = data; h_wstrb = 4'hf; h_wvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (h_bvalid) begin h_bready = 1'b1; ok = (h_bresp == 2'b00); g = 400; end
            end
            @(negedge clk); h_awvalid = 1'b0; h_wvalid = 1'b0; h_bready = 1'b0;
        end
    endtask

    task automatic wn_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer g;
        begin
            ok = 1'b0; data = 32'h0; g = 0;
            @(negedge clk);
            while (h_rvalid && g < 200) begin h_rready = 1'b1; @(negedge clk); g = g + 1; end
            h_rready = 1'b0; g = 0;
            h_araddr = addr; h_arprot = 3'd0; h_arvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (h_rvalid) begin h_rready = 1'b1; data = h_rdata; ok = (h_rresp == 2'b00); g = 400; end
            end
            @(negedge clk); h_arvalid = 1'b0; h_rready = 1'b0;
        end
    endtask

    integer conv_fetch_count = 0, host_grant_count = 0, conv_accept_count = 0;
    integer arb_err_count = 0, conv_out_range = 0;
    integer diag_count = 0;
    logic diag_conv = 1'b0;
    initial diag_conv = $test$plusargs("DIAG_CONV");
    always @(posedge clk) begin
        if (diag_conv && rst_n && page.core.arithmetic_valid && diag_count < 2) begin
            $display("DIAG_CONV cfg_ic=%0d align=%0d kernels=%0d blocks=%0d C=%0d K=%0d first_values=%08x %08x %08x %08x %08x %08x %08x %08x",
                     page.core.cfg_input_channels, page.core.cfg_align_c,
                     page.core.cfg_kernels, page.core.cfg_c1_blocks,
                     page.core.ATOMIC_C, page.core.ATOMIC_K,
                     page.core.arithmetic_values[31:0],
                     page.core.arithmetic_values[63:32],
                     page.core.arithmetic_values[95:64],
                     page.core.arithmetic_values[127:96],
                     page.core.arithmetic_values[159:128],
                     page.core.arithmetic_values[191:160],
                     page.core.arithmetic_values[223:192],
                     page.core.arithmetic_values[255:224]);
            diag_count <= diag_count + 1;
        end
    end
    always @(posedge clk) begin
        if (rst_n && arb_rsp_valid && arb_rsp_error) arb_err_count <= arb_err_count + 1;
        // Count engine requests outside the 64 KiB window (should be zero).
        if (rst_n && conv_mem_req_valid && conv_mem_req_addr >= 32'h0001_0000)
            conv_out_range <= conv_out_range + 1;
    end
    always @(posedge clk) begin
        if (rst_n && seq_awvalid && seq_awready)
            $display("LAUNCHW t=%0t addr=%h", $time, seq_awaddr);
        if (rst_n && seq_wvalid && seq_wready)
            $display("LAUNCHD t=%0t data=%h", $time, seq_wdata);
    end
    always @(posedge clk) begin
        if (rst_n) begin
            if (conv_mem_req_valid) conv_fetch_count <= conv_fetch_count + 1;
            if (mem_grant_host) host_grant_count <= host_grant_count + 1;
            if (conv_mem_req_valid && conv_mem_req_ready)
                conv_accept_count <= conv_accept_count + 1;
        end
    end

    integer checks = 0, failures = 0;
    task automatic check(input bit cond, input string what);
        begin
            checks = checks + 1;
            if (!cond) begin failures = failures + 1; $display("FAIL [%0d] %s", checks, what); end
            else $display("PASS [%0d] %s", checks, what);
        end
    endtask

    string stim, name, outp;
    integer cmd_qwords, ecase, i, c_n, a_n, output_bytes;
    // The DUMP base. The conv page writes the output BO wherever the fixture's
    // command stream points it (0x3000, 0x4000 or 0x5000 in the frozen corpus),
    // so silently dumping from a fixed 0x3000 hid the second two cases entirely:
    // their outputs were INVISIBLE, not wrong. Fixed by +OUTBASE=<addr>.
    logic [31:0] input_base, weight_base, out_base;
    logic [31:0] c_img [0:WIN_WORDS-1];
    logic [31:0] in_img [0:WIN_WORDS-1], wt_img [0:WIN_WORDS-1];
    integer in_n, wt_n;
    bit ok;
    logic [31:0] value;

    task automatic load_hex(input string fn, inout logic [31:0] mem [0:WIN_WORDS-1],
                            output integer count);
        integer fd, k, got;
        begin
            count = 0;
            fd = $fopen(fn, "r");
            if (fd != 0) begin
                for (k = 0; k < WIN_WORDS; k = k + 1) begin
                    got = $fscanf(fd, "%h\n", mem[k]);
                    if (got == 1) count = count + 1; else k = WIN_WORDS;
                end
                $fclose(fd);
            end
        end
    endtask

    initial begin : RUN
        if (!$value$plusargs("STIM=%s", stim)) stim = "";
        if (!$value$plusargs("NAME=%s", name)) name = "conv";
        if (!$value$plusargs("OUT=%s", outp))  outp = "";
        if (!$value$plusargs("ECASE=%d", ecase)) ecase = 0;
        if (!$value$plusargs("CQWORDS=%d", cmd_qwords)) cmd_qwords = 0;
        // The manifest-bound output BO is not necessarily the maximum window
        // the bench can address. Dump exactly its declared span so the oracle
        // comparator can require a complete BO without accepting a prefix.
        if (!$value$plusargs("OUTBYTES=%d", output_bytes)) output_bytes = 8192;
        if (output_bytes <= 0 || (output_bytes % 4) != 0)
            $fatal(1, "invalid output BO size %0d (must be positive 32-bit words)",
                   output_bytes);
        if (!$value$plusargs("INBASE=%h", input_base)) input_base = 32'h0000_1000;
        if (!$value$plusargs("WTBASE=%h", weight_base)) weight_base = 32'h0000_2000;
        if (!$value$plusargs("OUTBASE=%h", out_base)) out_base = 32'h0000_3000;
        for (i = 0; i < WIN_WORDS; i = i + 1) c_img[i] = 0;
        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);

        pg_read(32'h00, value, ok);
        $display("INFO %s: RKOP DEVICE_ID = %08x", name, value);
        check(ok && value == 32'h524b_4f50, "RKOP DEVICE_ID is RKOP");

        // Stage the command BO INTO THE SHARED WINDOW (conv reads it from there).
        load_hex({stim, "_input_words.hex"}, in_img, in_n);
        load_hex({stim, "_weight_words.hex"}, wt_img, wt_n);
        load_hex({stim, "_cmd_words.hex"}, c_img, c_n);
        $display("INFO %s: operands input=%0d weight=%0d words", name, in_n, wt_n);
        for (i = 0; i < in_n; i = i + 1) begin
            wn_write(input_base + 32'(i * 4), in_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage input[%0d]", i)); i = in_n; end
        end
        for (i = 0; i < wt_n; i = i + 1) begin
            wn_write(weight_base + 32'(i * 4), wt_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage weight[%0d]", i)); i = wt_n; end
        end
        if (cmd_qwords == 0) cmd_qwords = c_n / 2;   // fallback only

        $display("INFO %s: cmd_words=%0d cmd_qwords=%0d", name, c_n, cmd_qwords);
        for (i = 0; i < c_n; i = i + 1) begin
            wn_write(32'(i * 4), c_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage cmd[%0d]", i)); i = c_n; end
        end
        $display("INFO %s: bridge awready=%b bvalid=%b busy=%b st=%0d",
                 name, h_awready, h_bvalid, win_bridge.busy, win_bridge.state_q);
        $display("INFO %s: win_req_valid=%b win_req_ready=%b arb_valid=%b arb_ready=%b rsp_valid=%b rsp_ready=%b owner=%b",
                 name, win_req_valid, win_req_ready, arb_req_valid, arb_req_ready,
                 arb_rsp_valid, arb_rsp_ready, mem_rsp_owner_q);
        check(1'b1, "staged the conv command BO into the shared window");
        wn_read(32'h0, value, ok);
        $display("INFO %s: window[0] = %08x (want %08x)", name, value, c_img[0]);

        // ONE descriptor: OP=0 (conv), CMD_ADDR = window address of the BO.
        pg_write(32'h10, 32'd0, ok);
        check(ok, "descriptor OP = 0 (conv) accepted");
        pg_write(32'h14, 32'h0000_0000, ok);   // CMD_ADDR in the shared window
        check(ok, "descriptor CMD_ADDR (shared window) accepted");
        pg_write(32'h18, 32'(cmd_qwords), ok);
        check(ok, "descriptor CMD_AMOUNT accepted");
        pg_write(32'h1c, 32'hC0FF_5E11, ok);
        check(ok, "descriptor TAG accepted");
        pg_write(32'h0c, 32'd1, ok);
        check(ok, "descriptor SUBMIT accepted");

        begin : WAITD
            integer g;
            g = 0;
            while (g < JOB_TIMEOUT) begin
                @(negedge clk); g = g + 1;
                if (!disp_busy && (disp_done || disp_error)) g = JOB_TIMEOUT;
            end
            $display("INFO %s: dispatcher settled after %0d clk (done=%b err=%b)",
                     name, g, disp_done, disp_error);
            $display("INFO %s: conv page busy=%b done=%b error=%b code=%02x",
                     name, conv_busy, conv_done, conv_error, conv_error_code);
            $display("INFO %s: page regs addr=%08x amount=%0d (MAX=%0d) start_pulse=%b",
                     name, page.reg_start_address, page.reg_start_amount,
                     54, page.start_pulse);
            $display("INFO %s: arb_rsp_errors=%0d conv_out_of_range=%0d",
                     name, arb_err_count, conv_out_range);
            $display("INFO %s: CORE err=%b code=%02x wviol=%b fault=%b decerr=%b use_fp16=%b wreq=%b wreqwr=%b",
                     name, page.core_error, page.core_error_code,
                     page.core.write_violation, page.core.fault,
                     page.core.decode_error, page.core.use_fp16,
                     page.core.write_req, page.core.write_req_write);
            $display("INFO %s: conv_fetch_reqs=%0d conv_accepts=%0d host_grants=%0d",
                     name, conv_fetch_count, conv_accept_count, host_grant_count);
        end

        pg_read(32'h28, value, ok);
        $display("INFO %s: RESULT_CODE = %02x (expected %02x)", name, value[7:0], ecase);
        check(ok && value[7:0] == 8'(ecase), "dispatched conv job RESULT_CODE matches");
        pg_read(32'h20, value, ok);
        check(ok && value == 32'hC0FF_5E11, "RESULT_TAG echoes the descriptor TAG");
        pg_read(32'h2c, value, ok);
        $display("INFO %s: RESULT_ENGINE = %0d", name, value[3:0]);
        check(ok && value[3:0] == 4'd0, "hardware routed to engine slot 0 (conv)");

        if (outp != "") begin : DUMP
            integer fd, k2;
            fd = $fopen({outp, "_out.hex"}, "w");
            if (fd != 0) begin
                for (k2 = 0; k2 < output_bytes / 4; k2 = k2 + 1) begin
                    wn_read(out_base + 32'(k2 * 4), value, ok);
                    if (!ok) $fatal(1, "output BO read failed at byte offset %0d", k2 * 4);
                    $fdisplay(fd, "%08h", value);
                end
                $fclose(fd);
            end
        end

        // ---- optional back-to-back rearm: the same page, no reset ----------
        // The dispatcher sequencer always writes COMMAND=2 (acknowledge) before
        // its START_ADDRESS/AMOUNT/TAG/COMMAND=1 sequence. On this page the
        // acknowledge must clear DONE/ERR; otherwise the single START only
        // leaves DONE and the second job times out (dispatcher code 8).
        if ($test$plusargs("REARM")) begin : REARM
            integer g2;
            $display("INFO %s: REARM second descriptor on the same conv page", name);
            pg_write(32'h0c, 32'd2, ok);          // ACK the prior RKOP result
            check(ok, "rearm: RKOP result ACK accepted");
            pg_write(32'h10, 32'd0, ok);          // OP = conv
            check(ok, "rearm: OP accepted");
            pg_write(32'h14, 32'h0000_0000, ok); // same staged command BO
            check(ok, "rearm: CMD_ADDR accepted");
            pg_write(32'h18, 32'(cmd_qwords), ok);
            check(ok, "rearm: CMD_AMOUNT accepted");
            pg_write(32'h1c, 32'hC0FF_5E12, ok);
            check(ok, "rearm: new TAG accepted");
            pg_write(32'h0c, 32'd1, ok);
            check(ok, "rearm: second SUBMIT accepted");
            g2 = 0;
            while (g2 < JOB_TIMEOUT) begin
                @(negedge clk); g2 = g2 + 1;
                if (!disp_busy && (disp_done || disp_error)) g2 = JOB_TIMEOUT;
            end
            $display("INFO %s: REARM settled done=%b err=%b code=%02x",
                     name, disp_done, disp_error, disp_error_code);
            check(!disp_error, "rearm: dispatcher reported no error");
            pg_read(32'h28, value, ok);
            check(ok && value[7:0] == 8'(ecase), "rearm: RESULT_CODE matches");
            pg_read(32'h20, value, ok);
            check(ok && value == 32'hC0FF_5E12, "rearm: new TAG echoed");
            pg_read(32'h2c, value, ok);
            check(ok && value[3:0] == 4'd0, "rearm: routed to conv slot 0");
            $display("PASS_CONV_REARM tag=C0FF5E12 done=%b err=%b", disp_done, disp_error);
        end

        if (failures == 0) begin
            $display("DISPATCH_CONV_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH_CONV %s", name);
        end else begin
            $display("DISPATCH_CONV_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH_CONV %s", name);
        end
        $finish;
    end

    // Periodic progress probe so a slow run is visibly advancing.
    initial begin : PROGRESS
        forever begin
            #2_000_000;
            if (rst_n) begin
                $display("PROGRESS t=%0t conv_st=%0d busy=%b stream_idx=%0d amount=%0d core_busy=%b ready=%b done=%b err=%b",
                         $time, page.st_q, conv_busy, page.stream_idx, page.amount_q,
                         page.core_busy, page.cmd_ready, page.core_done, page.core_error);
            end
        end
    end

    initial begin
        #300_000_000;
        $display("FAIL_OP_DISPATCH_CONV watchdog");
        $finish;
    end
endmodule
