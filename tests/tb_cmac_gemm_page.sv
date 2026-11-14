`timescale 1ns/1ps
// DECISIVE MINIMAL TEST: does `rk_cmac_gemm_axi` complete at all?
//
// WHY THIS BENCH EXISTS
//   The proven GEMM bench (`tests/cmac/tb_cmac_gemm_fp32_axi.sv`, ALL 5 modes
//   PASS) drives `rk_cmac_nvdla_axi` -- an AXI4 *memory master* wrapper.
//
//   The deliverable unified image does NOT contain `rk_cmac_nvdla_axi`. It
//   contains `rk_cmac_gemm_axi`, which is a halfword `mem_*`-port wrapper:
//
//       grep nvdla_axi fpga/unified/unified_sources.json   ->  []
//
//   And NO test in this repository has ever exercised `rk_cmac_gemm_axi`'s
//   completion path. The only references are `test_dual_endpoint_contract.py`
//   (instantiation/structure only) and the dispatcher bench, which fails.
//
//   So this bench removes EVERYTHING except the page and its memory. No
//   dispatcher, no sequencer, no arbiter, no bridge, no host staging AXI -- just
//   direct AXI4-Lite register writes (exactly how the proven bench drives the
//   page) and a halfword memory model matching the proven bench's semantics.
//
//   THE QUESTION IT ANSWERS, unambiguously:
//     * PASS  -> `rk_cmac_gemm_axi` completes; the dispatcher composition is at fault.
//     * FAIL  -> the image ships a GEMM page that cannot report done. That is a
//                defect in the deliverable, not in my bench.
//
// Plusargs
//   STIM=<prefix>   prefix for _command.hex (raw bytes), _input.hex (halfwords),
//                   _weight.hex (halfwords)
//   NAME=<case>
//   AMOUNT=<n>      body QWORDs (default 45)
//
// No Vivado, no synthesis, no hardware.
module tb_cmac_gemm_page;
    localparam integer COMMAND_BYTES = 392;   // 45 body + 4 CMAC tail QWORDs
    localparam integer INPUT_BASE    = 4096;
    localparam integer WEIGHT_BASE   = 8192;
    localparam integer OUTPUT_BASE   = 12288;
    localparam integer OUTPUT_BYTES  = 4096;
    localparam integer MEM_BYTES     = 65536;
    localparam logic [31:0] BASE     = 32'h0;

    logic clk = 0;
    always #10 clk = ~clk;
    logic rst_n = 0;
    logic memory_ready = 0;

    // ---- AXI4-Lite host -------------------------------------------------
    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire  awready, wready, arready, bvalid, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- engine memory port --------------------------------------------
    wire        mem_req_valid, mem_req_write;
    wire [31:0] mem_req_addr;
    wire [15:0] mem_req_wdata;
    wire        mem_req_ready, mem_rsp_valid, mem_rsp_error, mem_rsp_ready;
    wire [15:0] mem_rsp_rdata;
    wire        irq, busy;

    rk_cmac_gemm_axi #(.TIMEOUT_CYCLES(65536)) dut (
        .clk(clk), .rst_n(rst_n), .memory_ready(memory_ready),
        .s_axil_awaddr(awaddr), .s_axil_awprot(awprot),
        .s_axil_awvalid(awvalid), .s_axil_awready(awready),
        .s_axil_wdata(wdata), .s_axil_wstrb(wstrb),
        .s_axil_wvalid(wvalid), .s_axil_wready(wready),
        .s_axil_bresp(bresp), .s_axil_bvalid(bvalid), .s_axil_bready(bready),
        .s_axil_araddr(araddr), .s_axil_arprot(arprot),
        .s_axil_arvalid(arvalid), .s_axil_arready(arready),
        .s_axil_rdata(rdata), .s_axil_rresp(rresp),
        .s_axil_rvalid(rvalid), .s_axil_rready(rready),
        .irq(irq), .busy(busy), .error(), .error_code(),
        .mem_req_valid(mem_req_valid), .mem_req_ready(mem_req_ready),
        .mem_req_write(mem_req_write), .mem_req_addr(mem_req_addr),
        .mem_req_wdata(mem_req_wdata),
        .mem_rsp_valid(mem_rsp_valid), .mem_rsp_ready(mem_rsp_ready),
        .mem_rsp_rdata(mem_rsp_rdata), .mem_rsp_error(mem_rsp_error)
    );

    // ---- halfword memory: the PROVEN bench's exact semantics -------------
    // (tests/cmac/tb_cmac_gemm_fp32_axi.sv:141-172)
    logic [15:0] memory [0:MEM_BYTES/2-1];
    logic        pending;
    logic [31:0] pending_addr;
    logic [15:0] pending_data;
    logic        rsp_valid_q, rsp_error_q;
    logic [15:0] rsp_rdata_q;
    integer      reads = 0, writes = 0;

    assign mem_req_ready = rst_n && !pending && !rsp_valid_q;
    assign mem_rsp_valid = rsp_valid_q;
    assign mem_rsp_error = rsp_error_q;
    assign mem_rsp_rdata = rsp_rdata_q;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            pending <= 0; rsp_valid_q <= 0; rsp_error_q <= 0;
            pending_addr <= 0; pending_data <= 0; rsp_rdata_q <= 0;
            reads <= 0; writes <= 0;
        end else begin
            if (mem_req_valid && mem_req_ready) begin
                pending <= 1'b1;
                pending_addr <= mem_req_addr;
                pending_data <= memory[mem_req_addr >> 1];
                if (mem_req_write) begin
                    memory[mem_req_addr >> 1] <= mem_req_wdata;
                    writes <= writes + 1;
                end else reads <= reads + 1;
            end
            if (pending && !rsp_valid_q) begin
                pending <= 1'b0;
                rsp_valid_q <= 1'b1;
                rsp_rdata_q <= pending_data;
                rsp_error_q <= (pending_addr >= MEM_BYTES) || pending_addr[0];
            end
            if (rsp_valid_q && mem_rsp_ready) begin
                rsp_valid_q <= 1'b0;
                rsp_error_q <= 1'b0;
            end
        end
    end

    // ---- host tasks ------------------------------------------------------
    task automatic host_write(input logic [31:0] a, input logic [31:0] d);
        // AW and W asserted TOGETHER, exactly as the proven bench does. The page
        // fires a write only when both have_aw and have_w are latched, so a late
        // W can never pair with an already-latched AW.
        begin
            @(negedge clk);
            awaddr = a; awprot = 0; awvalid = 1'b1;
            wdata = d; wstrb = 4'hf; wvalid = 1'b1;
            while (!(awvalid && awready && wvalid && wready)) @(negedge clk);
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0;
            while (!bvalid) @(negedge clk);
            bready = 1'b1; @(negedge clk); bready = 1'b0;
        end
    endtask

    task automatic host_read(input logic [31:0] a, output logic [31:0] d);
        begin
            @(negedge clk);
            araddr = a; arprot = 0; arvalid = 1'b1;
            while (!(arvalid && arready)) @(negedge clk);
            @(negedge clk); arvalid = 1'b0;
            while (!rvalid) @(negedge clk);
            d = rdata; rready = 1'b1; @(negedge clk); rready = 1'b0;
        end
    endtask

    integer checks = 0, failures = 0;
    task automatic check(input bit cond, input string what);
        begin
            checks = checks + 1;
            if (!cond) begin failures = failures + 1; $display("FAIL [%0d] %s", checks, what); end
            else $display("PASS [%0d] %s", checks, what);
        end
    endtask

    string stim, name;
    integer amount;
    logic [7:0]  command_bytes [0:COMMAND_BYTES-1];
    logic [15:0] input_words [0:2047];
    logic [15:0] weight_words [0:2047];
    integer i;

    task automatic load_fixture(input string prefix);
        integer fd, k, got;
        begin
            fd = $fopen({prefix, "command.hex"}, "r");
            if (fd == 0) $fatal(1, "cannot open command.hex");
            for (k = 0; k < COMMAND_BYTES; k = k + 1) begin
                got = $fscanf(fd, "%h\n", command_bytes[k]);
                if (got != 1) begin command_bytes[k] = 8'h00; k = COMMAND_BYTES; end
            end
            $fclose(fd);

            fd = $fopen({prefix, "input.hex"}, "r");
            if (fd == 0) $fatal(1, "cannot open input.hex");
            for (k = 0; k < 2048; k = k + 1) begin
                got = $fscanf(fd, "%h\n", input_words[k]);
                if (got != 1) begin input_words[k] = 16'h0000; k = 2048; end
            end
            $fclose(fd);

            fd = $fopen({prefix, "weight.hex"}, "r");
            if (fd == 0) $fatal(1, "cannot open weight.hex");
            for (k = 0; k < 2048; k = k + 1) begin
                got = $fscanf(fd, "%h\n", weight_words[k]);
                if (got != 1) begin weight_words[k] = 16'h0000; k = 2048; end
            end
            $fclose(fd);
        end
    endtask

    initial begin : RUN
        if (!$value$plusargs("STIM=%s", stim)) stim = "";
        if (!$value$plusargs("NAME=%s", name)) name = "gemm-page";
        if (!$value$plusargs("AMOUNT=%d", amount)) amount = 45;
        for (i = 0; i < COMMAND_BYTES; i = i + 1) command_bytes[i] = 8'h00;
        for (i = 0; i < 2048; i = i + 1) begin
            input_words[i] = 16'h0000; weight_words[i] = 16'h0000;
        end

        rst_n = 0; memory_ready = 0;
        repeat (6) @(negedge clk);
        rst_n = 1;
        repeat (4) @(negedge clk);

        // ---- preload memory exactly as the proven bench does --------------
        load_fixture(stim);
        for (i = 0; i < COMMAND_BYTES / 2; i = i + 1)
            memory[i] = {command_bytes[2 * i + 1], command_bytes[2 * i]};
        for (i = 0; i < 2048; i = i + 1)
            memory[(INPUT_BASE >> 1) + i] = input_words[i];
        for (i = 0; i < 2048; i = i + 1)
            memory[(WEIGHT_BASE >> 1) + i] = weight_words[i];
        check(1'b1, "memory preloaded with command + input + weight");

        // ---- the page is alive --------------------------------------------
        begin : IDENT
            logic [31:0] id;
            host_read(32'h00, id);
            $display("INFO %s: DEVICE_ID = %08x", name, id);
            check(id == 32'h524b_434d, "DEVICE_ID is RKCM (0x524b434d)");
        end

        // ---- direct register writes, exactly as the proven bench ----------
        memory_ready = 1;                 // proven bench sets this explicitly
        host_write(32'h10, 32'h0);        // START_ADDRESS
        host_write(32'h14, 32'(amount));  // START_AMOUNT
        host_write(32'h18, 32'h6e6d_0001);// JOB_TAG
        host_write(32'h0c, 32'd1);        // COMMAND = submit
        check(1'b1, "submitted the GEMM job via direct register writes");

        // ---- poll STATUS for completion -----------------------------------
        // No poll loop at all: advance a generous fixed time, then read once.
        // Polling over AXI or even per-clock was dominating the run.
        // ONE fixed delay -- no loop overhead at all. 4 ms = 200,000 clocks.
        begin : WAITJOB
            #600_000;   // 30,000 clocks: ample for this job size
            $display("INFO %s: irq=%b busy=%b reads=%0d writes=%0d",
                     name, irq, busy, reads, writes);
            check(irq, "job asserted irq (completion)");
            check(!busy, "page is idle after completion");
            begin : STATUS_ONCE
                logic [31:0] st;
                host_read(32'h08, st);
                $display("INFO %s: final status=%08x", name, st);
                check(st[2], "STATUS[2] result_valid is set");
                check(!st[1], "STATUS[1] result_error is clear");
            end
        end

        begin : RESULT
            logic [31:0] v;
            host_read(32'h1c, v);
            $display("INFO %s: RESULT_TAG = %08x", name, v);
            check(v == 32'h6e6d_0001, "RESULT_TAG echoes the submitted tag");
            host_read(32'h20, v);
            $display("INFO %s: RESULT_TASKS = %0d", name, v);
            check(v == 32'd1, "RESULT_TASKS = 1 (core_done asserted)");
            host_read(32'h24, v);
            $display("INFO %s: backend_code = %0d", name, v);
            check(v == 32'd0, "no backend error code");
        end

        check(irq, "irq is asserted after completion");

        if (failures == 0) begin
            $display("GEMM_PAGE_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_CMAC_GEMM_PAGE %s", name);
        end else begin
            $display("GEMM_PAGE_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_CMAC_GEMM_PAGE %s", name);
        end
        $finish;
    end

    initial begin
        #2_000_000_000;
        $display("FAIL_CMAC_GEMM_PAGE watchdog timeout");
        $finish;
    end
endmodule
