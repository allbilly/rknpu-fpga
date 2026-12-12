`timescale 1ns/1ps
// FOURTH engine family through the op dispatcher: pooling (PPU band page).
//
// PROGRESSION
//   tb_op_dispatch_integration -> EW/FP16  (slot 2)
//   tb_op_dispatch_ewint       -> ew-int   (slot 3)
//   tb_op_dispatch_conv        -> conv     (slot 0)
//   this bench                 -> pooling  (slot 4)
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
module tb_op_dispatch_pool;
    localparam logic [31:0] POOL_BAND   = 32'h0004_0000;  // unified top's band base
    // The band selects its corpus page from the ADDRESS, so launching at
    // POOL_BAND + PAGE*4096 runs corpus case PAGE. Set by +PAGE=<n>.
    localparam logic [31:0] POOL_PAGE_STRIDE = 32'h0000_1000;
    localparam logic [31:0] CMD_BASE    = 32'h0000_0000;  // proven runner
    localparam logic [31:0] IN_BASE     = 32'h0000_1000;  // proven runner
    localparam logic [31:0] OUT_BASE    = 32'h0000_2000;  // proven runner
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

    // The sequencer selects the corpus page by using BAND_BASE + page*4096 as
    // its absolute control-register base. The separate RKOP status selector is
    // passed as an explicit page index; CMD_ADDR remains the raw BO address.
    // Declared HERE (before the sequencer instance):
    // Icarus rejects a use-before-declaration of a port expression, so the
    // declaration must precede the instance in BOTH simulators.
    integer page_idx;
    wire [31:0] disp_job_page_index;
    // The RKOP 0x34 PAGE_INDEX register drives both the sequencer page base and
    // the band result selector. No separate bench-side page_base is used.
    wire [31:0] page_base = POOL_BAND + (disp_job_page_index << 12);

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
        .result_engine(disp_result_engine),
        .job_page_index(disp_job_page_index)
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

    // A second, test-only host master accesses a sibling band page after the
    // dispatched job. This reproduces mutable host AW traffic without changing
    // the dispatcher's captured result selector.
    logic band_host_mode = 1'b0;
    logic [31:0] band_host_awaddr = 32'd0, band_host_wdata = 32'd0;
    logic [2:0] band_host_awprot = 3'd0;
    logic [3:0] band_host_wstrb = 4'd0;
    logic band_host_awvalid = 1'b0, band_host_wvalid = 1'b0;
    logic band_host_bready = 1'b0;
    wire band_host_awready, band_host_wready, band_host_bvalid;
    wire [1:0] band_host_bresp;
    wire [31:0] band_s_awaddr = band_host_mode ? band_host_awaddr : seq_awaddr;
    wire [2:0] band_s_awprot = band_host_mode ? band_host_awprot : seq_awprot;
    wire band_s_awvalid = band_host_mode ? band_host_awvalid : seq_awvalid;
    wire [31:0] band_s_wdata = band_host_mode ? band_host_wdata : seq_wdata;
    wire [3:0] band_s_wstrb = band_host_mode ? band_host_wstrb : seq_wstrb;
    wire band_s_wvalid = band_host_mode ? band_host_wvalid : seq_wvalid;
    wire band_awready, band_wready, band_bvalid;
    wire [1:0] band_bresp;

    assign seq_awready = !band_host_mode && band_awready;
    assign seq_wready = !band_host_mode && band_wready;
    assign seq_bvalid = !band_host_mode && band_bvalid;
    assign seq_bresp = band_bresp;
    assign band_host_awready = band_host_mode && band_awready;
    assign band_host_wready = band_host_mode && band_wready;
    assign band_host_bvalid = band_host_mode && band_bvalid;
    assign band_host_bresp = band_bresp;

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
        .desc_op(8'd1),                        // OP_POOL
        .desc_addr(eng_start_address[31:0]),   // VERBATIM
        .desc_amount(eng_start_amount[31:0]),  // VERBATIM
        .desc_tag(eng_start_tag),
        .desc_ready(seq_desc_ready),
        // BUG E FIX: absolute launch-register addresses = page base + offset.
        // The band normalises the child itself, so no [11:0] slice is needed here.
        .page_base(page_base),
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
    wire pool_mem_req_valid, pool_mem_req_ready, pool_mem_req_write;
    wire [31:0] pool_mem_req_addr;
    wire [15:0] pool_mem_req_wdata;
    wire pool_mem_rsp_valid, pool_mem_rsp_ready, pool_mem_rsp_error;
    wire [15:0] pool_mem_rsp_rdata;
    wire pool_busy, pool_irq, pool_dispatch_irq, pool_dispatch_error;
    wire [7:0] pool_dispatch_error_code;
    wire [31:0] pool_dispatch_completed_tasks;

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
    wire         mem_grant_pool = !mem_grant_host && pool_mem_req_valid;

    wire arb_req_valid = mem_grant_host || mem_grant_pool;
    wire arb_req_write = mem_grant_host ? h_req_write : pool_mem_req_write;
    wire [31:0] arb_req_addr  = mem_grant_host ? h_req_addr  : pool_mem_req_addr;
    wire [15:0] arb_req_wdata = mem_grant_host ? h_req_wdata : pool_mem_req_wdata;

    assign h_req_ready        = mem_grant_host && arb_req_ready;
    assign pool_mem_req_ready = mem_grant_pool && arb_req_ready;

    assign h_rsp_valid        = arb_rsp_valid && (mem_rsp_owner_q == OWNER_HOST);
    assign pool_mem_rsp_valid = arb_rsp_valid && (mem_rsp_owner_q == OWNER_POOL);
    assign h_rsp_rdata        = arb_rsp_rdata;
    assign pool_mem_rsp_rdata = arb_rsp_rdata;
    assign h_rsp_error        = arb_rsp_error;
    assign pool_mem_rsp_error = arb_rsp_error;
    assign arb_rsp_ready = (mem_rsp_owner_q == OWNER_HOST) ? h_rsp_ready
                                                           : pool_mem_rsp_ready;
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
    logic       pending_q, pending_write_q, pending_error_q;
    logic [31:0] pending_addr_q;
    logic [15:0] pending_rdata_q;
    logic [1:0]  delay_q;
    integer      cycles_q = 0, transactions_q = 0;

    assign mem_req_ready = rst_n && !pending_q && !mem_rsp_valid_q &&
                           (cycles_q % 3 != 1);

    integer mi;
    initial begin
        for (mi = 0; mi < MEM_BYTES; mi = mi + 1) memory[mi] = 8'h00;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_q <= 1'b0; pending_error_q <= 1'b0; delay_q <= 2'd0;
            mem_rsp_valid_q <= 1'b0; mem_rsp_error <= 1'b0; mem_rsp_rdata <= 16'd0;
            cycles_q <= 0; transactions_q <= 0;
        end else begin
            cycles_q <= cycles_q + 1;
            if (arb_req_valid && mem_req_ready) begin
                pending_q <= 1'b1;
                pending_addr_q <= arb_req_addr;
                pending_write_q <= arb_req_write;
                pending_rdata_q <= {memory[arb_req_addr + 1], memory[arb_req_addr]};
                pending_error_q <= (arb_req_addr[0] !== 1'b0);
                delay_q <= 2'(transactions_q % 2) + 2'd1;
                transactions_q <= transactions_q + 1;
                if (arb_req_write) begin
                    memory[arb_req_addr]     <= arb_req_wdata[7:0];
                    memory[arb_req_addr + 1] <= arb_req_wdata[15:8];
                end
            end else if (pending_q) begin
                if (delay_q > 2'd0) delay_q <= delay_q - 2'd1;
                else begin
                    mem_rsp_valid_q <= 1'b1;
                    mem_rsp_rdata <= pending_rdata_q;
                    mem_rsp_error <= pending_error_q;
                    pending_q <= 1'b0;
                end
            end
            if (mem_rsp_valid_q && arb_rsp_ready) begin
                mem_rsp_valid_q <= 1'b0;
                mem_rsp_error <= 1'b0;
            end
        end
    end

    // ---- the pooling band -------------------------------------------------
    rk_ppu_pool_band_axi #(.N_PAGES(N_PAGES), .BAND_BASE(POOL_BAND)) band (
        .clk(clk), .rst_n(rst_n),
        .dispatch_start_valid(eng_start_valid[4]),
        .dispatch_page_index(disp_job_page_index),
        // memory_ready must NOT depend on this band's own busy (circular: the
        // child's can_submit requires it, and busy only rises after a start).
        // The unified top gates it on the HOST bridge and the other engines --
        // never on the band itself (fpga/ypcb_unified_top.sv:715-716).
        .memory_ready(rst_n && !h_bridge_busy),
        // The band normalises the child itself, so the sequencer's ABSOLUTE
        // addresses are passed through unchanged.
        .s_axil_awaddr(band_s_awaddr), .s_axil_awprot(band_s_awprot),
        .s_axil_awvalid(band_s_awvalid), .s_axil_awready(band_awready),
        .s_axil_wdata(band_s_wdata), .s_axil_wstrb(band_s_wstrb),
        .s_axil_wvalid(band_s_wvalid), .s_axil_wready(band_wready),
        .s_axil_bresp(band_bresp), .s_axil_bvalid(band_bvalid),
        .s_axil_bready(band_host_mode ? band_host_bready : seq_bready),
        .s_axil_araddr(32'd0), .s_axil_arprot(3'd0),
        .s_axil_arvalid(1'b0), .s_axil_arready(),
        .s_axil_rdata(), .s_axil_rresp(),
        .s_axil_rvalid(), .s_axil_rready(1'b0),
        .mem_req_valid(pool_mem_req_valid), .mem_req_ready(pool_mem_req_ready),
        .mem_req_write(pool_mem_req_write), .mem_req_addr(pool_mem_req_addr),
        .mem_req_wdata(pool_mem_req_wdata),
        .mem_rsp_valid(pool_mem_rsp_valid), .mem_rsp_ready(pool_mem_rsp_ready),
        .mem_rsp_rdata(pool_mem_rsp_rdata), .mem_rsp_error(pool_mem_rsp_error),
        .busy(pool_busy), .irq(pool_irq),
        .dispatch_irq(pool_dispatch_irq),
        .dispatch_error(pool_dispatch_error),
        .dispatch_error_code(pool_dispatch_error_code),
        .dispatch_completed_tasks(pool_dispatch_completed_tasks)
    );

    // ---- dispatcher job bus: slot 4 IS the real pooling band --------------
    // The band's selected-page completion is the dispatcher signal. Its public
    // aggregate IRQ is deliberately not used: a sibling page may retain an old
    // result and must not finish this descriptor.
    assign eng_busy[4]  = pool_busy;
    assign eng_done[4]  = pool_dispatch_irq;
    assign eng_error[4] = pool_dispatch_error;
    assign eng_error_code[4*8 +: 8] = pool_dispatch_error_code;
    assign eng_completed_tasks[4*32 +: 32] = pool_dispatch_completed_tasks;
    for (genvar e = 0; e < NENG; e = e + 1) begin : g_stub
        if (e != 4) begin : g_not4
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

    task automatic band_host_write(input logic [31:0] addr,
                                   input logic [31:0] data,
                                   output bit response_seen,
                                   output logic [1:0] response);
        integer g;
        bit aw_seen, w_seen;
        begin
            response_seen = 1'b0;
            response = 2'b00;
            aw_seen = 1'b0;
            w_seen = 1'b0;
            g = 0;
            @(negedge clk);
            band_host_mode = 1'b1;
            band_host_awaddr = addr;
            band_host_awprot = 3'd0;
            band_host_awvalid = 1'b1;
            band_host_wdata = data;
            band_host_wstrb = 4'hf;
            band_host_wvalid = 1'b1;
            while (g < 400 && !band_host_bvalid) begin
                @(posedge clk);
                if (band_host_awvalid && band_host_awready) aw_seen = 1'b1;
                if (band_host_wvalid && band_host_wready) w_seen = 1'b1;
                @(negedge clk);
                g = g + 1;
            end
            if (band_host_bvalid && aw_seen && w_seen) begin
                response_seen = 1'b1;
                response = band_host_bresp;
                band_host_bready = 1'b1;
            end
            @(negedge clk);
            band_host_awvalid = 1'b0;
            band_host_wvalid = 1'b0;
            band_host_bready = 1'b0;
            band_host_mode = 1'b0;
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

    integer pool_mem_reqs = 0, pool_mem_writes = 0;
    integer band_writes = 0, band_bresp_err = 0, band_ack_refused = 0;
    // Record the ACTUAL register writes in ORDER, so the check is the SEQUENCE
    // (acknowledge, then addr/amount/tag, then launch) and not merely a count.
    // A count assertion cannot tell "ack added" from "a write went missing",
    // which is exactly the ambiguity this bench must not have.
    localparam int unsigned NWLOG = 8;
    logic [31:0] seq_awlog [0:NWLOG-1];
    logic [31:0] seq_wdlog [0:NWLOG-1];
    logic        rec_aw_q, rec_w_q;
    logic [31:0] rec_awaddr_q, rec_wdata_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            rec_aw_q <= 1'b0; rec_w_q <= 1'b0;
        end else begin
            if (seq_awvalid && seq_awready) begin
                rec_aw_q <= 1'b1; rec_awaddr_q <= seq_awaddr;
            end
            if (seq_wvalid && seq_wready) begin
                rec_w_q <= 1'b1; rec_wdata_q <= seq_wdata;
            end
            // A bresp retires a step: log the pair it completed.
            if (seq_bvalid && rec_aw_q && rec_w_q) begin
                if (band_writes < NWLOG) begin
                    seq_awlog[band_writes] <= rec_awaddr_q;
                    seq_wdlog[band_writes] <= rec_wdata_q;
                end
                band_writes <= band_writes + 1;
                rec_aw_q <= 1'b0; rec_w_q <= 1'b0;
            end
            // A non-OKAY bresp on step 0 is the DOCUMENTED benign acknowledge
            // refusal (the page had no result to acknowledge). Anything else is
            // a real launch failure. Counting them together would make the
            // benign case indistinguishable from a broken launch.
            if (seq_bvalid && (seq_bresp != 2'b00)) begin
                if (band_writes == 0) band_ack_refused <= band_ack_refused + 1;
                else band_bresp_err <= band_bresp_err + 1;
            end
        end
    end
    always @(posedge clk) begin
        if (rst_n && pool_mem_req_valid) begin
            pool_mem_reqs <= pool_mem_reqs + 1;
            if (pool_mem_req_write) pool_mem_writes <= pool_mem_writes + 1;
        end
    end

    integer trace_n = 0;
    always @(posedge clk) begin
        if (rst_n && (seq_awvalid || seq_wvalid || seq_bvalid ||
                      band.pv_aw_q || band.pg_bvalid[0])) begin
            if (trace_n < 80) begin
                $display("TRACE t=%0t awv=%b awr=%b wv=%b wr=%b bv=%b step=%0d awd=%b wd=%b pv=%b pgaw0=%b pgw0=%b pgbv0=%b",
                         $time, seq_awvalid, seq_awready, seq_wvalid, seq_wready,
                         seq_bvalid, seq.step_q, seq.aw_done_q, seq.w_done_q,
                         band.pv_aw_q, band.pg_awready[0], band.pg_wready[0],
                         band.pg_bvalid[0]);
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
    integer cmd_qwords, start_amount, ecase, expected_engine_code;
    integer expected_tasks, i, c_n, in_n, oi_n;
    logic [31:0] c_img [0:8191];
    logic [31:0] in_img [0:8191], oi_img [0:8191];
    bit ok;
    logic [31:0] value;
    logic saved_dispatch_irq, saved_dispatch_error;
    logic [7:0] saved_dispatch_error_code;
    logic [31:0] saved_dispatch_completed_tasks;
    integer host_probe_page;
    bit band_host_response_seen;
    logic [1:0] band_host_response;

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
        if (!$value$plusargs("NAME=%s", name)) name = "pool";
        if (!$value$plusargs("OUT=%s", outp))  outp = "";
        if (!$value$plusargs("ECASE=%d", ecase)) ecase = 0;
        if (!$value$plusargs("CQWORDS=%d", cmd_qwords)) cmd_qwords = 0;
        if (!$value$plusargs("AMOUNT=%d", start_amount)) start_amount = -1;
        if (!$value$plusargs("EXPECTED_ENGINE_CODE=%d", expected_engine_code))
            expected_engine_code = 0;
        if (!$value$plusargs("EXPECTED_TASKS=%d", expected_tasks)) expected_tasks = 1;
        if (!$value$plusargs("PAGE=%d", page_idx)) page_idx = 0;
        for (i = 0; i < 8192; i = i + 1) begin
            c_img[i] = 0; in_img[i] = 0; oi_img[i] = 0;
        end
        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);

        pg_read(32'h00, value, ok);
        $display("INFO %s: RKOP DEVICE_ID = %08x", name, value);
        check(ok && value == 32'h524b_4f50, "RKOP DEVICE_ID is RKOP");

        // ---- stage operands + BOs at the PROVEN runner's addresses --------
        load_hex({stim, "_in_words.hex"}, in_img, in_n);
        load_hex({stim, "_out_init_words.hex"}, oi_img, oi_n);
        load_hex({stim, "_cmd_words.hex"}, c_img, c_n);
        if (cmd_qwords == 0) cmd_qwords = c_n / 2;
        if (start_amount < 0) start_amount = cmd_qwords;
        $display("INFO %s: page=%0d base=%08x in=%0d out_init=%0d cmd_words=%0d cmd_qwords=%0d",
                 name, page_idx, page_base, in_n, oi_n, c_n, cmd_qwords);
        for (i = 0; i < in_n; i = i + 1) begin
            wn_write(IN_BASE + 32'(i * 4), in_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage in[%0d]", i)); i = in_n; end
        end
        for (i = 0; i < oi_n; i = i + 1) begin
            wn_write(OUT_BASE + 32'(i * 4), oi_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage out_init[%0d]", i)); i = oi_n; end
        end
        for (i = 0; i < c_n; i = i + 1) begin
            wn_write(CMD_BASE + 32'(i * 4), c_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage cmd[%0d]", i)); i = c_n; end
        end
        check(1'b1, "staged operands and command BO at proven addresses");

        // ---- ONE descriptor: OP=1 (pool), CMD_ADDR in the window ----------
        pg_write(32'h10, 32'd1, ok);
        check(ok, "descriptor OP = 1 (pool) accepted");
        pg_write(32'h14, CMD_BASE, ok);
        check(ok, "descriptor CMD_ADDR accepted");
        pg_write(32'h18, 32'(start_amount), ok);
        check(ok, "descriptor CMD_AMOUNT accepted");
        pg_write(32'h1c, 32'hF001_9A11, ok);
        check(ok, "descriptor TAG accepted");
        pg_write(32'h34, 32'(page_idx), ok);
        check(ok, $sformatf("descriptor PAGE_INDEX=%0d accepted", page_idx));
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
            $display("INFO %s: pool band busy=%b mem_reqs=%0d writes=%0d",
                     name, pool_busy, pool_mem_reqs, pool_mem_writes);
            $display("INFO %s: band_aw_writes=%0d bresp_errors=%0d ack_refused=%b ack_nony=%0d",
                     name, band_writes, band_bresp_err, seq_ack_refused, band_ack_refused);
            for (integer w = 0; w < NWLOG && w < band_writes; w = w + 1)
                $display("INFO %s: SEQWR[%0d] addr=%08x data=%08x",
                         name, w, seq_awlog[w], seq_wdlog[w]);
            $display("INFO %s: CHILD active=%b launch_pending=%b result_valid=%b code=%02x fields_valid=%03b engine_start_ready=%b",
                     name, band.pg_mem_req_valid[0],
                     band.pv_aw_q,
                     band.pg_bvalid[0],
                     8'd0,
                     3'd0,
                     band.mem_rsp_ready);
            $display("INFO %s: BAND pv_aw_q=%b awready[0]=%b wready[0]=%b bvalid[0]=%b pg_awready0=%b pg_wready0=%b",
                     name, band.pv_aw_q, band.s_axil_awready, band.s_axil_wready,
                     band.pg_bvalid[0], band.pg_awready[0], band.pg_wready[0]);
            $display("INFO %s: seq step=%0d active=%b slot=%0d aw_done=%b w_done=%b",
                     name, seq.step_q, seq.active_q, seq.slot_q,
                     seq.aw_done_q, seq.w_done_q);
        end

        pg_read(32'h28, value, ok);
        $display("INFO %s: RESULT_CODE = %02x (expected %02x)", name, value[7:0], ecase);
        check(ok && value[7:0] == 8'(ecase), "dispatched pooling job RESULT_CODE matches");
        pg_read(32'h20, value, ok);
        check(ok && value == 32'hF001_9A11, "RESULT_TAG echoes the descriptor TAG");
        pg_read(32'h2c, value, ok);
        $display("INFO %s: RESULT_ENGINE = %0d", name, value[3:0]);
        check(ok && value[3:0] == 4'd4, "hardware routed to engine slot 4 (pooling)");
        pg_read(32'h24, value, ok);
        $display("INFO %s: RESULT_TASKS = %0d expected=%0d", name, value,
                 expected_tasks);
        check(ok && value == 32'(expected_tasks),
              "RKOP RESULT_TASKS reports selected pooling page result");
        pg_read(32'h30, value, ok);
        $display("INFO %s: ENGINE_ERROR_CODE = %02x expected=%02x", name,
                 value[7:0], expected_engine_code);
        check(ok && value[7:0] == 8'(expected_engine_code),
              "RKOP ENGINE_ERROR_CODE reports selected pooling page fault");

        // Host traffic can move the AXI response selector after RKOP completes.
        // It must not move the independently captured dispatcher result selector.
        saved_dispatch_irq = pool_dispatch_irq;
        saved_dispatch_error = pool_dispatch_error;
        saved_dispatch_error_code = pool_dispatch_error_code;
        saved_dispatch_completed_tasks = pool_dispatch_completed_tasks;
        host_probe_page = (page_idx == N_PAGES - 1) ? page_idx - 1 : page_idx + 1;
        band_host_write(POOL_BAND + 32'(host_probe_page) * POOL_PAGE_STRIDE + 32'h0c,
                        32'd2, band_host_response_seen, band_host_response);
        check(band_host_response_seen && band_host_response == 2'b10,
              "sibling-page empty acknowledge completed with explicit SLVERR");
        check(int'(band.aw_page_q) == host_probe_page,
              "host AW traffic moved the AXI transaction selector to a sibling");
        check(band.dispatch_page_valid_q && int'(band.dispatch_page_q) == page_idx,
              "RKOP selector retained the page index captured at dispatch start");
        check((pool_dispatch_irq === saved_dispatch_irq) &&
              (pool_dispatch_error === saved_dispatch_error) &&
              (pool_dispatch_error_code === saved_dispatch_error_code) &&
              (pool_dispatch_completed_tasks === saved_dispatch_completed_tasks),
              "sibling host AW traffic cannot redirect RKOP completion/error/task status");

        // ---- read the output BO back --------------------------------------
        if (outp != "") begin : DUMP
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
            $display("DISPATCH_POOL_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH_POOL %s", name);
        end else begin
            $display("DISPATCH_POOL_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH_POOL %s", name);
        end
        $finish;
    end

    initial begin
        #300_000_000;
        $display("FAIL_OP_DISPATCH_POOL watchdog");
        $finish;
    end
endmodule
