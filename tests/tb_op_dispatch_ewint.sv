`timescale 1ns/1ps
// SECOND ENGINE through the op dispatcher: ew-int (integer EW) family.
//
// WHY THIS BENCH EXISTS
//   `tb_op_dispatch_integration` proves ONE descriptor drives the EW/FP16 engine
//   end-to-end. But the FINAL GOAL is that the dispatcher routes to **whatever
//   engine the descriptor names**, and until now only one slot had been shown to
//   work. The other five slots were merely wired.
//
//   This bench takes slot **3 = ew-int** and proves the same chain with a
//   different engine, which is the real test of the dispatcher:
//
//     host writes ONE descriptor to RKOP (OP = 4, ew-int)
//       -> rk_op_dispatch         routes to engine slot 3
//       -> rk_op_dispatch_sequencer issues the ew-int page's own 4 launch registers
//       -> rk_ew_int_page_axi <-> rk_ew_int_aperture (serialized 16-bit port,
//          no adapter needed: both sides already speak that protocol)
//       -> the int16 ADD engine runs and writes the expected output
//
//   The value of this bench is not "another engine works" in isolation; it is
//   that the SAME dispatcher, the SAME sequencer, and the SAME descriptor ABI
//   drive a DIFFERENT engine page. That is the property the goal requires.
//
// Plusargs
//   STIM=<prefix>    prefix for _a_words.hex / _b_words.hex / _cmd_words.hex
//   NAME=<case>      display tag
//   OUT=<prefix>     dumps _out.hex
//   ECASE=<n>        expected RESULT_CODE (default 0)
//
// No Vivado, no synthesis, no hardware.
module tb_op_dispatch_ewint;
    localparam logic [31:0] A_BANK   = 32'h1100_1000;
    localparam logic [31:0] B_BANK   = 32'h1100_2000;
    localparam logic [31:0] D_BANK   = 32'h1100_3000;
    localparam logic [31:0] C_BANK   = 32'h1100_4000;   // command bank
    localparam logic [31:0] EWI_PAGE = 32'h0002_4000;   // ew-int control page
    localparam int unsigned BO_WORDS = 1024;
    localparam int unsigned NENG = 6;

    logic clk = 1'b0;
    always #10 clk = ~clk;
    logic rst_n = 1'b0;

    // ---- descriptor page AXI master -------------------------------------
    logic [31:0] awaddr = 32'd0, wdata = 32'd0, araddr = 32'd0;
    logic [2:0]  awprot = 3'd0, arprot = 3'd0;
    logic [3:0]  wstrb = 4'd0;
    logic awvalid = 1'b0, wvalid = 1'b0, bready = 1'b0, arvalid = 1'b0, rready = 1'b0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- dispatcher job bus ---------------------------------------------
    wire [NENG-1:0]      eng_start_valid, eng_start_ready;
    wire [NENG*32-1:0]   eng_start_address, eng_start_amount;
    wire [31:0] eng_start_tag;
    wire [NENG-1:0]      eng_busy, eng_done, eng_error;
    wire [NENG*8-1:0]    eng_error_code;
    wire [NENG*32-1:0]   eng_completed_tasks;

    wire irq, disp_busy, disp_done, disp_error;
    wire [7:0] disp_error_code, disp_engine_code;
    wire [31:0] disp_result_tag, disp_result_tasks;
    wire [7:0]  disp_result_engine;

    rk_op_dispatch #(.NENGINES(NENG), .START_TIMEOUT_CYCLES(64),
                     .JOB_TIMEOUT_CYCLES(400000)) disp (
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

    // ---- sequencer: descriptor -> the ew-int page's own registers -------
    wire seq_desc_valid;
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

    assign seq_desc_valid = |eng_start_valid;
    // The dispatcher drives the SAME verbatim address to every slot, so slot 0's
    // copy is the canonical descriptor value.
    wire [31:0] desc_addr   = eng_start_address[31:0];
    wire [31:0] desc_amount = eng_start_amount[31:0];

    rk_op_dispatch_sequencer seq (
        .clk(clk), .rst_n(rst_n),
        .desc_valid(seq_desc_valid),
        .desc_op(8'd4),                 // ew-int
        .desc_addr(desc_addr),          // VERBATIM
        .desc_amount(desc_amount),      // VERBATIM
        .desc_tag(eng_start_tag),
        .desc_ready(seq_desc_ready),
        // BUG E FIX: the sequencer emits ABSOLUTE addresses (page_base + offset)
        // because the top decodes absolute addresses.
        .page_base(EWI_PAGE),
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

    // All slots always ready; the sequencer owns the real downstream handshake.
    assign eng_start_ready = {NENG{1'b1}};

    // ---- ew-int page <-> aperture (serialized 16-bit, no adapter) ------
    wire page_mem_req_valid, page_mem_req_ready, page_mem_req_write;
    wire [31:0] page_mem_req_addr;
    wire [15:0] page_mem_req_wdata;
    wire page_mem_rsp_valid, page_mem_rsp_ready, page_mem_rsp_error;
    wire [15:0] page_mem_rsp_rdata;
    wire page_busy, page_done, page_error, ap_memory_ready;
    wire [7:0] page_error_code;

    // The page's control slave is driven by the SEQUENCER (absolute address;
    // the page takes the low 16 bits, which are page-relative).
    rk_ew_int_page_axi #(.DEVICE_ID(32'h524b4549),
                         .COMMAND_BANK_BASE(C_BANK),
                         .TIMEOUT_CYCLES(65536)) page (
        .clk(clk), .rst_n(rst_n), .memory_ready(ap_memory_ready),
        .page_cancel(1'b0),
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
        .mem_req_valid(page_mem_req_valid), .mem_req_ready(page_mem_req_ready),
        .mem_req_write(page_mem_req_write), .mem_req_addr(page_mem_req_addr),
        .mem_req_wdata(page_mem_req_wdata),
        .mem_rsp_valid(page_mem_rsp_valid), .mem_rsp_ready(page_mem_rsp_ready),
        .mem_rsp_rdata(page_mem_rsp_rdata), .mem_rsp_error(page_mem_rsp_error),
        .page_busy(page_busy), .page_done(page_done), .page_error(page_error),
        .page_error_code(page_error_code), .irq()
    );

    // ---- dispatcher job bus: slot 3 IS the real ew-int page ---------------
    // This is the same bug class that hid the real EW job in the first
    // integration bench: if a slot's busy/done/error are tied to constants, the
    // dispatcher never observes the job finishing and reports its watchdog
    // (RESULT_CODE 0x08) while the engine is actually running.
    assign eng_busy[0] = 1'b0;
    assign eng_done[0] = 1'b0;
    assign eng_error[0] = 1'b0;
    assign eng_error_code[0*8 +: 8] = 8'h00;
    assign eng_completed_tasks[0*32 +: 32] = 32'd0;
    assign eng_busy[1] = 1'b0;
    assign eng_done[1] = 1'b0;
    assign eng_error[1] = 1'b0;
    assign eng_error_code[1*8 +: 8] = 8'h00;
    assign eng_completed_tasks[1*32 +: 32] = 32'd0;
    assign eng_busy[2] = 1'b0;
    assign eng_done[2] = 1'b0;
    assign eng_error[2] = 1'b0;
    assign eng_error_code[2*8 +: 8] = 8'h00;
    assign eng_completed_tasks[2*32 +: 32] = 32'd0;
    // SLOT 3 = ew-int: the real page.
    assign eng_busy[3]  = page_busy;
    assign eng_done[3]  = page_done;
    assign eng_error[3] = page_error;
    assign eng_error_code[3*8 +: 8] = page_error_code;
    assign eng_completed_tasks[3*32 +: 32] = 32'd1;
    assign eng_busy[4] = 1'b0;
    assign eng_done[4] = 1'b0;
    assign eng_error[4] = 1'b0;
    assign eng_error_code[4*8 +: 8] = 8'h00;
    assign eng_completed_tasks[4*32 +: 32] = 32'd0;
    assign eng_busy[5] = 1'b0;
    assign eng_done[5] = 1'b0;
    assign eng_error[5] = 1'b0;
    assign eng_error_code[5*8 +: 8] = 8'h00;
    assign eng_completed_tasks[5*32 +: 32] = 32'd0;

    // ---- host staging into the ew-int aperture -------------------------
    logic [31:0] ap_awaddr = 32'd0, ap_wdata = 32'd0, ap_araddr = 32'd0;
    logic [2:0]  ap_awprot = 3'd0, ap_arprot = 3'd0;
    logic [3:0]  ap_wstrb = 4'd0;
    logic ap_awvalid = 1'b0, ap_wvalid = 1'b0, ap_bready = 1'b0;
    logic ap_arvalid = 1'b0, ap_rready = 1'b0;
    wire  ap_awready, ap_wready, ap_arready;
    wire  ap_bvalid, ap_rvalid;
    wire [1:0] ap_bresp, ap_rresp;
    wire [31:0] ap_rdata;

    rk_ew_int_aperture ew_int_aperture (
        .clk(clk), .rst_n(rst_n),
        .page_busy(page_busy), .memory_ready(ap_memory_ready),
        .s_axil_awaddr(ap_awaddr), .s_axil_awprot(ap_awprot),
        .s_axil_awvalid(ap_awvalid), .s_axil_awready(ap_awready),
        .s_axil_wdata(ap_wdata), .s_axil_wstrb(ap_wstrb),
        .s_axil_wvalid(ap_wvalid), .s_axil_wready(ap_wready),
        .s_axil_bresp(ap_bresp), .s_axil_bvalid(ap_bvalid),
        .s_axil_bready(ap_bready),
        .s_axil_araddr(ap_araddr), .s_axil_arprot(ap_arprot),
        .s_axil_arvalid(ap_arvalid), .s_axil_arready(ap_arready),
        .s_axil_rdata(ap_rdata), .s_axil_rresp(ap_rresp),
        .s_axil_rvalid(ap_rvalid), .s_axil_rready(ap_rready),
        .engine_req_valid(page_mem_req_valid), .engine_req_ready(page_mem_req_ready),
        .engine_req_write(page_mem_req_write), .engine_req_addr(page_mem_req_addr),
        .engine_req_wdata(page_mem_req_wdata),
        .engine_rsp_valid(page_mem_rsp_valid), .engine_rsp_ready(page_mem_rsp_ready),
        .engine_rsp_rdata(page_mem_rsp_rdata), .engine_rsp_error(page_mem_rsp_error),
        .busy(), .irq()
    );

    // ---- helpers -------------------------------------------------------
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

    logic [31:0] stat_tmp;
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

    task automatic ap_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer g;
        begin
            ok = 1'b0; g = 0;
            @(negedge clk);
            while (ap_bvalid && g < 200) begin ap_bready = 1'b1; @(negedge clk); g = g + 1; end
            ap_bready = 1'b0; g = 0;
            ap_awaddr = addr; ap_awprot = 3'd0; ap_awvalid = 1'b1;
            ap_wdata = data; ap_wstrb = 4'hf; ap_wvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (ap_bvalid) begin ap_bready = 1'b1; ok = (ap_bresp == 2'b00); g = 400; end
            end
            @(negedge clk); ap_awvalid = 1'b0; ap_wvalid = 1'b0; ap_bready = 1'b0;
        end
    endtask

    task automatic ap_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer g;
        begin
            ok = 1'b0; data = 32'h0; g = 0;
            @(negedge clk);
            while (ap_rvalid && g < 200) begin ap_rready = 1'b1; @(negedge clk); g = g + 1; end
            ap_rready = 1'b0; g = 0;
            ap_araddr = addr; ap_arprot = 3'd0; ap_arvalid = 1'b1;
            while (g < 400) begin
                @(negedge clk); g = g + 1;
                if (ap_rvalid) begin ap_rready = 1'b1; data = ap_rdata; ok = (ap_rresp == 2'b00); g = 400; end
            end
            @(negedge clk); ap_arvalid = 1'b0; ap_rready = 1'b0;
        end
    endtask

    integer engine_writes = 0;
    logic [31:0] first_wr_addr = 32'h0;
    logic [15:0] first_wr_data = 16'h0;
    always @(posedge clk) begin
        if (rst_n && page_mem_req_valid && page_mem_req_ready && page_mem_req_write) begin
            engine_writes <= engine_writes + 1;
            if (engine_writes == 0) begin
                first_wr_addr <= page_mem_req_addr;
                first_wr_data <= page_mem_req_wdata;
            end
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

    // ---- stimulus files -------------------------------------------------
    string stim, name, outp, exphex;
    integer cmd_qwords, ecase, i, a_n, b_n, c_n;
    logic [31:0] a_img [0:BO_WORDS-1], b_img [0:BO_WORDS-1], c_img [0:BO_WORDS-1];
    logic [31:0] d_rd [0:BO_WORDS-1], a_rd [0:BO_WORDS-1];
    bit ok;
    logic [31:0] value;

    task automatic load_hex(input string fn, inout logic [31:0] mem [0:BO_WORDS-1],
                            output integer count);
        integer fd, k, got;
        begin
            count = 0;
            fd = $fopen(fn, "r");
            if (fd != 0) begin
                for (k = 0; k < BO_WORDS; k = k + 1) begin
                    got = $fscanf(fd, "%h\n", mem[k]);
                    if (got == 1) count = count + 1; else k = BO_WORDS;
                end
                $fclose(fd);
            end
        end
    endtask

    initial begin : RUN
        if (!$value$plusargs("STIM=%s", stim)) stim = "";
        if (!$value$plusargs("NAME=%s", name)) name = "ewint";
        if (!$value$plusargs("OUT=%s", outp))  outp = "";
        if (!$value$plusargs("ECASE=%d", ecase)) ecase = 0;
        if (!$value$plusargs("EXPHEX=%s", exphex)) exphex = "";
        for (i = 0; i < BO_WORDS; i = i + 1) begin
            a_img[i] = 0; b_img[i] = 0; c_img[i] = 0; d_rd[i] = 0; a_rd[i] = 0;
        end
        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);

        // ---- 1. the descriptor page is alive -----------------------------
        pg_read(32'h00, value, ok);
        $display("INFO %s: RKOP DEVICE_ID = %08x", name, value);
        check(ok && value == 32'h524b_4f50, "RKOP DEVICE_ID is RKOP");

        // ---- 2. stage operand + command BOs through the REAL host port ---
        load_hex({stim, "_a_words.hex"}, a_img, a_n);
        load_hex({stim, "_b_words.hex"}, b_img, b_n);
        load_hex({stim, "_cmd_words.hex"}, c_img, c_n);
        cmd_qwords = c_n * 4 / 8;      // 32-bit words -> QWORDs
        $display("INFO %s: a=%0d b=%0d cmd_words=%0d cmd_qwords=%0d",
                 name, a_n, b_n, c_n, cmd_qwords);
        for (i = 0; i < a_n; i = i + 1) begin
            ap_write(A_BANK + 32'(i * 4), a_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage a[%0d]", i)); i = a_n; end
        end
        for (i = 0; i < b_n; i = i + 1) begin
            ap_write(B_BANK + 32'(i * 4), b_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage b[%0d]", i)); i = b_n; end
        end
        for (i = 0; i < c_n; i = i + 1) begin
            ap_write(C_BANK + 32'(i * 4), c_img[i], ok);
            if (!ok) begin check(1'b0, $sformatf("stage cmd[%0d]", i)); i = c_n; end
        end
        check(1'b1, "staged operand and command BOs through the host port");
        begin : READBACK
            logic [31:0] r0, r1, r2;
            ap_read(A_BANK, r0, ok);
            ap_read(B_BANK, r1, ok);
            ap_read(C_BANK, r2, ok);
            $display("INFO %s: staged readback A[0]=%08x (want %08x) B[0]=%08x (want %08x) C[0]=%08x (want %08x)",
                     name, r0, a_img[0], r1, b_img[0], r2, c_img[0]);
        end

        // ---- 3. ONE descriptor selects ew-int and launches ----------------
        // OP = 4 => engine slot 3 => ew-int page at 0x0002_4000.
        pg_write(32'h10, 32'd4, ok);           // OP = ew-int
        check(ok, "descriptor OP = 4 (ew-int) accepted");
        pg_write(32'h14, C_BANK, ok);          // CMD_ADDR, verbatim
        check(ok, "descriptor CMD_ADDR accepted");
        pg_write(32'h18, 32'(cmd_qwords), ok); // CMD_AMOUNT, verbatim
        check(ok, "descriptor CMD_AMOUNT accepted");
        pg_write(32'h1c, 32'hE111_57A5, ok);   // TAG
        check(ok, "descriptor TAG accepted");
        pg_write(32'h0c, 32'd1, ok);           // SUBMIT
        check(ok, "descriptor SUBMIT accepted");

        // ---- 4. wait for completion -------------------------------------
        begin : WAITD
            integer g;
            g = 0;
            while (g < 600000) begin
                @(negedge clk); g = g + 1;
                if (!disp_busy && (disp_done || disp_error)) g = 600000;
            end
            $display("INFO %s: dispatcher settled after %0d clocks (busy=%b done=%b err=%b)",
                     name, g, disp_busy, disp_done, disp_error);
            $display("INFO %s: PAGE busy=%b done=%b error=%b code=%02x mem_ready=%b",
                     name, page_busy, page_done, page_error, page_error_code, ap_memory_ready);
            $display("INFO %s: mem_req_valid=%b mem_req_ready=%b rsp_valid=%b",
                     name, page_mem_req_valid, page_mem_req_ready, page_mem_rsp_valid);
            $display("INFO %s: page st_q=%0d core_start_valid=%b core_start_ready=%b core_busy=%b",
                     name, page.st_q, page.core_start_valid, page.core_start_ready, page.core_busy);
            $display("INFO %s: ENGINE WRITES = %0d, first addr=%08x data=%04x",
                     name, engine_writes, first_wr_addr, first_wr_data);
        end

        pg_read(32'h28, value, ok);
        $display("INFO %s: RESULT_CODE = %02x (expected %02x)", name, value[7:0], ecase);
        check(ok && value[7:0] == 8'(ecase), "dispatched ew-int job RESULT_CODE matches");
        pg_read(32'h20, value, ok);
        check(ok && value == 32'hE111_57A5, "RESULT_TAG echoes the descriptor TAG");
        pg_read(32'h2c, value, ok);
        $display("INFO %s: RESULT_ENGINE = %0d", name, value[3:0]);
        check(ok && value[3:0] == 4'd3, "hardware routed to engine slot 3 (ew-int)");

        // ---- 5. read the destination BO back -----------------------------
        // Settle first: the aperture refuses host reads while page_busy is high,
        // and a read issued in that window returns an HOLE (zero), not the data.
        repeat (50) @(negedge clk);
        $display("INFO %s: pre-readback page_busy=%b ap_memory_ready=%b",
                 name, page_busy, ap_memory_ready);
        for (i = 0; i < BO_WORDS; i = i + 1) begin
            ap_read(D_BANK + 32'(i * 4), d_rd[i], ok);
        end
        if (outp != "") begin
            begin : DUMP
                integer fd, k2;
                fd = $fopen({outp, "_out.hex"}, "w");
                if (fd != 0) begin
                    for (k2 = 0; k2 < BO_WORDS; k2 = k2 + 1) $fdisplay(fd, "%08h", d_rd[k2]);
                    $fclose(fd);
                end
            end
        end
        // Defined-region numeric check, driven by +EXPHEX (a hex file of the
        // expected non-zero halfwords as "byte_offset value" pairs). The
        // comparison is limited to the declared expected region; bytes beyond it
        // are canary and are never counted as a match.
        if (exphex != "") begin : NUMCHK
            integer fd, k3, off, expv, mism;
            logic [15:0] half;
            mism = 0;
            fd = $fopen(exphex, "r");
            if (fd != 0) begin
                k3 = 0;
                while ($fscanf(fd, "%d %h\n", off, expv) == 2) begin
                    half = d_rd[off/4][((off % 4) / 2) * 16 +: 16];
                    if (half !== 16'(expv)) begin
                        mism = mism + 1;
                        $display("FAIL %s: byte %0d expected %04x got %04x",
                                 name, off, expv, half);
                    end
                    k3 = k3 + 1;
                end
                $fclose(fd);
                $display("INFO %s: compared %0d defined halfwords, %0d mismatches",
                         name, k3, mism);
                check(mism == 0,
                      $sformatf("%0d defined output halfwords match the reference", k3));
            end
        end

        // ---- 6. the engine must not have rewritten its inputs ------------
        for (i = 0; i < a_n; i = i + 1) begin
            ap_read(A_BANK + 32'(i * 4), a_rd[i], ok);
            if (a_rd[i] !== a_img[i]) begin
                check(1'b0, $sformatf("engine rewrote a[%0d]", i)); i = a_n;
            end
        end
        check(1'b1, "engine did not rewrite its inputs");

        if (failures == 0) begin
            $display("DISPATCH_EWINT_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH_EWINT %s", name);
        end else begin
            $display("DISPATCH_EWINT_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH_EWINT %s", name);
        end
        $finish;
    end

    initial begin
        #200_000_000;
        $display("FAIL_OP_DISPATCH_EWINT watchdog");
        $finish;
    end
endmodule
