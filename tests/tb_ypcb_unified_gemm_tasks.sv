// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Focused actual-top GEMM task-count integration check.
//
// This bench exercises the unified top's AXI-Lite transaction sequencer,
// address decode, RKOP dispatcher/sequencer, real GEMM page and task-count bus.
// It drives the bridge-side AXI-Lite pins directly to avoid the serial BSCAN
// mailbox cost of the complete BO/numeric replay. The raw captured command BO
// and its declared input/weight BOs are still staged unchanged through the
// unified memory aperture. Mailbox transport and complete BO comparison remain
// covered by their separate benches.
module tb_ypcb_unified_gemm_tasks;
    localparam logic [31:0] PAGE_RKOP = 32'h0002_0000;
    localparam logic [31:0] PAGE_GEMM = 32'h0001_1000;
    localparam integer MAX_WORDS = 4096;

    logic clk = 1'b0;
    always #10 clk = ~clk;
    wire [2:0] leds;
    ypcb_unified_top #(.LED_ACTIVE_LOW(1'b0)) dut (
        .SYS_CLK(clk), .led_3bits_tri_o(leds)
    );

    // Controlled AXI-Lite master on the same internal host-side pins normally
    // driven by rk_jtag_axil_bridge. The bridge is idle in this focused bench.
    logic [31:0] host_awaddr = 0, host_wdata = 0, host_araddr = 0;
    logic [2:0] host_awprot = 0, host_arprot = 0;
    logic [3:0] host_wstrb = 0;
    logic host_awvalid = 0, host_wvalid = 0, host_bready = 0;
    logic host_arvalid = 0, host_rready = 0;

    initial begin
        force dut.b_awaddr = host_awaddr;
        force dut.b_awprot = host_awprot;
        force dut.b_awvalid = host_awvalid;
        force dut.b_wdata = host_wdata;
        force dut.b_wstrb = host_wstrb;
        force dut.b_wvalid = host_wvalid;
        force dut.b_bready = host_bready;
        force dut.b_araddr = host_araddr;
        force dut.b_arprot = host_arprot;
        force dut.b_arvalid = host_arvalid;
        force dut.b_rready = host_rready;
    end

    logic [31:0] input_words [0:MAX_WORDS-1];
    logic [31:0] weight_words [0:MAX_WORDS-1];
    logic [31:0] command_words [0:MAX_WORDS-1];
    string input_file, weight_file, command_file;
    logic [31:0] input_base, weight_base, command_base;
    integer input_bytes, weight_bytes, command_qwords, start_amount_qwords;
    integer expected_error;
    integer input_count, weight_count, command_count;
    integer i, cycles;
    logic [31:0] value;

    task automatic load_words(input string path,
                              inout logic [31:0] words [0:MAX_WORDS-1],
                              output integer count);
        integer fd, got;
        begin
            count = 0;
            fd = $fopen(path, "r");
            if (fd == 0) $fatal(1, "cannot open staged words %s", path);
            while (count < MAX_WORDS) begin
                got = $fscanf(fd, "%h\n", words[count]);
                if (got != 1) break;
                count = count + 1;
            end
            $fclose(fd);
        end
    endtask

    task automatic host_write(input logic [31:0] address,
                              input logic [31:0] data);
        begin
            @(negedge clk);
            host_awaddr = address;
            host_awprot = 0;
            host_awvalid = 1;
            host_wdata = data;
            host_wstrb = 4'hf;
            host_wvalid = 1;
            host_bready = 0;
            do @(posedge clk);
            while (!(dut.b_awready && dut.b_wready));
            @(negedge clk);
            host_awvalid = 0;
            host_wvalid = 0;
            while (dut.b_bvalid !== 1'b1) @(negedge clk);
            if (dut.b_bresp !== 2'b00)
                $fatal(1, "AXI write SLVERR address=%08x resp=%b", address,
                       dut.b_bresp);
            host_bready = 1;
            @(negedge clk);
            host_bready = 0;
        end
    endtask

    task automatic host_read(input logic [31:0] address,
                             output logic [31:0] data);
        begin
            @(negedge clk);
            host_araddr = address;
            host_arprot = 0;
            host_arvalid = 1;
            host_rready = 0;
            do @(posedge clk);
            while (dut.b_arready !== 1'b1);
            @(negedge clk);
            host_arvalid = 0;
            while (dut.b_rvalid !== 1'b1) @(negedge clk);
            if (dut.b_rresp !== 2'b00)
                $fatal(1, "AXI read SLVERR address=%08x resp=%b", address,
                       dut.b_rresp);
            data = dut.b_rdata;
            host_rready = 1;
            @(negedge clk);
            host_rready = 0;
        end
    endtask

    task automatic expect_word(input logic [31:0] address,
                               input logic [31:0] expected,
                               input string label);
        begin
            host_read(address, value);
            if (value !== expected)
                $fatal(1, "UNIFIED_GEMM_TASKS %s at %08x got=%08x expected=%08x",
                       label, address, value, expected);
        end
    endtask

    initial begin : RUN
        repeat (200) @(posedge clk);
        if (!$value$plusargs("INPUT_FILE=%s", input_file) ||
            !$value$plusargs("WEIGHT_FILE=%s", weight_file) ||
            !$value$plusargs("COMMAND_FILE=%s", command_file) ||
            !$value$plusargs("INPUT_BASE=%h", input_base) ||
            !$value$plusargs("WEIGHT_BASE=%h", weight_base) ||
            !$value$plusargs("COMMAND_BASE=%h", command_base) ||
            !$value$plusargs("INPUT_BYTES=%d", input_bytes) ||
            !$value$plusargs("WEIGHT_BYTES=%d", weight_bytes) ||
            !$value$plusargs("COMMAND_QWORDS=%d", command_qwords) ||
            !$value$plusargs("START_AMOUNT=%d", start_amount_qwords))
            $fatal(1, "UNIFIED_GEMM_TASKS missing fixture plusargs");
        if (!$value$plusargs("EXPECTED_ERROR=%d", expected_error)) expected_error = 0;

        for (i = 0; i < MAX_WORDS; i = i + 1) begin
            input_words[i] = 0;
            weight_words[i] = 0;
            command_words[i] = 0;
        end
        load_words(input_file, input_words, input_count);
        load_words(weight_file, weight_words, weight_count);
        load_words(command_file, command_words, command_count);
        if (input_count * 4 != input_bytes || weight_count * 4 != weight_bytes ||
            command_count * 4 != command_qwords * 8 ||
            (input_base & 32'h3f) != 0 || (weight_base & 32'h3f) != 0 ||
            (command_base & 32'h3f) != 0)
            $fatal(1, "staged GEMM BOs disagree with metadata/alignment");

        for (i = 0; i < input_count; i = i + 1)
            host_write(input_base + 32'(i * 4), input_words[i]);
        for (i = 0; i < weight_count; i = i + 1)
            host_write(weight_base + 32'(i * 4), weight_words[i]);
        for (i = 0; i < command_count; i = i + 1)
            host_write(command_base + 32'(i * 4), command_words[i]);

        expect_word(PAGE_GEMM, 32'h524b_434d, "GEMM page identity");
        host_write(PAGE_RKOP + 32'h10, 32'd2);
        host_write(PAGE_RKOP + 32'h14, command_base);
        host_write(PAGE_RKOP + 32'h18, 32'(start_amount_qwords));
        host_write(PAGE_RKOP + 32'h1c, 32'h6E11_0C02);
        host_write(PAGE_RKOP + 32'h0c, 32'd1);

        cycles = 0;
        while ((dut.disp_done !== 1'b1) && (dut.disp_error !== 1'b1) &&
               (cycles < (1 << 20))) begin
            @(posedge clk);
            cycles = cycles + 1;
        end
        if (dut.disp_done !== 1'b1 ||
            (expected_error == 0 && dut.disp_error !== 1'b0) ||
            (expected_error != 0 &&
             (dut.disp_error !== 1'b1 || dut.disp_error_code !== 8'd7)))
            $fatal(1, "unified GEMM dispatch timeout/error cycles=%0d code=%02x",
                   cycles, dut.disp_error_code);

        $display("UNIFIED_GEMM_TASKS_SIGNAL page=%08x bus=%08x dispatcher=%08x slot=%0d done=%b",
                 dut.gemm_completed_tasks,
                 dut.eng_completed_tasks_bus[1*32 +: 32],
                 dut.disp_result_tasks, dut.op_dispatch.eng_sel_q,
                 dut.eng_done_bus[1]);
        $display("UNIFIED_GEMM_TASKS_INTERNAL core_done=%b core_error=%b core_code=%02x core_count=%08x control_error=%b control_code=%02x dispatcher_code=%02x",
                 dut.gemm_page.core_done, dut.gemm_page.core_error,
                 dut.gemm_page.core_error_code,
                 dut.gemm_page.core_completed_tasks,
                 dut.gemm_page.control.result_error,
                 dut.gemm_page.control.result_code, dut.disp_engine_code);
        host_read(PAGE_GEMM + 32'h24, value);
        $display("UNIFIED_GEMM_TASKS_PAGE_RESULT_CODE value=%08x", value);
        expect_word(PAGE_GEMM + 32'h24,
                    expected_error == 0 ? 32'd0 : 32'd7,
                    "GEMM page RESULT_CODE");
        expect_word(PAGE_GEMM + 32'h20, expected_error == 0 ? 32'd1 : 32'd0,
                    "GEMM page RESULT_TASKS");
        expect_word(PAGE_RKOP + 32'h24, expected_error == 0 ? 32'd1 : 32'd0,
                    "RKOP RESULT_TASKS");
        expect_word(PAGE_RKOP + 32'h28, expected_error == 0 ? 32'd0 : 32'd7,
                    "RKOP RESULT_CODE");
        if (dut.disp_engine_code !== (expected_error == 0 ? 8'd0 : 8'd7))
            $fatal(1, "RKOP ENGINE_ERROR_CODE got=%02x expected=%02x",
                   dut.disp_engine_code, expected_error == 0 ? 8'd0 : 8'd7);
        expect_word(PAGE_RKOP + 32'h2c, 32'd1, "RKOP RESULT_ENGINE");
        $display("PASS YPCB_UNIFIED_GEMM_TASKS op=2 slot=1 cycles=%0d input_bytes=%0d weight_bytes=%0d start_amount_qwords=%0d",
                 cycles, input_bytes, weight_bytes, start_amount_qwords);
        $finish;
    end

    initial begin
        #500_000_000;
        $fatal(1, "UNIFIED_GEMM_TASKS watchdog");
    end
endmodule
