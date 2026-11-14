// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Captured page-0 pooling descriptor through the complete unified top.
//
// Page 0 is the explicitly generated first READY pooling case
// (fp16_avg_global_k3x5_valid_c8_h3w5). The unified RKOP page-base table targets
// POOL_BAND_BASE, so this bench qualifies that one fixed page only; it does not
// invent or exercise a selector for the other 18 pages.
module tb_ypcb_unified_pool;
    localparam logic [31:0] PAGE_RKOP = 32'h0002_0000;
    localparam logic [31:0] POOL_PAGE0 = 32'h0004_0000;
    localparam integer MAX_WORDS = 4096;

    logic clk = 1'b0;
    always #10 clk = ~clk;
    wire [2:0] leds;
    ypcb_unified_top #(.LED_ACTIVE_LOW(1'b0)) dut (
        .SYS_CLK(clk), .led_3bits_tri_o(leds)
    );

    logic tck = 0, capture = 0, shift = 0, update = 0, sel = 0, tdi = 0;
    wire tdo = dut.u_bscan.TDO;
    initial begin
        force dut.u_bscan.TCK = tck;
        force dut.u_bscan.CAPTURE = capture;
        force dut.u_bscan.SHIFT = shift;
        force dut.u_bscan.UPDATE = update;
        force dut.u_bscan.SEL = sel;
        force dut.u_bscan.TDI = tdi;
    end
    `include "host/mailbox_scan.svh"

    logic [15:0] sequence_q = 16'h0;
    integer frames = 0;
    integer checks = 0;
    logic [31:0] value;

    task automatic command(input logic [7:0] opcode,
                           input logic [31:0] address,
                           input logic [511:0] data,
                           output logic [511:0] result);
        logic [639:0] packet, received;
        integer polls;
        begin
            sequence_q = sequence_q + 1'b1;
            packet = {36'b0, 32'h4f54504a, sequence_q, opcode, 4'hf,
                      address, data};
            scan_frame(packet, received);
            polls = 0;
            while ((received[567:536] != 32'h4f54504a ||
                    received[535:520] != sequence_q) && polls < 8) begin
                scan_frame(640'b0, received);
                polls = polls + 1;
            end
            if (received[567:536] !== 32'h4f54504a ||
                received[535:520] !== sequence_q || received[519:512] !== 8'd0)
                $fatal(1, "UNIFIED_POOL mailbox failure op=%0d addr=%08x status=%02x",
                       opcode, address, received[519:512]);
            result = received[511:0];
            frames = frames + 1;
            checks = checks + 1;
        end
    endtask

    task automatic write_word(input logic [31:0] address,
                              input logic [31:0] data);
        logic [511:0] unused;
        begin command(8'd2, address, {480'b0, data}, unused); end
    endtask

    task automatic read_word(input logic [31:0] address,
                             output logic [31:0] data);
        logic [511:0] result;
        begin
            command(8'd1, address, 512'b0, result);
            data = result[31:0];
        end
    endtask

    task automatic write_block(input logic [31:0] address,
                               input logic [511:0] data);
        logic [511:0] unused;
        begin command(8'd4, address, data, unused); end
    endtask

    task automatic read_block(input logic [31:0] address,
                              output logic [511:0] data);
        begin command(8'd3, address, 512'b0, data); end
    endtask

    task automatic expect_word(input logic [31:0] address,
                               input logic [31:0] expected,
                               input string label);
        begin
            read_word(address, value);
            if (value !== expected)
                $fatal(1, "UNIFIED_POOL %s at %08x got=%08x expected=%08x",
                       label, address, value, expected);
            checks = checks + 1;
        end
    endtask

    logic [31:0] input_words [0:MAX_WORDS-1];
    logic [31:0] out_init_words [0:MAX_WORDS-1];
    logic [31:0] command_words [0:MAX_WORDS-1];
    string input_file, out_init_file, command_file, output_file;
    logic [31:0] input_base, output_base, command_base;
    integer input_bytes, out_init_bytes, command_qwords, output_bytes;
    integer input_count, out_init_count, command_count;
    integer i, j, fd, cycles;
    logic [511:0] output_line;

    task automatic load_hex(input string path,
                            inout logic [31:0] words [0:MAX_WORDS-1],
                            output integer count);
        integer file_handle, got;
        begin
            count = 0;
            file_handle = $fopen(path, "r");
            if (file_handle == 0) $fatal(1, "cannot open staged file %s", path);
            while (count < MAX_WORDS) begin
                got = $fscanf(file_handle, "%h\n", words[count]);
                if (got != 1) break;
                count = count + 1;
            end
            $fclose(file_handle);
        end
    endtask

    task automatic stage_words(input logic [31:0] base,
                               input integer count,
                               input logic [31:0] words [0:MAX_WORDS-1]);
        integer first, lane, remaining;
        logic [511:0] block;
        begin
            for (first = 0; first < count; first = first + 16) begin
                remaining = count - first;
                if (remaining >= 16) begin
                    block = '0;
                    for (lane = 0; lane < 16; lane = lane + 1)
                        block[lane*32 +: 32] = words[first + lane];
                    write_block(base + 32'(first * 4), block);
                end else begin
                    for (lane = 0; lane < remaining; lane = lane + 1)
                        write_word(base + 32'((first + lane) * 4),
                                   words[first + lane]);
                end
            end
        end
    endtask

    task automatic check_words(input logic [31:0] base,
                               input integer count,
                               input logic [31:0] words [0:MAX_WORDS-1],
                               input string label);
        integer first, lane, remaining;
        logic [511:0] block;
        logic [31:0] got;
        begin
            for (first = 0; first < count; first = first + 16) begin
                remaining = count - first;
                if (remaining >= 16) begin
                    read_block(base + 32'(first * 4), block);
                    for (lane = 0; lane < 16; lane = lane + 1)
                        if (block[lane*32 +: 32] !== words[first + lane])
                            $fatal(1, "UNIFIED_POOL %s word %0d changed",
                                   label, first + lane);
                end else begin
                    for (lane = 0; lane < remaining; lane = lane + 1) begin
                        read_word(base + 32'((first + lane) * 4), got);
                        if (got !== words[first + lane])
                            $fatal(1, "UNIFIED_POOL %s word %0d changed",
                                   label, first + lane);
                    end
                end
            end
            checks = checks + 1;
        end
    endtask

    initial begin : RUN
        repeat (200) @(posedge clk);
        if (!$value$plusargs("INPUT_FILE=%s", input_file) ||
            !$value$plusargs("OUT_INIT_FILE=%s", out_init_file) ||
            !$value$plusargs("COMMAND_FILE=%s", command_file) ||
            !$value$plusargs("OUTPUT_FILE=%s", output_file) ||
            !$value$plusargs("INPUT_BASE=%h", input_base) ||
            !$value$plusargs("OUTPUT_BASE=%h", output_base) ||
            !$value$plusargs("COMMAND_BASE=%h", command_base) ||
            !$value$plusargs("INPUT_BYTES=%d", input_bytes) ||
            !$value$plusargs("OUT_INIT_BYTES=%d", out_init_bytes) ||
            !$value$plusargs("COMMAND_QWORDS=%d", command_qwords) ||
            !$value$plusargs("OUTPUT_BYTES=%d", output_bytes))
            $fatal(1, "UNIFIED_POOL missing required fixture plusargs");

        for (i = 0; i < MAX_WORDS; i = i + 1) begin
            input_words[i] = 0;
            out_init_words[i] = 0;
            command_words[i] = 0;
        end
        load_hex(input_file, input_words, input_count);
        load_hex(out_init_file, out_init_words, out_init_count);
        load_hex(command_file, command_words, command_count);
        if (input_count * 4 != input_bytes || out_init_count * 4 != out_init_bytes ||
            command_count * 4 != command_qwords * 8 || output_bytes != 4096 ||
            input_bytes != 4096 || out_init_bytes != output_bytes ||
            (input_base & 32'h3f) != 0 || (output_base & 32'h3f) != 0 ||
            (command_base & 32'h3f) != 0)
            $fatal(1, "UNIFIED_POOL fixture sizes/alignment disagree with metadata");

        stage_words(input_base, input_count, input_words);
        stage_words(output_base, out_init_count, out_init_words);
        stage_words(command_base, command_count, command_words);
        check_words(input_base, input_count, input_words, "input BO before submit");
        check_words(output_base, out_init_count, out_init_words,
                    "out_init BO before submit");
        check_words(command_base, command_count, command_words,
                    "raw command BO before submit");

        // Fixed page 0 maps to this generated identity and captured case. No
        // descriptor field is repurposed as a selector.
        expect_word(POOL_PAGE0, 32'h524b_5001, "pool page-0 identity");
        write_word(PAGE_RKOP + 32'h10, 32'd1);             // OP=pool
        write_word(PAGE_RKOP + 32'h14, command_base);      // raw command BO address
        write_word(PAGE_RKOP + 32'h18, 32'(command_qwords));
        write_word(PAGE_RKOP + 32'h1c, 32'hB001_0001);     // test tag
        write_word(PAGE_RKOP + 32'h0c, 32'd1);             // submit

        cycles = 0;
        while ((dut.disp_done !== 1'b1) && (dut.disp_error !== 1'b1) &&
               (cycles < (1 << 20))) begin
            @(posedge clk);
            cycles = cycles + 1;
        end
        if (dut.disp_done !== 1'b1 || dut.disp_error !== 1'b0)
            $fatal(1, "UNIFIED_POOL dispatch timeout/error after %0d cycles, code=%02x",
                   cycles, dut.disp_error_code);
        expect_word(PAGE_RKOP + 32'h28, 32'h0, "RESULT_CODE");
        expect_word(PAGE_RKOP + 32'h20, 32'hB001_0001, "RESULT_TAG");
        expect_word(PAGE_RKOP + 32'h24, 32'd1, "RESULT_TASKS");
        expect_word(PAGE_RKOP + 32'h2c, 32'd4, "RESULT_ENGINE slot");
        check_words(input_base, input_count, input_words, "input BO after execution");
        check_words(command_base, command_count, command_words,
                    "raw command BO after execution");

        fd = $fopen(output_file, "w");
        if (fd == 0) $fatal(1, "cannot create output dump %s", output_file);
        for (i = 0; i < output_bytes; i = i + 64) begin
            read_block(output_base + 32'(i), output_line);
            for (j = 0; j < 16; j = j + 1)
                $fdisplay(fd, "%08x", output_line[j*32 +: 32]);
        end
        $fclose(fd);
        checks = checks + 1;
        $display("PASS YPCB_UNIFIED_POOL op=1 slot=4 page=0 case=fp16_avg_global_k3x5_valid_c8_h3w5 output_bytes=%0d cycles=%0d frames=%0d checks=%0d",
                 output_bytes, cycles, frames, checks);
        $finish;
    end

    initial begin
        #500_000_000;
        $fatal(1, "UNIFIED_POOL watchdog");
    end
endmodule
