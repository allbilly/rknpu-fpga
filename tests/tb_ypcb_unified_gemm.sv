// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Captured GEMM descriptor through the complete unified top.
//
// The job declares output as output-only, with no initial BO. The harness uses a
// deterministic test-only canary image for that BO, then checks the captured
// output surface numerically and every byte beyond the declared surface against
// the canary. This is a slot-1 integration smoke, not a claim that the captured
// output allocation's undocumented initial contents were replayed.
module tb_ypcb_unified_gemm;
    localparam logic [31:0] PAGE_RKOP = 32'h0002_0000;
    localparam logic [31:0] PAGE_GEMM = 32'h0001_1000;
    localparam integer MAX_WORDS = 4096;
    localparam logic [31:0] OUTPUT_CANARY = 32'hA5C3_5A3C;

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
                $fatal(1, "UNIFIED_GEMM mailbox failure op=%0d addr=%08x status=%02x",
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
                $fatal(1, "UNIFIED_GEMM %s at %08x got=%08x expected=%08x",
                       label, address, value, expected);
            checks = checks + 1;
        end
    endtask

    logic [31:0] input_words [0:MAX_WORDS-1];
    logic [31:0] weight_words [0:MAX_WORDS-1];
    logic [31:0] command_words [0:MAX_WORDS-1];
    string input_file, weight_file, command_file, output_file;
    logic [31:0] input_base, weight_base, output_base, command_base;
    integer input_bytes, weight_bytes, command_qwords, start_amount_qwords;
    integer output_bytes, surface_bytes;
    integer input_count, weight_count, command_count;
    integer i, j, fd, cycles;
    logic [511:0] line;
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
                            $fatal(1, "UNIFIED_GEMM %s word %0d changed",
                                   label, first + lane);
                end else begin
                    for (lane = 0; lane < remaining; lane = lane + 1) begin
                        read_word(base + 32'((first + lane) * 4), got);
                        if (got !== words[first + lane])
                            $fatal(1, "UNIFIED_GEMM %s word %0d changed",
                                   label, first + lane);
                    end
                end
            end
            checks = checks + 1;
        end
    endtask

    task automatic fill_output_canary;
        integer offset, lane;
        logic [511:0] block;
        begin
            for (lane = 0; lane < 16; lane = lane + 1)
                block[lane*32 +: 32] = OUTPUT_CANARY;
            for (offset = 0; offset < output_bytes; offset = offset + 64)
                write_block(output_base + 32'(offset), block);
            checks = checks + 1;
        end
    endtask

    task automatic check_canary_tail;
        integer offset, lane;
        logic [511:0] block;
        begin
            for (offset = surface_bytes; offset < output_bytes; offset = offset + 64) begin
                read_block(output_base + 32'(offset), block);
                for (lane = 0; lane < 16; lane = lane + 1)
                    if (block[lane*32 +: 32] !== OUTPUT_CANARY)
                        $fatal(1, "UNIFIED_GEMM output tail byte offset %0d changed",
                               offset + lane * 4);
            end
            checks = checks + 1;
        end
    endtask

    initial begin : RUN
        repeat (200) @(posedge clk);
        if (!$value$plusargs("INPUT_FILE=%s", input_file) ||
            !$value$plusargs("WEIGHT_FILE=%s", weight_file) ||
            !$value$plusargs("COMMAND_FILE=%s", command_file) ||
            !$value$plusargs("OUTPUT_FILE=%s", output_file) ||
            !$value$plusargs("INPUT_BASE=%h", input_base) ||
            !$value$plusargs("WEIGHT_BASE=%h", weight_base) ||
            !$value$plusargs("OUTPUT_BASE=%h", output_base) ||
            !$value$plusargs("COMMAND_BASE=%h", command_base) ||
            !$value$plusargs("INPUT_BYTES=%d", input_bytes) ||
            !$value$plusargs("WEIGHT_BYTES=%d", weight_bytes) ||
            !$value$plusargs("COMMAND_QWORDS=%d", command_qwords) ||
            !$value$plusargs("START_AMOUNT=%d", start_amount_qwords) ||
            !$value$plusargs("OUTPUT_BYTES=%d", output_bytes) ||
            !$value$plusargs("SURFACE_BYTES=%d", surface_bytes))
            $fatal(1, "UNIFIED_GEMM missing required fixture plusargs");

        for (i = 0; i < MAX_WORDS; i = i + 1) begin
            input_words[i] = 0;
            weight_words[i] = 0;
            command_words[i] = 0;
        end
        load_hex(input_file, input_words, input_count);
        load_hex(weight_file, weight_words, weight_count);
        load_hex(command_file, command_words, command_count);
        if (input_count * 4 != input_bytes || weight_count * 4 != weight_bytes ||
            command_count * 4 != command_qwords * 8 || output_bytes != 4096 ||
            command_qwords != 50 || start_amount_qwords != 45 ||
            surface_bytes <= 0 || surface_bytes > output_bytes ||
            (surface_bytes % 64) != 0 ||
            (input_base & 32'h3f) != 0 || (weight_base & 32'h3f) != 0 ||
            (command_base & 32'h3f) != 0 || (output_base & 32'h3f) != 0)
            $fatal(1, "UNIFIED_GEMM fixture sizes/alignment disagree with metadata");

        stage_words(input_base, input_count, input_words);
        stage_words(weight_base, weight_count, weight_words);
        stage_words(command_base, command_count, command_words);
        fill_output_canary();
        check_words(input_base, input_count, input_words, "input BO before submit");
        check_words(weight_base, weight_count, weight_words, "weight BO before submit");
        check_words(command_base, command_count, command_words,
                    "raw command BO before submit");

        expect_word(PAGE_GEMM, 32'h524b_434d, "GEMM page identity");
        write_word(PAGE_RKOP + 32'h10, 32'd2);             // OP=GEMM
        write_word(PAGE_RKOP + 32'h14, command_base);      // raw command BO address
        write_word(PAGE_RKOP + 32'h18, 32'(start_amount_qwords));
        write_word(PAGE_RKOP + 32'h1c, 32'h6E11_0C01);     // test tag
        write_word(PAGE_RKOP + 32'h0c, 32'd1);             // submit

        cycles = 0;
        while ((dut.disp_done !== 1'b1) && (dut.disp_error !== 1'b1) &&
               (cycles < (1 << 20))) begin
            @(posedge clk);
            cycles = cycles + 1;
        end
        if (dut.disp_done !== 1'b1 || dut.disp_error !== 1'b0)
            $fatal(1, "UNIFIED_GEMM dispatch timeout/error after %0d cycles, code=%02x",
                   cycles, dut.disp_error_code);
        expect_word(PAGE_RKOP + 32'h28, 32'h0, "RESULT_CODE");
        expect_word(PAGE_RKOP + 32'h20, 32'h6E11_0C01, "RESULT_TAG");
        expect_word(PAGE_RKOP + 32'h24, 32'd1, "RESULT_TASKS");
        expect_word(PAGE_RKOP + 32'h2c, 32'd1, "RESULT_ENGINE slot");
        check_words(input_base, input_count, input_words, "input BO after execution");
        check_words(weight_base, weight_count, weight_words, "weight BO after execution");
        check_words(command_base, command_count, command_words,
                    "raw command BO after execution");
        check_canary_tail();

        fd = $fopen(output_file, "w");
        if (fd == 0) $fatal(1, "cannot create output dump %s", output_file);
        for (i = 0; i < output_bytes; i = i + 64) begin
            read_block(output_base + 32'(i), line);
            for (j = 0; j < 16; j = j + 1)
                $fdisplay(fd, "%08x", line[j*32 +: 32]);
        end
        $fclose(fd);
        checks = checks + 1;
        $display("PASS YPCB_UNIFIED_GEMM op=2 slot=1 output_bytes=%0d surface_bytes=%0d cycles=%0d frames=%0d checks=%0d canary=%08x",
                 output_bytes, surface_bytes, cycles, frames, checks, OUTPUT_CANARY);
        $finish;
    end

    initial begin
        #500_000_000;
        $fatal(1, "UNIFIED_GEMM watchdog");
    end
endmodule
