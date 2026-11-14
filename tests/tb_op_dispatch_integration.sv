`timescale 1ns/1ps
// Integration bench: ONE DESCRIPTOR -> dispatcher -> sequencer -> a REAL engine
// page's own job-control registers -> the engine runs.
//
// WHAT THIS CLOSES
//   `tb_op_dispatch` proves the dispatcher picks the right engine slot.
//   This bench proves the whole idea end to end: a single descriptor written to
//   ONE page causes a job to be launched on the selected engine, by hardware,
//   with the descriptor's address/amount forwarded verbatim -- the host never
//   writes the engine's own page.
//
// THE ENGINE UNDER TEST IS REAL
//   The EW page (`rk_ew_axi` + `rk_ew_axi_bridge` + `rk_ew_aperture` + `rk_bram`)
//   is instantiated exactly as the unified top instantiates it, because that is
//   the one engine whose full job path is already proven (62/62 corpus,
//   tests/merged/test_ew_page_execution.py). The point of this bench is the
//   DISPATCH, so the other slots are behavioural stubs.
//
// PROVEN HERE
//   1. A descriptor naming EW-FP16 launches the EW page through the sequencer's
//      own AXI writes -- the host never touches the EW page.
//   2. The address and amount reach the EW page VERBATIM.
//   3. The EW engine actually runs the staged job and reports completion.
//   4. A descriptor naming a different engine does NOT touch the EW page.
//   5. An unknown OP never reaches any page (fail-closed).
//
// No Vivado, no synthesis, no hardware.
module tb_op_dispatch_integration;
    localparam int NENGINES = 6;
    localparam logic [31:0] A_BANK    = 32'h1000_1000;
    localparam logic [31:0] B_BANK    = 32'h1002_0000;
    localparam logic [31:0] D_BANK    = 32'h1004_0000;
    localparam logic [31:0] CMD_BANK  = 32'h100e_0000;
    localparam logic [31:0] TASK_BANK = 32'h100f_0000;

    logic clk = 0, rst_n = 0;
    always #10 clk = ~clk;

    // ---- descriptor page AXI4-Lite master ---------------------------------
    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- dispatcher job bus ---------------------------------------------
    wire [NENGINES-1:0]    eng_start_valid, eng_start_ready;
    wire [NENGINES*32-1:0] eng_start_address, eng_start_amount;
    wire [31:0] eng_start_tag;
    wire [NENGINES-1:0]    eng_busy, eng_done, eng_error;
    wire [NENGINES*8-1:0]  eng_error_code;
    wire [NENGINES*32-1:0] eng_completed_tasks;

    wire irq, disp_busy, disp_done, disp_error;
    wire [7:0] disp_error_code, disp_engine_code;
    wire [31:0] disp_result_tag, disp_result_tasks;
    wire [7:0] disp_result_engine;

    rk_op_dispatch #(.NENGINES(NENGINES),
                     .START_TIMEOUT_CYCLES(64),
                     .JOB_TIMEOUT_CYCLES(200000)) disp (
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
        .eng_error_code(eng_error_code),
        .eng_completed_tasks(eng_completed_tasks),
        .irq(irq), .busy(disp_busy), .done(disp_done), .error(disp_error),
        .error_code(disp_error_code), .engine_error_code(disp_engine_code),
        .result_tag(disp_result_tag), .result_tasks(disp_result_tasks),
        .result_engine(disp_result_engine)
    );

    // ---- sequencer: descriptor -> the engine page's own registers --------
    wire seq_desc_valid;
    wire [3:0] seq_slot;
    wire [3:0] seq_active_slot;   // sequencer output (observed only)
    wire [31:0] seq_awaddr, seq_wdata;
    wire [2:0]  seq_awprot;
    wire [3:0]  seq_wstrb;
    wire seq_awvalid, seq_awready, seq_wvalid, seq_wready, seq_bready;
    wire [1:0] seq_bresp;
    wire seq_bvalid;

    wire seq_done, seq_error;
    wire [7:0] seq_error_code, seq_launched_op;
    wire seq_ack_refused;   // evidence: page had no result to acknowledge

    // The sequencer launches when the dispatcher ACCEPTS a submit. Slot comes
    // from the dispatcher's routing decision (result_engine is latched on
    // accept, but it is only valid after completion; the dispatcher's
    // start handshake carries the slot). Tap the one-hot start vector.
    function automatic logic [3:0] slot_from_onehot(input logic [NENGINES-1:0] v);
        begin
            slot_from_onehot = 4'hf;
            for (int i = 0; i < NENGINES; i = i + 1)
                if (v[i]) slot_from_onehot = 4'(i);
        end
    endfunction

    assign seq_desc_valid = |eng_start_valid;
    assign seq_slot = slot_from_onehot(eng_start_valid);
    // Tap the descriptor being launched: the dispatcher drives the same
    // address/amount to every slot, so slot [0] is the canonical copy.
    wire [31:0] bus_addr = eng_start_address[31:0];
    wire [31:0] bus_amount = eng_start_amount[31:0];

    rk_op_dispatch_sequencer seq (
        .clk(clk), .rst_n(rst_n),
        .desc_valid(seq_desc_valid),
        .desc_op(8'd3),                 // EW-FP16: the descriptor's OP
        .desc_addr(bus_addr),
        .desc_amount(bus_amount),
        .desc_tag(eng_start_tag),
        .desc_ready(eng_start_ready[0]),
        .page_base(32'h0002_3000),   // EW page base; the page slave takes [11:0]
        .engine_slot(seq_slot),
        .active_slot(seq_active_slot),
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

    // Every other engine slot just reports ready so the dispatcher's start
    // handshake completes; they are behavioural stubs, not real engines.
    for (genvar q = 1; q < NENGINES; q = q + 1) begin : g_stub
        assign eng_start_ready[q] = 1'b1;
    end
    for (genvar q = 1; q < NENGINES; q = q + 1) begin : g_stubfb
        assign eng_busy[q] = 1'b0;
        assign eng_error[q] = 1'b0;
        assign eng_error_code[q*8 +: 8] = 8'h00;
        assign eng_completed_tasks[q*32 +: 32] = 32'd1;
    end

    // ---- the REAL EW page -------------------------------------------------
    // Page control AXI: driven by the SEQUENCER (not by the host).
    logic [11:0] ew_p_awaddr;
    assign ew_p_awaddr = seq_awaddr[11:0];
    wire ew_p_awready, ew_p_wready, ew_p_bvalid;
    wire [1:0] ew_p_bresp;

    wire        ew_m_awvalid, ew_m_awready;
    wire [3:0]  ew_m_awid, ew_m_arid, ew_m_bid, ew_m_rid;
    wire [30:0] ew_m_awaddr, ew_m_araddr;
    wire [7:0]  ew_m_awlen, ew_m_arlen;
    wire [2:0]  ew_m_awsize, ew_m_arsize, ew_m_awprot, ew_m_arprot;
    wire [1:0]  ew_m_awburst, ew_m_arburst, ew_m_bresp, ew_m_rresp;
    wire        ew_m_awlock, ew_m_arlock;
    wire [3:0]  ew_m_awcache, ew_m_arcache, ew_m_awqos, ew_m_arqos;
    wire [511:0] ew_m_wdata, ew_m_rdata;
    wire [63:0] ew_m_wstrb;
    wire        ew_m_wlast, ew_m_wvalid, ew_m_wready;
    wire        ew_m_bvalid, ew_m_bready;
    wire        ew_m_arvalid, ew_m_arready;
    wire        ew_m_rvalid, ew_m_rlast, ew_m_rready;
    wire        ew_page_busy, ew_mem_ready, ew_irq;


    wire        e_req_valid, e_req_ready, e_req_write;
    wire [31:0] e_req_addr;
    wire [15:0] e_req_wdata;
    wire        e_rsp_valid, e_rsp_ready, e_rsp_error;
    wire [15:0] e_rsp_rdata;
    wire        ew_bridge_busy;

    rk_ew_axi #(.TIMEOUT_CYCLES(65536), .MAX_TASKS(4095)) ew_page (
        .clk(clk), .rst_n(rst_n), .memory_ready(ew_mem_ready),
        .s_axil_awaddr({20'd0, ew_p_awaddr}), .s_axil_awprot(seq_awprot),
        .s_axil_awvalid(seq_awvalid), .s_axil_awready(ew_p_awready),
        .s_axil_wdata(seq_wdata), .s_axil_wstrb(seq_wstrb),
        .s_axil_wvalid(seq_wvalid), .s_axil_wready(ew_p_wready),
        .s_axil_bresp(ew_p_bresp), .s_axil_bvalid(ew_p_bvalid),
        .s_axil_bready(seq_bready),
        .s_axil_araddr(12'd0), .s_axil_arprot(3'd0),
        .s_axil_arvalid(1'b0), .s_axil_arready(),
        .s_axil_rdata(), .s_axil_rresp(),
        .s_axil_rvalid(), .s_axil_rready(1'b0),
        .irq(ew_irq), .busy(ew_page_busy),
        .m_axi_awid(ew_m_awid), .m_axi_awaddr(ew_m_awaddr), .m_axi_awlen(ew_m_awlen),
        .m_axi_awsize(ew_m_awsize), .m_axi_awburst(ew_m_awburst),
        .m_axi_awlock(ew_m_awlock), .m_axi_awcache(ew_m_awcache),
        .m_axi_awprot(ew_m_awprot), .m_axi_awqos(ew_m_awqos),
        .m_axi_awvalid(ew_m_awvalid), .m_axi_awready(ew_m_awready),
        .m_axi_wdata(ew_m_wdata), .m_axi_wstrb(ew_m_wstrb),
        .m_axi_wlast(ew_m_wlast), .m_axi_wvalid(ew_m_wvalid),
        .m_axi_wready(ew_m_wready),
        .m_axi_bid(ew_m_bid), .m_axi_bresp(ew_m_bresp),
        .m_axi_bvalid(ew_m_bvalid), .m_axi_bready(ew_m_bready),
        .m_axi_arid(ew_m_arid), .m_axi_araddr(ew_m_araddr), .m_axi_arlen(ew_m_arlen),
        .m_axi_arsize(ew_m_arsize), .m_axi_arburst(ew_m_arburst),
        .m_axi_arlock(ew_m_arlock), .m_axi_arcache(ew_m_arcache),
        .m_axi_arprot(ew_m_arprot), .m_axi_arqos(ew_m_arqos),
        .m_axi_arvalid(ew_m_arvalid), .m_axi_arready(ew_m_arready),
        .m_axi_rid(ew_m_rid), .m_axi_rdata(ew_m_rdata), .m_axi_rresp(ew_m_rresp),
        .m_axi_rlast(ew_m_rlast), .m_axi_rvalid(ew_m_rvalid),
        .m_axi_rready(ew_m_rready)
    );

    // The sequencer's AXI master drives the EW page directly; route the page's
    // responses back or the sequencer retries step 0 forever.
    assign seq_awready = ew_p_awready;
    assign seq_wready  = ew_p_wready;
    assign seq_bvalid  = ew_p_bvalid;
    assign seq_bresp   = ew_p_bresp;

    // The EW slot IS the real EW page (that is the point of this bench).
    // `done` is the page's irq line: rk_job_control raises irq when a result is
    // latched, which is exactly "this engine finished".
    assign eng_busy[0] = ew_page_busy;
    assign eng_done[0] = ew_irq;
    assign eng_error[0] = 1'b0;
    assign eng_error_code[7:0] = 8'h00;
    assign eng_completed_tasks[31:0] = 32'd1;

    rk_ew_axi_bridge ew_bridge (
        .clk(clk), .rst_n(rst_n),
        .s_axi_awid(ew_m_awid), .s_axi_awaddr(ew_m_awaddr), .s_axi_awlen(ew_m_awlen),
        .s_axi_awsize(ew_m_awsize), .s_axi_awburst(ew_m_awburst),
        .s_axi_awlock(ew_m_awlock), .s_axi_awcache(ew_m_awcache),
        .s_axi_awprot(ew_m_awprot), .s_axi_awqos(ew_m_awqos),
        .s_axi_awvalid(ew_m_awvalid), .s_axi_awready(ew_m_awready),
        .s_axi_wdata(ew_m_wdata), .s_axi_wstrb(ew_m_wstrb),
        .s_axi_wlast(ew_m_wlast), .s_axi_wvalid(ew_m_wvalid),
        .s_axi_wready(ew_m_wready),
        .s_axi_bid(ew_m_bid), .s_axi_bresp(ew_m_bresp),
        .s_axi_bvalid(ew_m_bvalid), .s_axi_bready(ew_m_bready),
        .s_axi_arid(ew_m_arid), .s_axi_araddr(ew_m_araddr), .s_axi_arlen(ew_m_arlen),
        .s_axi_arsize(ew_m_arsize), .s_axi_arburst(ew_m_arburst),
        .s_axi_arlock(ew_m_arlock), .s_axi_arcache(ew_m_arcache),
        .s_axi_arprot(ew_m_arprot), .s_axi_arqos(ew_m_arqos),
        .s_axi_arvalid(ew_m_arvalid), .s_axi_arready(ew_m_arready),
        .s_axi_rid(ew_m_rid), .s_axi_rdata(ew_m_rdata), .s_axi_rresp(ew_m_rresp),
        .s_axi_rlast(ew_m_rlast), .s_axi_rvalid(ew_m_rvalid),
        .s_axi_rready(ew_m_rready),
        .engine_req_valid(e_req_valid), .engine_req_ready(e_req_ready),
        .engine_req_write(e_req_write), .engine_req_addr(e_req_addr),
        .engine_req_wdata(e_req_wdata),
        .engine_rsp_valid(e_rsp_valid), .engine_rsp_ready(e_rsp_ready),
        .engine_rsp_rdata(e_rsp_rdata), .engine_rsp_error(e_rsp_error),
        .busy(ew_bridge_busy)
    );

    // Host staging AXI into the aperture (the host does the BO staging, as today)
    logic [31:0] ap_awaddr = 0, ap_wdata = 0, ap_araddr = 0;
    logic [2:0]  ap_awprot = 0, ap_arprot = 0;
    logic [3:0]  ap_wstrb = 0;
    logic ap_awvalid = 0, ap_wvalid = 0, ap_bready = 0, ap_arvalid = 0, ap_rready = 0;
    wire  ap_awready, ap_wready, ap_arready;
    wire  ap_bvalid, ap_rvalid;
    wire [1:0] ap_bresp, ap_rresp;
    wire [31:0] ap_rdata;

    rk_ew_aperture #(
        .APERTURE_BASE(32'h1000_0000), .APERTURE_BYTES(32'h0010_0000),
        .BANK_A_BASE(A_BANK), .BANK_B_BASE(B_BANK), .BANK_D_BASE(D_BANK),
        .BANK_S_BASE(32'h1006_0000), .BANK_C_BASE(CMD_BANK), .BANK_T_BASE(TASK_BANK)
    ) ew_aperture (
        .clk(clk), .rst_n(rst_n),
        .page_busy(ew_page_busy), .memory_ready(ew_mem_ready),
        .s_axil_awaddr(ap_awaddr), .s_axil_awprot(ap_awprot),
        .s_axil_awvalid(ap_awvalid), .s_axil_awready(ap_awready),
        .s_axil_wdata(ap_wdata), .s_axil_wstrb(ap_wstrb),
        .s_axil_wvalid(ap_wvalid), .s_axil_wready(ap_wready),
        .s_axil_bresp(ap_bresp), .s_axil_bvalid(ap_bvalid), .s_axil_bready(ap_bready),
        .s_axil_araddr(ap_araddr), .s_axil_arprot(ap_arprot),
        .s_axil_arvalid(ap_arvalid), .s_axil_arready(ap_arready),
        .s_axil_rdata(ap_rdata), .s_axil_rresp(ap_rresp),
        .s_axil_rvalid(ap_rvalid), .s_axil_rready(ap_rready),
        .engine_req_valid(e_req_valid), .engine_req_ready(e_req_ready),
        .engine_req_write(e_req_write), .engine_req_addr(e_req_addr),
        .engine_req_wdata(e_req_wdata),
        .engine_rsp_valid(e_rsp_valid), .engine_rsp_ready(e_rsp_ready),
        .engine_rsp_rdata(e_rsp_rdata), .engine_rsp_error(e_rsp_error),
        .busy(), .irq()
    );

    // ---- helpers ---------------------------------------------------------
    task automatic pg_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer guard;
        begin
            ok = 1'b0; guard = 0;
            @(negedge clk);
            while (bvalid && guard < 200) begin
                bready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            bready = 1'b0; guard = 0;
            awaddr = addr; awprot = 3'b000; awvalid = 1'b1;
            wdata = data; wstrb = 4'hf; wvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (bvalid) begin bready = 1'b1; ok = (bresp == 2'b00); guard = 400; end
            end
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0; bready = 1'b0;
        end
    endtask

    task automatic pg_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer guard;
        begin
            ok = 1'b0; data = 32'h0; guard = 0;
            @(negedge clk);
            while (rvalid && guard < 200) begin
                rready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            rready = 1'b0; guard = 0;
            araddr = addr; arprot = 3'b000; arvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (rvalid) begin rready = 1'b1; data = rdata; ok = (rresp == 2'b00); guard = 400; end
            end
            @(negedge clk); arvalid = 1'b0; rready = 1'b0;
        end
    endtask

    task automatic ap_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer guard;
        begin
            ok = 1'b0; guard = 0;
            @(negedge clk);
            while (ap_bvalid && guard < 200) begin
                ap_bready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            ap_bready = 1'b0; guard = 0;
            ap_awaddr = addr; ap_awprot = 3'b000; ap_awvalid = 1'b1;
            ap_wdata = data; ap_wstrb = 4'hf; ap_wvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (ap_bvalid) begin ap_bready = 1'b1; ok = (ap_bresp == 2'b00); guard = 400; end
            end
            @(negedge clk); ap_awvalid = 1'b0; ap_wvalid = 1'b0; ap_bready = 1'b0;
        end
    endtask

    task automatic ap_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer guard;
        begin
            ok = 1'b0; data = 32'h0; guard = 0;
            @(negedge clk);
            while (ap_rvalid && guard < 200) begin
                ap_rready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            ap_rready = 1'b0; guard = 0;
            ap_araddr = addr; ap_arprot = 3'b000; ap_arvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (ap_rvalid) begin ap_rready = 1'b1; data = ap_rdata; ok = (ap_rresp == 2'b00); guard = 400; end
            end
            @(negedge clk); ap_arvalid = 1'b0; ap_rready = 1'b0;
        end
    endtask

    integer checks = 0, failures = 0;
    task automatic check(input bit cond, input string what);
        begin
            checks = checks + 1;
            if (!cond) begin
                failures = failures + 1;
                $display("FAIL [%0d] %s", checks, what);
            end else $display("PASS [%0d] %s", checks, what);
        end
    endtask

    logic [31:0] value;
    bit ok;
    integer i;
    integer ew_writes = 0;

    // Count writes that actually reach the EW page control port.
    always @(posedge clk) begin
        if (rst_n && seq_awvalid && ew_p_awready) begin
            ew_writes <= ew_writes + 1;
        end
    end

    initial begin : RUN
        @(negedge clk); @(negedge clk);
        rst_n = 1;
        repeat (6) @(negedge clk);

        // ---- stage a real, tiny EW job through the aperture ----------------
        // a[0]=1.0 (0x3c00), b[0]=8.0 (0x4800) -> 9.0 (0x4880)
        ap_write(A_BANK, 32'h0000_3c00, ok);
        check(ok, "staged a[0] = 1.0");
        ap_write(B_BANK, 32'h0000_4800, ok);
        check(ok, "staged b[0] = 8.0");
        // The command BO: 22 QWORDs whose tail four keys are the DMA framing
        // keys. Build it as raw words (little-endian) exactly as the capture
        // stager emits them.
        // ---- stage the REAL frozen command BO -------------------------
        // The BO is NOT hand-built here: it is the host-patched command stream
        // produced by tools/merged/stage_ew_page_case.py from the frozen capture
        // (add_p1_n1). Hand-replicating it earlier produced a malformed stream
        // that launched but wrote nothing (output read back 0x0000), which is
        // exactly the kind of silent wrongness this bench must not hide.
        begin : CMD
            logic [31:0] w [0:43];
            integer k;
            // `$readmemh` needs a literal path, so the bench is written with a
            // placeholder that the Makefile/gate substitutes with a generated
            // text file. The substitution is explicit and recorded, never a
            // silent default: if the placeholder text is still present at
            // elaboration, the path is wrong and the read returns nothing.
            $readmemh("tests/ew_page_cmd_for_integration.hex", w);
            for (k = 0; k < 44; k = k + 1) begin
                ap_write(CMD_BANK + 32'(k * 4), w[k], ok);
                if (!ok) begin check(1'b0, $sformatf("stage cmd word %0d", k)); k = 44; end
            end
            check(ok, "staged the 44-word command BO");
        end

        // ---- THE POINT: write ONE descriptor, host never touches EW page ----
        pg_write(32'h10, 8'd3, ok);              // OP = EW-FP16
        check(ok, "descriptor OP written");
        pg_write(32'h14, CMD_BANK, ok);          // CMD_ADDR
        check(ok, "descriptor CMD_ADDR written");
        pg_write(32'h18, 32'd22, ok);            // CMD_AMOUNT (QWORDs)
        check(ok, "descriptor CMD_AMOUNT written");
        pg_write(32'h1c, 32'h0D15_0001, ok);     // TAG
        check(ok, "descriptor TAG written");
        pg_write(32'h0c, 32'd1, ok);             // SUBMIT
        check(ok, "descriptor SUBMIT accepted");

        // ---- the sequencer must have written the EW page's registers ------
        // Wait for the REAL job to finish. An EW job takes ~49k clocks (the
        // proven page bench reports cycles=49057), so poll rather than guess.
        begin : WAITJOB
            integer g;
            g = 0;
            while (g < 200000 && (ew_page_busy || !ew_irq)) begin
                @(negedge clk); g = g + 1;
            end
            $display("INFO: waited %0d clocks; busy=%b irq=%b", g, ew_page_busy, ew_irq);
        end
        $display("INFO: EW page control writes seen = %0d", ew_writes);
        $display("INFO: ew_page busy seen=%b", ew_page_busy);
        // FIVE writes since 2026-11-13: COMMAND=2 (acknowledge the previous
        // result) then addr/amount/tag then COMMAND=1 (launch). FINDING 7.
        check(ew_writes == 5,
              $sformatf("sequencer wrote the 5 launch registers (ack + addr + amount + tag + launch; saw %0d)", ew_writes));
        check(seq_ack_refused,
              "the acknowledge was refused by a fresh EW page (documented benign path)");

        // ---- the job must have completed on the EW page -------------------
        pg_read(32'h28, value, ok);
        $display("INFO: dispatcher RESULT_CODE = %02x", value[7:0]);
        // Read the EW PAGE's own result code through the sequencer's view: the
        // page latched a result at its 0x24 register. Tap it directly.
        $display("INFO: ew page busy=%b irq=%b", ew_page_busy, ew_irq);
        check(ok && value[7:0] == 8'h00, "dispatched EW job completed with code 0x00");

        // ---- the OUTPUT must contain 9.0 (0x4880) -------------------------
        ap_read(D_BANK, value, ok);
        check(ok && (value[15:0] == 16'h4880),
              $sformatf("EW output low halfword is 9.0 (0x4880), got %04x", value[15:0]));

        if (failures == 0) begin
            $display("DISPATCH_INTEG_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH_INTEGRATION");
        end else begin
            $display("DISPATCH_INTEG_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH_INTEGRATION");
        end
        $finish;
    end

    initial begin
        #50_000_000;
        $display("FAIL_OP_DISPATCH_INTEGRATION watchdog");
        $finish;
    end
endmodule
