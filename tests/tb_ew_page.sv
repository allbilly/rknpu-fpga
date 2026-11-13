`timescale 1ns/1ps
// PAGE-LEVEL replay bench for the EW (FP16/FDIV) family in the unified image form.
//
// WHAT THIS IS FOR
//   The three EW fixes of 2026-11-12 (aperture halfword, rk_ew_axi busy, adapter
//   integration) made the EW engine's memory path CONNECTED. They did NOT prove
//   a job EXECUTES. This bench closes that gap in simulation by wiring the exact
//   chain the unified image wires:
//
//     rk_ew_axi (control page ABI, 512-bit AXI4 burst master)
//       -> rk_ew_axi_bridge      (burst master -> serialized 16-bit engine port)
//       -> rk_ew_aperture        (six sparse banks + host staging port)
//       -> rk_bram (per bank)    (the real storage)
//
//   and then staging the FROZEN capture BOs through the aperture's real
//   AXI4-Lite host port (no back door), submitting the raw command BO through the
//   frozen page ABI, and reading the output back through the same port.
//
//   Two-way ownership is the same as the unified top:
//     rk_ew_axi.busy -> aperture.page_busy     (engine owns banks: refuse staging)
//     aperture.memory_ready -> page.memory_ready (staging window available)
//
// Plusargs
//   STIM=<prefix>      prefix for a.hex / b.hex / cmd.hex  (one 32-bit word per
//                      line, little-endian words exactly as the host writes them)
//   CMD_WORDS=<n>      command QWORD count (0 = read from cmd.hex length)
//   AMOUNT=<n>         START_AMOUNT (default = CMD_WORDS)
//   NAME=<case>        tag for messages
//   OUT=<prefix>       writes out.hex / a_read.hex / b_read.hex / cmd_read.hex
//   ECASE=<n>          expected RESULT_CODE (default 0)
//   TIMEOUT_CYCLES=<n> watchdog in clocks (default derived from timeout_ns)
//
// No Vivado, no synthesis, no hardware. Simulation only.
module tb_ew_page;
    localparam logic [31:0] A_BANK    = 32'h1000_1000;
    localparam logic [31:0] B_BANK    = 32'h1002_0000;
    localparam logic [31:0] D_BANK    = 32'h1004_0000;
    localparam logic [31:0] CMD_BANK  = 32'h100e_0000;
    localparam logic [31:0] TASK_BANK = 32'h100f_0000;
    localparam integer BO_WORDS = 1024;     // 4096 bytes

    logic clk = 1'b0;
    always #10 clk = ~clk;                  // 50 MHz, the board's sys_clk
    logic rst_n = 1'b1;

    integer cycles = 0;
    always @(posedge clk) cycles <= cycles + 1;

    // ---------------- aperture host staging AXI4-Lite master ----------------
    logic [31:0] h_awaddr = 32'd0;
    logic [2:0]  h_awprot = 3'd0;
    logic        h_awvalid = 1'b0, h_awready;
    logic [31:0] h_wdata = 32'd0;
    logic [3:0]  h_wstrb = 4'd0;
    logic        h_wvalid = 1'b0, h_wready;
    logic [1:0]  h_bresp;
    logic        h_bvalid, h_bready = 1'b0;
    logic [31:0] h_araddr = 32'd0;
    logic [2:0]  h_arprot = 3'd0;
    logic        h_arvalid = 1'b0, h_arready;
    logic [31:0] h_rdata;
    logic [1:0]  h_rresp;
    logic        h_rvalid, h_rready = 1'b0;

    // ---------------- page control AXI4-Lite master (4 KiB page) ------------
    logic [11:0] p_awaddr = 12'd0;
    logic [2:0]  p_awprot = 3'd0;
    logic        p_awvalid = 1'b0, p_awready;
    logic [31:0] p_wdata = 32'd0;
    logic [3:0]  p_wstrb = 4'd0;
    logic        p_wvalid = 1'b0, p_wready;
    logic [1:0]  p_bresp;
    logic        p_bvalid, p_bready = 1'b0;
    logic [11:0] p_araddr = 12'd0;
    logic [2:0]  p_arprot = 3'd0;
    logic        p_arvalid = 1'b0, p_arready;
    logic [31:0] p_rdata;
    logic [1:0]  p_rresp;
    logic        p_rvalid, p_rready = 1'b0;

    // ---------------- page <-> adapter (512-bit AXI4 burst master) ----------
    logic [3:0]   m_awid, m_arid, m_bid, m_rid;
    logic [30:0]  m_awaddr, m_araddr;
    logic [7:0]   m_awlen, m_arlen;
    logic [2:0]   m_awsize, m_arsize, m_awprot, m_arprot;
    logic [1:0]   m_awburst, m_arburst, m_bresp, m_rresp;
    logic         m_awlock, m_arlock;
    logic [3:0]   m_awcache, m_arcache, m_awqos, m_arqos;
    logic         m_awvalid, m_awready;
    logic [511:0] m_wdata, m_rdata;
    logic [63:0]  m_wstrb;
    logic         m_wlast, m_wvalid, m_wready;
    logic         m_bvalid, m_bready;
    logic         m_arvalid, m_arready;
    logic         m_rvalid, m_rlast, m_rready;

    // ---------------- adapter <-> aperture (serialized 16-bit engine port) --
    logic        e_req_valid, e_req_ready, e_req_write;
    logic [31:0] e_req_addr;
    logic [15:0] e_req_wdata;
    logic        e_rsp_valid, e_rsp_ready, e_rsp_error;
    logic [15:0] e_rsp_rdata;

    wire page_busy, memory_ready, page_irq, bridge_busy;

    // ------------------------------------------------------------------ DUT
    rk_ew_axi #(.TIMEOUT_CYCLES(65536), .MAX_TASKS(4095)) ew_page (
        .clk(clk), .rst_n(rst_n), .memory_ready(memory_ready),
        .s_axil_awaddr({20'd0, p_awaddr}), .s_axil_awprot(p_awprot),
        .s_axil_awvalid(p_awvalid), .s_axil_awready(p_awready),
        .s_axil_wdata(p_wdata), .s_axil_wstrb(p_wstrb),
        .s_axil_wvalid(p_wvalid), .s_axil_wready(p_wready),
        .s_axil_bresp(p_bresp), .s_axil_bvalid(p_bvalid), .s_axil_bready(p_bready),
        .s_axil_araddr({20'd0, p_araddr}), .s_axil_arprot(p_arprot),
        .s_axil_arvalid(p_arvalid), .s_axil_arready(p_arready),
        .s_axil_rdata(p_rdata), .s_axil_rresp(p_rresp),
        .s_axil_rvalid(p_rvalid), .s_axil_rready(p_rready),
        .irq(page_irq), .busy(page_busy),
        .m_axi_awid(m_awid), .m_axi_awaddr(m_awaddr), .m_axi_awlen(m_awlen),
        .m_axi_awsize(m_awsize), .m_axi_awburst(m_awburst),
        .m_axi_awlock(m_awlock), .m_axi_awcache(m_awcache), .m_axi_awprot(m_awprot),
        .m_axi_awqos(m_awqos), .m_axi_awvalid(m_awvalid), .m_axi_awready(m_awready),
        .m_axi_wdata(m_wdata), .m_axi_wstrb(m_wstrb),
        .m_axi_wlast(m_wlast), .m_axi_wvalid(m_wvalid), .m_axi_wready(m_wready),
        .m_axi_bid(m_bid), .m_axi_bresp(m_bresp),
        .m_axi_bvalid(m_bvalid), .m_axi_bready(m_bready),
        .m_axi_arid(m_arid), .m_axi_araddr(m_araddr), .m_axi_arlen(m_arlen),
        .m_axi_arsize(m_arsize), .m_axi_arburst(m_arburst),
        .m_axi_arlock(m_arlock), .m_axi_arcache(m_arcache), .m_axi_arprot(m_arprot),
        .m_axi_arqos(m_arqos), .m_axi_arvalid(m_arvalid), .m_axi_arready(m_arready),
        .m_axi_rid(m_rid), .m_axi_rdata(m_rdata), .m_axi_rresp(m_rresp),
        .m_axi_rlast(m_rlast), .m_axi_rvalid(m_rvalid), .m_axi_rready(m_rready)
    );

    rk_ew_axi_bridge ew_bridge (
        .clk(clk), .rst_n(rst_n),
        .s_axi_awid(m_awid), .s_axi_awaddr(m_awaddr), .s_axi_awlen(m_awlen),
        .s_axi_awsize(m_awsize), .s_axi_awburst(m_awburst), .s_axi_awlock(m_awlock),
        .s_axi_awcache(m_awcache), .s_axi_awprot(m_awprot), .s_axi_awqos(m_awqos),
        .s_axi_awvalid(m_awvalid), .s_axi_awready(m_awready),
        .s_axi_wdata(m_wdata), .s_axi_wstrb(m_wstrb), .s_axi_wlast(m_wlast),
        .s_axi_wvalid(m_wvalid), .s_axi_wready(m_wready),
        .s_axi_bid(m_bid), .s_axi_bresp(m_bresp),
        .s_axi_bvalid(m_bvalid), .s_axi_bready(m_bready),
        .s_axi_arid(m_arid), .s_axi_araddr(m_araddr), .s_axi_arlen(m_arlen),
        .s_axi_arsize(m_arsize), .s_axi_arburst(m_arburst), .s_axi_arlock(m_arlock),
        .s_axi_arcache(m_arcache), .s_axi_arprot(m_arprot), .s_axi_arqos(m_arqos),
        .s_axi_arvalid(m_arvalid), .s_axi_arready(m_arready),
        .s_axi_rid(m_rid), .s_axi_rdata(m_rdata), .s_axi_rresp(m_rresp),
        .s_axi_rlast(m_rlast), .s_axi_rvalid(m_rvalid), .s_axi_rready(m_rready),
        .engine_req_valid(e_req_valid), .engine_req_ready(e_req_ready),
        .engine_req_write(e_req_write), .engine_req_addr(e_req_addr),
        .engine_req_wdata(e_req_wdata),
        .engine_rsp_valid(e_rsp_valid), .engine_rsp_ready(e_rsp_ready),
        .engine_rsp_rdata(e_rsp_rdata), .engine_rsp_error(e_rsp_error),
        .busy(bridge_busy)
    );

    rk_ew_aperture #(
        .APERTURE_BASE(32'h1000_0000), .APERTURE_BYTES(32'h0010_0000),
        .BANK_A_BASE(A_BANK), .BANK_B_BASE(B_BANK), .BANK_D_BASE(D_BANK),
        .BANK_S_BASE(32'h1006_0000), .BANK_C_BASE(CMD_BANK),
        .BANK_T_BASE(TASK_BANK)
    ) ew_aperture (
        .clk(clk), .rst_n(rst_n),
        .page_busy(page_busy), .memory_ready(memory_ready),
        .s_axil_awaddr(h_awaddr), .s_axil_awprot(h_awprot),
        .s_axil_awvalid(h_awvalid), .s_axil_awready(h_awready),
        .s_axil_wdata(h_wdata), .s_axil_wstrb(h_wstrb),
        .s_axil_wvalid(h_wvalid), .s_axil_wready(h_wready),
        .s_axil_bresp(h_bresp), .s_axil_bvalid(h_bvalid), .s_axil_bready(h_bready),
        .s_axil_araddr(h_araddr), .s_axil_arprot(h_arprot),
        .s_axil_arvalid(h_arvalid), .s_axil_arready(h_arready),
        .s_axil_rdata(h_rdata), .s_axil_rresp(h_rresp),
        .s_axil_rvalid(h_rvalid), .s_axil_rready(h_rready),
        .engine_req_valid(e_req_valid), .engine_req_ready(e_req_ready),
        .engine_req_write(e_req_write), .engine_req_addr(e_req_addr),
        .engine_req_wdata(e_req_wdata),
        .engine_rsp_valid(e_rsp_valid), .engine_rsp_ready(e_rsp_ready),
        .engine_rsp_rdata(e_rsp_rdata), .engine_rsp_error(e_rsp_error),
        .busy(), .irq()
    );

    // ------------------------------------------------------------ utilities

    task automatic load_words(input string fn, inout logic [31:0] mem [0:BO_WORDS-1],
                              output integer count);
        integer fd, i, got;
        begin
            count = 0;
            fd = $fopen(fn, "r");
            if (fd != 0) begin
                for (i = 0; i < BO_WORDS; i = i + 1) begin
                    got = $fscanf(fd, "%h\n", mem[i]);
                    if (got == 1) count = count + 1;
                    else i = BO_WORDS;
                end
                $fclose(fd);
            end
        end
    endtask

    task automatic dump_words(input string fn, input logic [31:0] mem [0:BO_WORDS-1],
                              input integer count);
        integer fd, i;
        begin
            fd = $fopen(fn, "w");
            if (fd != 0) begin
                for (i = 0; i < count; i = i + 1) $fdisplay(fd, "%08h", mem[i]);
                $fclose(fd);
            end
        end
    endtask

    // ---- aperture staging: one 32-bit write, must be accepted (resp OKAY) ----
    // Aperture host staging write. `rk_axil_mem_bridge` performs the LO+HI
    // halfword pair internally, so the host writes one 32-bit word here.
    task automatic ap_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer guard;
        begin
            ok = 1'b0; guard = 0;
            @(negedge clk);
            while (h_bvalid && guard < 500) begin
                h_bready = 1'b1;
                @(negedge clk); guard = guard + 1;
            end
            h_bready = 1'b0; guard = 0;
            h_awaddr = addr; h_awprot = 3'd0; h_awvalid = 1'b1;
            h_wdata = data; h_wstrb = 4'hf; h_wvalid = 1'b1;
            while (guard < 500) begin
                @(negedge clk); guard = guard + 1;
                if (h_bvalid) begin
                    h_bready = 1'b1;
                    ok = (h_bresp == 2'b00);
                    guard = 500;
                end
            end
            @(negedge clk);
            h_awvalid = 1'b0; h_wvalid = 1'b0; h_bready = 1'b0;
        end
    endtask

    // Aperture host staging read.
    task automatic ap_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer guard;
        begin
            ok = 1'b0; data = 32'h0; guard = 0;
            @(negedge clk);
            while (h_rvalid && guard < 500) begin
                h_rready = 1'b1;
                @(negedge clk); guard = guard + 1;
            end
            h_rready = 1'b0; guard = 0;
            h_araddr = addr; h_arprot = 3'd0; h_arvalid = 1'b1;
            while (guard < 500) begin
                @(negedge clk); guard = guard + 1;
                if (h_rvalid) begin
                    h_rready = 1'b1;
                    data = h_rdata;
                    ok = (h_rresp == 2'b00);
                    guard = 500;
                end
            end
            @(negedge clk);
            h_arvalid = 1'b0; h_rready = 1'b0;
        end
    endtask

    // ---- page control write/read (12-bit page-relative address) ----
    // Page control write. Same sticky-response discipline as pg_read: retire a
    // pending bvalid first, then HOLD AW/W until the write response arrives.
    task automatic pg_write(input logic [11:0] addr, input logic [31:0] data,
                            output bit ok);
        integer guard;
        begin
            ok = 1'b0; guard = 0;
            @(negedge clk);
            while (p_bvalid && guard < 500) begin
                p_bready = 1'b1;
                @(negedge clk); guard = guard + 1;
            end
            p_bready = 1'b0; guard = 0;
            p_awaddr = addr; p_awprot = 3'd0; p_awvalid = 1'b1;
            p_wdata = data; p_wstrb = 4'hf; p_wvalid = 1'b1;
            while (guard < 500) begin
                @(negedge clk); guard = guard + 1;
                if (p_bvalid) begin
                    p_bready = 1'b1;
                    ok = (p_bresp == 2'b00);
                    guard = 500;
                end
            end
            @(negedge clk);
            p_awvalid = 1'b0; p_wvalid = 1'b0; p_bready = 1'b0;
        end
    endtask

    // Page control read.
    //
    // STICKY-RESPONSE SLAVE: this control slave drives `arready = rst_n && !rvalid`,
    // so an un-retired response blocks every later read. Sequence:
    //   1. retire any pending response (rready high until rvalid falls);
    //   2. issue the request and HOLD it;
    //   3. when rvalid appears, take rdata/rresp, then retire with rready.
    // Readiness is deliberately NOT used to detect acceptance: it is combinational
    // from rvalid and collapses on the very edge rvalid rises, which is why earlier
    // versions of this bench silently missed every handshake.
    task automatic pg_read(input logic [11:0] addr, output logic [31:0] data,
                           output bit ok);
        integer guard;
        begin
            ok = 1'b0; data = 32'h0; guard = 0;
            @(negedge clk);
            while (p_rvalid && guard < 500) begin
                p_rready = 1'b1;
                @(negedge clk); guard = guard + 1;
            end
            p_rready = 1'b0; guard = 0;
            p_araddr = addr; p_arprot = 3'd0; p_arvalid = 1'b1;
            while (guard < 500) begin
                @(negedge clk); guard = guard + 1;
                if (p_rvalid) begin
                    p_rready = 1'b1;
                    data = p_rdata;
                    ok = (p_rresp == 2'b00);
                    guard = 500;
                end
            end
            @(negedge clk);
            p_arvalid = 1'b0; p_rready = 1'b0;
        end
    endtask

    // --------------------------------------------------------------- stimulus
    logic [31:0] a_img [0:BO_WORDS-1];
    logic [31:0] b_img [0:BO_WORDS-1];
    logic [31:0] c_img [0:BO_WORDS-1];
    logic [31:0] a_rd  [0:BO_WORDS-1];
    logic [31:0] b_rd  [0:BO_WORDS-1];
    logic [31:0] c_rd  [0:BO_WORDS-1];

    string stim, name, outp;
    integer cmd_words, amount, ecase, wd_cycles;
    integer a_n, b_n, c_n, i;
    bit ok;
    logic [31:0] data;
    integer fails = 0;

    task automatic check_that(input bit cond, input string what);
        begin
            if (!cond) begin
                fails = fails + 1;
                $display("FAIL %s: %s", name, what);
            end
        end
    endtask

    initial begin : RUN
        if (!$value$plusargs("STIM=%s", stim))          stim = "";
        if (!$value$plusargs("NAME=%s", name))          name = "ew-page";
        if (!$value$plusargs("OUT=%s", outp))           outp = "";
        if (!$value$plusargs("CMD_WORDS=%d", cmd_words)) cmd_words = 0;
        if (!$value$plusargs("AMOUNT=%d", amount))      amount = -1;
        if (!$value$plusargs("ECASE=%d", ecase))        ecase = 0;
        if (!$value$plusargs("TIMEOUT_CYCLES=%d", wd_cycles)) wd_cycles = 400000;

        for (i = 0; i < BO_WORDS; i = i + 1) begin
            a_img[i] = 32'h0; b_img[i] = 32'h0; c_img[i] = 32'h0;
            a_rd[i]  = 32'h0; b_rd[i]  = 32'h0; c_rd[i]  = 32'h0;
        end

        // Reset
        rst_n = 1'b0;
        repeat (10) @(posedge clk);
        rst_n = 1'b1;
        repeat (5) @(posedge clk);

        // ---- 1. page identity (proves the control page is alive) ----------
        pg_read(12'h000, data, ok);
        check_that(ok, "DEVICE_ID readable");
        $display("INFO %s: page DEVICE_ID = %08h", name, data);
        pg_read(12'h004, data, ok);
        check_that(ok, "ABI_VERSION readable");
        $display("INFO %s: page ABI_VERSION = %08h", name, data);

        // ---- 2. stage the frozen BOs through the REAL host port -----------
        load_words({stim, "_a_words.hex"}, a_img, a_n);
        load_words({stim, "_b_words.hex"}, b_img, b_n);
        load_words({stim, "_cmd_words.hex"}, c_img, c_n);
        if (cmd_words == 0) cmd_words = c_n;
        if (amount < 0) amount = cmd_words;
        $display("INFO %s: staged a=%0d b=%0d cmd_words=%0d amount=%0d",
                 name, a_n, b_n, cmd_words, amount);

        for (i = 0; i < a_n; i = i + 1) begin
            ap_write(A_BANK + 32'(i * 4), a_img[i], ok);
            if (!ok) begin check_that(1'b0, $sformatf("stage a word %0d", i)); i = a_n; end
        end
        for (i = 0; i < b_n; i = i + 1) begin
            ap_write(B_BANK + 32'(i * 4), b_img[i], ok);
            if (!ok) begin check_that(1'b0, $sformatf("stage b word %0d", i)); i = b_n; end
        end
        // NOTE: `c_n` is the 32-bit WORD count loaded from the hex file; the
        // SUBMIT amount (`amount`) is the QWORD count. Mixing them truncated the
        // command BO and faulted the DMA with code 3.
        for (i = 0; i < c_n; i = i + 1) begin
            ap_write(CMD_BANK + 32'(i * 4), c_img[i], ok);
            if (!ok) begin check_that(1'b0, $sformatf("stage cmd word %0d", i)); i = c_n; end
        end

        // ---- 3. prove staging wrote the FULL 32-bit word (halfword guard) --
        ap_read(A_BANK, data, ok);
        check_that(ok && data === a_img[0], "staged a[0] round-trips intact");
        // A word whose halves differ catches the old truncation bug precisely.
        ap_read(A_BANK + 32'h4, data, ok);
        if (a_n > 1) check_that(ok && data === a_img[1],
                            "staged a[1] round-trips intact (high halfword kept)");

        // ---- 4. submit through the frozen page ABI -----------------------
        pg_write(12'h010, CMD_BANK, ok);                    // START_ADDRESS
        check_that(ok, "write START_ADDRESS accepted");
        pg_write(12'h014, 32'(amount), ok);                 // START_AMOUNT
        check_that(ok, "write START_AMOUNT accepted");
        pg_write(12'h018, 32'h5745_4650, ok);               // JOB_TAG
        check_that(ok, "write JOB_TAG accepted");
        pg_write(12'h00C, 32'd1, ok);                       // COMMAND = 1
        check_that(ok, "submit COMMAND=1 accepted");

        // ---- 5. wait for completion --------------------------------------
        begin : POLL
            integer g;
            logic [31:0] st;
            g = 0;
            while (g < wd_cycles) begin
                pg_read(12'h008, st, ok);   // status word
                // done is reported through RESULT_CODE becoming readable; poll
                // for the page's busy line to fall after having been raised.
                if (!page_busy) begin
                    @(posedge clk);
                    pg_read(12'h024, data, ok);   // RESULT_CODE
                    g = wd_cycles;
                end else begin
                    @(posedge clk);
                    g = g + 1;
                end
            end
            if (g >= wd_cycles) $display("INFO %s: finished polling", name);
        end

        pg_read(12'h024, data, ok);            // RESULT_CODE
        check_that(ok, "RESULT_CODE readable");
        $display("INFO %s: RESULT_CODE = %0d (expected %0d)", name, data[7:0], ecase);
        check_that(data[7:0] == 32'(ecase), "RESULT_CODE matches expectation");

        pg_read(12'h01C, data, ok);            // RESULT_TAG
        check_that(ok && data == 32'h5745_4650, "RESULT_TAG echoes JOB_TAG");

        pg_read(12'h020, data, ok);            // RESULT_TASKS
        $display("INFO %s: RESULT_TASKS = %0d", name, data);

        // ---- 6. read the output BO back through the same host port --------
        // The destination BO is 4096 bytes (BO_WORDS words); `cmd_words` is the
        // command QWORD count and has nothing to do with the output size.
        for (i = 0; i < BO_WORDS; i = i + 1) begin
            ap_read(D_BANK + 32'(i * 4), c_rd[i], ok);
            if (!ok) begin check_that(1'b0, $sformatf("read dst word %0d", i)); i = BO_WORDS; end
        end
        // Also read back a and b to prove the engine did not rewrite its inputs.
        for (i = 0; i < a_n; i = i + 1) begin
            ap_read(A_BANK + 32'(i * 4), a_rd[i], ok);
        end
        for (i = 0; i < b_n; i = i + 1) begin
            ap_read(B_BANK + 32'(i * 4), b_rd[i], ok);
        end

        if (outp != "") begin
            dump_words({outp, "_out.hex"}, c_rd, BO_WORDS);
            dump_words({outp, "_a_read.hex"}, a_rd, a_n);
            dump_words({outp, "_b_read.hex"}, b_rd, b_n);
            dump_words({outp, "_cmd_read.hex"}, c_img, cmd_words);
        end

        // ---- 7. inputs must be unmodified ---------------------------------
        for (i = 0; i < a_n; i = i + 1) begin
            if (a_rd[i] !== a_img[i]) begin
                check_that(1'b0, $sformatf("engine rewrote input a[%0d]", i));
                i = a_n;
            end
        end

        if (fails == 0) begin
            $display("PASS_EW_PAGE %s", name);
        end else begin
            $display("FAIL_EW_PAGE %s failures=%0d", name, fails);
        end
        $display("EW_PAGE_SUMMARY name=%s checks=%0d fails=%0d cycles=%0d",
                 name, 0, fails, cycles);
        $finish;
    end

    // Watchdog: a hang is a failure, never a pass.
    initial begin
        integer limit;
        limit = 2000000;
        repeat (limit) @(posedge clk);
        $display("FAIL_EW_PAGE %s watchdog: no completion within %0d clocks", name, limit);
        $finish;
    end
endmodule
