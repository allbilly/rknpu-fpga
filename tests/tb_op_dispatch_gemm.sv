`timescale 1ns/1ps
// FIFTH engine family through the op dispatcher: GEMM (CMAC).
//
// PROGRESSION
//   tb_op_dispatch_integration -> EW/FP16  (slot 2)
//   tb_op_dispatch_ewint       -> ew-int   (slot 3)
//   tb_op_dispatch_conv        -> conv     (slot 0)
//   this bench                 -> GEMM     (slot 1)
//
// WHY POOLING IS DIFFERENT
//   Pooling is not a single page: it is a BAND of 19 consecutive 4 KiB windows at
//   POOL_BAND_BASE = 0x0004_0000, one per READY corpus case
//   (`rtl/ppu/rk_ppu_pool_band_axi.sv`). The band picks the case from the ADDRESS
//   (`page_index = (address - BAND_BASE) >> 12`), so the dispatcher's launch
//   registers land on the window the sequencer writes to -- page 0 here, which is
//   the first READY case in sorted order.
//
//   Unlike the EW and ew-int pages, the band ALREADY normalises the child to a
//   page-relative address (`page_offset = (address - BAND_BASE) & 0xFFF`), so the
//   sequencer's ABSOLUTE `page_base + offset` addresses are correct with NO extra
//   slice. Getting that wrong in either direction silently addresses the wrong
//   register.
//
//   Operand/command addresses are NOT guessed. They are the proven corpus
//   runner's own constants (`tools/ppu/run_pool_corpus.py:47-49`):
//       CMD_BASE = 0x0000_0000   IN_BASE = 0x0000_1000   OUT_BASE = 0x0000_2000
//   and the relocation patches the 32-bit field at QWORD bits [47:16] of the
//   QWORDs named by `job.json` `patches` (out at 15, in at 22 for this case).
//   See build/unified-image/POOLING_ADDRESS_MAP_20261113.md -- the conv family
//   cost several rounds to a GUESSED address map producing wrong numbers with no
//   error reported anywhere, so this bench takes the values from the runner.
//
// Plusargs
//   STIM=<prefix>   prefix for _cmd_words.hex / _in_words.hex / _out_init_words.hex
//   NAME=<case>     display tag
//   CQWORDS=<n>     command QWORD count
//   ECASE=<n>       expected RESULT_CODE (default 0)
//
// No Vivado, no synthesis, no hardware.
module tb_op_dispatch_gemm;
    // GEMM page at GEMM_PAGE_BASE in the unified top, slot 1, OP = 2.
    localparam logic [31:0] GEMM_PAGE   = 32'h0001_1000;
    // Buffer addresses from tests/conv/fixtures/gemm_m1_n16_k32/manifest.json
    // command_stream.addresses: input 4096, weight 8192, output 12288.
    // The proven runner (tools/cmac/run_gemm_fp32_axi.py:107-120) patches exactly
    // these, validating the vendor defaults first. Pinned here, not guessed --
    // the conv family cost several rounds to guessed addresses.
    localparam logic [31:0] CMD_BASE    = 32'h0000_0000;   // host's choice (window)
    localparam logic [31:0] IN_BASE     = 32'h0000_1000;   // input  4096
    localparam logic [31:0] W_BASE      = 32'h0000_2000;   // weight 8192
    localparam logic [31:0] OUT_BASE    = 32'h0000_3000;   // output 12288
    localparam int unsigned NENG        = 6;
    localparam int unsigned N_PAGES     = 19;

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
                     .JOB_TIMEOUT_CYCLES(800000)) disp (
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

    // ---- sequencer: descriptor -> the band page's launch registers ------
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
        .desc_op(8'd2),                        // OP_GEMM
        .desc_addr(eng_start_address[31:0]),   // VERBATIM
        .desc_amount(eng_start_amount[31:0]),  // VERBATIM
        .desc_tag(eng_start_tag),
        .desc_ready(seq_desc_ready),
        // BUG E FIX: absolute launch-register addresses = page base + offset.
        // The band normalises the child itself, so no [11:0] slice is needed here.
        .page_base(GEMM_PAGE),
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

    // ---- host staging master into the shared window ----------------------
    logic [31:0] h_awaddr = 0, h_wdata = 0, h_araddr = 0;
    logic [2:0]  h_awprot = 0, h_arprot = 0;
    logic [3:0]  h_wstrb = 0;
    logic h_awvalid = 0, h_wvalid = 0, h_bready = 0, h_arvalid = 0, h_rready = 0;
    wire  h_awready, h_wready, h_arready, h_bvalid, h_rvalid;
    wire [1:0] h_bresp, h_rresp;
    wire [31:0] h_rdata;

    // ---- pooling band page -----------------------------------------------
    wire gemm_mem_req_valid, gemm_mem_req_ready, gemm_mem_req_write;
    wire [31:0] gemm_mem_req_addr;
    wire [15:0] gemm_mem_req_wdata;
    wire gemm_mem_rsp_valid, gemm_mem_rsp_ready, gemm_mem_rsp_error;
    wire [15:0] gemm_mem_rsp_rdata;
    wire gemm_busy, gemm_irq, gemm_error;
    wire [7:0] gemm_error_code;
    wire [31:0] gemm_completed_tasks;

    // ---- arbitration over the shared window (the proven top's pattern) ----
    // Declared here because the arbiter consumes them and the bridge instance
    // (which drives them) appears below; Verilog needs declaration-before-use.
    wire        h_req_valid, h_req_ready, h_req_write;
    wire [31:0] h_req_addr;
    wire [15:0] h_req_wdata;
    wire        h_rsp_valid, h_rsp_ready, h_rsp_error;
    wire [15:0] h_rsp_rdata;

    localparam logic OWNER_HOST = 1'b1, OWNER_POOL = 1'b0;
    wire        arb_req_ready;
    wire        arb_rsp_valid;
    wire [15:0] arb_rsp_rdata;
    wire        arb_rsp_error;

    logic        mem_rsp_owner_q;
    wire         mem_req_accept;
    wire         mem_grant_host = h_req_valid;
    wire         mem_grant_gemm = !mem_grant_host && gemm_mem_req_valid;

    wire arb_req_valid = mem_grant_host || mem_grant_gemm;
    wire arb_req_write = mem_grant_host ? h_req_write : gemm_mem_req_write;
    wire [31:0] arb_req_addr  = mem_grant_host ? h_req_addr  : gemm_mem_req_addr;
    wire [15:0] arb_req_wdata = mem_grant_host ? h_req_wdata : gemm_mem_req_wdata;

    assign h_req_ready        = mem_grant_host && arb_req_ready;
    assign gemm_mem_req_ready = mem_grant_gemm && arb_req_ready;

    assign h_rsp_valid        = arb_rsp_valid && (mem_rsp_owner_q == OWNER_HOST);
    assign gemm_mem_rsp_valid = arb_rsp_valid && (mem_rsp_owner_q == OWNER_POOL);
    assign h_rsp_rdata        = arb_rsp_rdata;
    assign gemm_mem_rsp_rdata = arb_rsp_rdata;
    assign h_rsp_error        = arb_rsp_error;
    assign gemm_mem_rsp_error = arb_rsp_error;
    assign arb_rsp_ready = (mem_rsp_owner_q == OWNER_HOST) ? h_rsp_ready
                                                           : gemm_mem_rsp_ready;
    assign mem_req_accept = arb_req_valid && arb_req_ready;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) mem_rsp_owner_q <= OWNER_HOST;
        else if (mem_req_accept)
            mem_rsp_owner_q <= mem_grant_host ? OWNER_HOST : OWNER_POOL;
    end

    // The bridge converts the host's 32-bit AXI into 16-bit memory beats.
    wire h_bridge_busy;
    rk_axil_mem_bridge #(.BASE(32'h0000_0000), .BYTES(33'h1_0000)) host_bridge (
        .clk(clk), .rst_n(rst_n), .host_enable(rst_n), .busy(h_bridge_busy),
        .s_axil_awaddr(h_awaddr), .s_axil_awprot(h_awprot),
        .s_axil_awvalid(h_awvalid), .s_axil_awready(h_awready),
        .s_axil_wdata(h_wdata), .s_axil_wstrb(h_wstrb),
        .s_axil_wvalid(h_wvalid), .s_axil_wready(h_wready),
        .s_axil_bresp(h_bresp), .s_axil_bvalid(h_bvalid), .s_axil_bready(h_bready),
        .s_axil_araddr(h_araddr), .s_axil_arprot(h_arprot),
        .s_axil_arvalid(h_arvalid), .s_axil_arready(h_arready),
        .s_axil_rdata(h_rdata), .s_axil_rresp(h_rresp),
        .s_axil_rvalid(h_rvalid), .s_axil_rready(h_rready),
        .mem_req_valid(h_req_valid), .mem_req_ready(h_req_ready),
        .mem_req_write(h_req_write), .mem_req_addr(h_req_addr),
        .mem_req_wdata(h_req_wdata),
        .mem_rsp_valid(h_rsp_valid), .mem_rsp_ready(h_rsp_ready),
        .mem_rsp_rdata(h_rsp_rdata), .mem_rsp_error(h_rsp_error)
    );

    // ---- memory: the proven corpus runner's timing ------------------------
    localparam int unsigned MEM_BYTES = 65536;
    logic [7:0] memory [0:MEM_BYTES-1];

    wire        mem_req_ready;
    logic       mem_rsp_valid_q;
    logic       mem_rsp_error;
    logic [15:0] mem_rsp_rdata;

    assign arb_req_ready = mem_req_ready;
    assign arb_rsp_valid = mem_rsp_valid_q;
    assign arb_rsp_rdata = mem_rsp_rdata;
    assign arb_rsp_error = mem_rsp_error;
    logic       pending_q, pending_error_q;
    logic [31:0] pending_addr_q;
    logic [15:0] pending_data_q;
    integer      reads_q = 0, writes_q = 0;

    // EXACT the proven GEMM bench's memory model
    // (tests/cmac/tb_cmac_gemm_fp32_axi.sv:141-172).
    assign mem_req_ready = rst_n && !pending_q && !mem_rsp_valid_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_q <= 1'b0; mem_rsp_valid_q <= 1'b0; mem_rsp_error <= 1'b0;
            pending_addr_q <= 32'd0; pending_data_q <= 16'd0;
            reads_q = 0; writes_q = 0;
        end else begin
            if (arb_req_valid && mem_req_ready) begin
                pending_q <= 1'b1;
                pending_addr_q <= arb_req_addr;
                pending_data_q <= {memory[arb_req_addr + 1], memory[arb_req_addr]};
                if (arb_req_write) begin
                    memory[arb_req_addr]     <= arb_req_wdata[7:0];
                    memory[arb_req_addr + 1] <= arb_req_wdata[15:8];
                    writes_q = writes_q + 1;
                end else reads_q = reads_q + 1;
            end
            if (pending_q && !mem_rsp_valid_q) begin
                pending_q <= 1'b0;
                mem_rsp_valid_q <= 1'b1;
                mem_rsp_rdata <= pending_data_q;
                mem_rsp_error <= (pending_addr_q >= MEM_BYTES) || pending_addr_q[0];
            end
            if (mem_rsp_valid_q && arb_rsp_ready) begin
                mem_rsp_valid_q <= 1'b0;
                mem_rsp_error <= 1'b0;
            end
        end
    end


    // ---- the GEMM page ----------------------------------------------------
    rk_cmac_gemm_axi page (
        .clk(clk), .rst_n(rst_n),
        // memory_ready must NOT depend on this page's own busy (circular: the
        // page's can_submit needs it and busy only rises after a start). The
        // unified top gates it on the HOST bridge, never on the engine itself.
        // The proven GEMM bench holds memory_ready HIGH for the whole job
        // (tests/cmac/tb_cmac_gemm_fp32_axi.sv:257). Gating it on the host
        // bridge's busy let it glitch mid-job.
        .memory_ready(rst_n),
        // The page's slave takes PAGE-RELATIVE offsets; the sequencer emits
        // ABSOLUTE addresses (bug E fix), so slice to [11:0].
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
        .mem_req_valid(gemm_mem_req_valid), .mem_req_ready(gemm_mem_req_ready),
        .mem_req_write(gemm_mem_req_write), .mem_req_addr(gemm_mem_req_addr),
        .mem_req_wdata(gemm_mem_req_wdata),
        .mem_rsp_valid(gemm_mem_rsp_valid), .mem_rsp_ready(gemm_mem_rsp_ready),
        .mem_rsp_rdata(gemm_mem_rsp_rdata), .mem_rsp_error(gemm_mem_rsp_error),
        .busy(gemm_busy), .irq(gemm_irq),
        .completed_tasks(gemm_completed_tasks),
        .error(gemm_error), .error_code(gemm_error_code)
    );

    // ---- dispatcher job bus: GEMM is slot 1 -------------------------------
    // Bind completion, error/code and the held task count to the actual page
    // outputs; no synthesized status or success constants are used.
    assign eng_busy[1]  = gemm_busy;
    assign eng_done[1]  = gemm_irq;
    assign eng_error[1] = gemm_error;
    assign eng_error_code[1*8 +: 8] = gemm_error_code;
    assign eng_completed_tasks[1*32 +: 32] = gemm_completed_tasks;
    for (genvar e = 0; e < NENG; e = e + 1) begin : g_stub
        if (e != 1) begin : g_not1
            assign eng_busy[e] = 1'b0;
            assign eng_done[e] = 1'b0;
            assign eng_error[e] = 1'b0;
            assign eng_error_code[e*8 +: 8] = 8'h00;
            assign eng_completed_tasks[e*32 +: 32] = 32'd0;
        end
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

    integer gemm_mem_reqs = 0, gemm_mem_writes = 0;
    integer frame_seen = 0, first_seen = 0, last_seen = 0, lastout_seen = 0;
    always @(posedge clk) begin
        if (rst_n && page.engine.core.frame_valid && page.engine.core.frame_ready) begin
            frame_seen <= frame_seen + 1;
            if (page.engine.core.frame_first) first_seen <= first_seen + 1;
            if (page.engine.core.frame_last) last_seen <= last_seen + 1;
            if (page.engine.core.frame_last_output) lastout_seen <= lastout_seen + 1;
        end
    end

    integer opn = 0, opic0 = 0;
    always @(posedge clk) begin
        if (rst_n && page.engine.core.op_valid && page.engine.core.op_ready) begin
            opn <= opn + 1;
            if (page.engine.core.op_ic == 0) opic0 <= opic0 + 1;
        end
    end

    integer wacc = 0, wtag_last = 0, wlastout = 0;
    always @(posedge clk) begin
        if (rst_n && page.engine.core.pipeline.accum_valid &&
            page.engine.core.pipeline.tail_ready) begin
            wacc <= wacc + 1;
            if (page.engine.core.pipeline.accum_tag[0]) wtag_last <= wtag_last + 1;
            if (page.engine.core.pipeline.accum_tag[33]) wlastout <= wlastout + 1;
        end
    end

    integer gemm_first_reqs = 0;
    always @(posedge clk) begin
        if (rst_n && gemm_mem_req_valid && gemm_first_reqs < 8) begin
            $display("GMREQ t=%0t addr=%08x write=%b ready=%b",
                     $time, gemm_mem_req_addr, gemm_mem_req_write, gemm_mem_req_ready);
            gemm_first_reqs <= gemm_first_reqs + 1;
        end
    end
    always @(posedge clk) begin
        if (rst_n && gemm_mem_req_valid) begin
            gemm_mem_reqs <= gemm_mem_reqs + 1;
            if (gemm_mem_req_write) gemm_mem_writes <= gemm_mem_writes + 1;
        end
    end

    integer band_writes = 0, band_bresp_err = 0;
    always @(posedge clk) begin
        if (rst_n && seq_awvalid && seq_awready) band_writes <= band_writes + 1;
        if (rst_n && seq_bvalid && (seq_bresp != 2'b00)) band_bresp_err <= band_bresp_err + 1;
    end
    always @(posedge clk) begin
        if (rst_n && gemm_mem_req_valid) begin
            gemm_mem_reqs <= gemm_mem_reqs + 1;
            if (gemm_mem_req_write) gemm_mem_writes <= gemm_mem_writes + 1;
        end
    end

    integer trace_n = 0;
    always @(posedge clk) begin
        if (rst_n && (seq_awvalid || seq_wvalid || seq_bvalid)) begin
            if (trace_n < 80) begin
                $display("TRACE t=%0t awv=%b awr=%b wv=%b wr=%b bv=%b step=%0d awd=%b wd=%b pv=%b pgaw0=%b pgw0=%b pgbv0=%b",
                         $time, seq_awvalid, seq_awready, seq_wvalid, seq_wready,
                         seq_bvalid, seq.step_q, seq.aw_done_q, seq.w_done_q,
                         1'b0, 1'b0, 1'b0, 1'b0);
            end
            trace_n <= trace_n + 1;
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
    integer cmd_qwords, start_amount, ecase, i, c_n, in_n, wt_n;
    logic [31:0] c_img [0:8191];
    logic [31:0] in_img [0:8191], wt_img [0:8191];
    bit ok;
    logic [31:0] value;

    task automatic load_hex(input string fn, inout logic [31:0] mem [0:8191],
                            output integer count);
        integer fd, k, got;
        begin
            count = 0;
            fd = $fopen(fn, "r");
            if (fd != 0) begin
                for (k = 0; k < 8192; k = k + 1) begin
                    got = $fscanf(fd, "%h\n", mem[k]);
                    if (got == 1) count = count + 1; else k = 8192;
                end
                $fclose(fd);
            end
        end
    endtask

    initial begin : RUN
        if (!$value$plusargs("STIM=%s", stim)) stim = "";
        if (!$value$plusargs("NAME=%s", name)) name = "gemm";
        if (!$value$plusargs("OUT=%s", outp))  outp = "";
        if (!$value$plusargs("ECASE=%d", ecase)) ecase = 0;
        if (!$value$plusargs("CQWORDS=%d", cmd_qwords)) cmd_qwords = 0;
        if (!$value$plusargs("AMOUNT=%d", start_amount)) start_amount = 45;
        for (i = 0; i < 8192; i = i + 1) begin
            c_img[i] = 0; in_img[i] = 0; wt_img[i] = 0;
        end
        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);

        pg_read(32'h00, value, ok);
        $display("INFO %s: RKOP DEVICE_ID = %08x", name, value);
        check(ok && value == 32'h524b_4f50, "RKOP DEVICE_ID is RKOP");

        // ---- stage operands + BOs at the PROVEN runner's addresses --------
        load_hex({stim, "_input_words.hex"}, in_img, in_n);
        load_hex({stim, "_weight_words.hex"}, wt_img, wt_n);
        load_hex({stim, "_cmd_words.hex"}, c_img, c_n);
        if (cmd_qwords == 0) cmd_qwords = c_n / 2;
        if (c_n != cmd_qwords * 2)
            $fatal(1, "raw command BO length mismatch: words=%0d qwords=%0d",
                   c_n, cmd_qwords);
        $display("INFO %s: input=%0d weight=%0d raw_cmd_words=%0d raw_cmd_qwords=%0d start_amount=%0d",
                 name, in_n, wt_n, c_n, c_n / 2, start_amount);
        for (i = 0; i < in_n; i = i + 1) begin
            wn_write(IN_BASE + 32'(i * 4), in_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage in[%0d]", i)); i = in_n; end
        end
        for (i = 0; i < wt_n; i = i + 1) begin
            wn_write(W_BASE + 32'(i * 4), wt_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage weight[%0d]", i)); i = wt_n; end
        end
        for (i = 0; i < c_n; i = i + 1) begin
            wn_write(CMD_BASE + 32'(i * 4), c_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage cmd[%0d]", i)); i = c_n; end
        end
        check(1'b1, "staged input+weight+command BO at manifest addresses");

        // ---- ONE descriptor: OP=1 (pool), CMD_ADDR in the window ----------
        pg_write(32'h10, 32'd2, ok);
        check(ok, "descriptor OP = 2 (GEMM) accepted");
        pg_write(32'h14, CMD_BASE, ok);
        check(ok, "descriptor CMD_ADDR accepted");
        pg_write(32'h18, 32'(start_amount), ok);
        check(ok, "descriptor CMD_AMOUNT accepted");
        pg_write(32'h1c, 32'h6E11_0C00, ok);
        check(ok, "descriptor TAG accepted");
        pg_write(32'h0c, 32'd1, ok);
        check(ok, "descriptor SUBMIT accepted");

        begin : WAITD
            integer g;
            g = 0;
            while (g < 800000) begin
                @(negedge clk); g = g + 1;
                if (!disp_busy && (disp_done || disp_error)) g = 800000;
            end
            $display("INFO %s: dispatcher settled after %0d clk (done=%b err=%b)",
                     name, g, disp_done, disp_error);
            $display("INFO %s: eng_done[1]=%b eng_busy[1]=%b gemm_irq=%b disp_busy=%b disp_done=%b",
                     name, eng_done[1], eng_busy[1], gemm_irq, disp_busy,
                     disp.done_q);
            $display("INFO %s: page_completed_tasks=%0d dispatcher_result_tasks=%0d",
                     name, gemm_completed_tasks, disp_result_tasks);
            $display("INFO %s: gemm page busy=%b mem_reqs=%0d writes=%0d",
                     name, gemm_busy, gemm_mem_reqs, gemm_mem_writes);
            $display("INFO %s: operands=%0d op_ic==0 count=%0d (must be far less than operands)",
                     name, opn, opic0);
            $display("INFO %s: writer_accepts=%0d tag[0]=last:%0d tag[33]=lastout:%0d",
                     name, wacc, wtag_last, wlastout);
            $display("INFO %s: frames=%0d first=%0d last=%0d last_output=%0d",
                     name, frame_seen, first_seen, last_seen, lastout_seen);
            $display("INFO %s: launch_writes=%0d bresp_errors=%0d",
                     name, band_writes, band_bresp_err);


            $display("INFO %s: seq step=%0d active=%b slot=%0d aw_done=%b w_done=%b",
                     name, seq.step_q, seq.active_q, seq.slot_q,
                     seq.aw_done_q, seq.w_done_q);
        end

        pg_read(32'h28, value, ok);
        $display("INFO %s: RESULT_CODE = %02x (expected %02x)", name, value[7:0], ecase);
        check(ok && value[7:0] == 8'(ecase), "dispatched GEMM job RESULT_CODE matches");
        pg_read(32'h20, value, ok);
        check(ok && value == 32'h6E11_0C00, "RESULT_TAG echoes the descriptor TAG");
        pg_read(32'h24, value, ok);
        $display("INFO %s: RESULT_TASKS = %0d", name, value);
        check(ok && value == (ecase == 0 ? 32'd1 : 32'd0),
              "RESULT_TASKS comes from the GEMM page's held completed-task result");
        pg_read(32'h2c, value, ok);
        $display("INFO %s: RESULT_ENGINE = %0d", name, value[3:0]);
        check(ok && value[3:0] == 4'd1, "hardware routed to engine slot 1 (GEMM)");
        pg_read(32'h30, value, ok);
        $display("INFO %s: ENGINE_ERROR_CODE = %02x", name, value[7:0]);
        check(ok && value[7:0] == (ecase == 0 ? 8'd0 : 8'(ecase)),
              "dispatcher preserves GEMM's actual error code");

        // ---- read the output BO back --------------------------------------
        if (outp != "" && ecase == 0) begin : DUMP
            integer fd, k2;
            fd = $fopen({outp, "_out.hex"}, "w");
            if (fd != 0) begin
                for (k2 = 0; k2 < 1024; k2 = k2 + 1) begin
                    wn_read(OUT_BASE + 32'(k2 * 4), value, ok);
                    $fdisplay(fd, "%08h", value);
                end
                $fclose(fd);
            end
        end

        if (failures == 0) begin
            $display("DISPATCH_GEMM_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH_GEMM %s", name);
        end else begin
            $display("DISPATCH_GEMM_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH_GEMM %s", name);
        end
        $finish;
    end

    initial begin
        #300_000_000;
        $display("FAIL_OP_DISPATCH_GEMM watchdog");
        $finish;
    end
endmodule
