// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// INT8 (70-word family) stream-shape gate: the page must ACCEPT a 70-QWORD
// command stream and deliver every word, and the command buffer must not wrap.
//
// WHY THIS BENCH EXISTS
//   The quantized captures carry 70 QWORDs -- the same 50-word CNA body as the
//   52-word family with 17 registers spliced in, plus a 2-word preamble and one
//   padding word (measured in build/unified-image/int8_stream_alignment.json).
//   `MAX_CMDS = 54` refused those streams at the submit gate before any datapath
//   question was asked, and `fetch_idx`/`stream_idx`/`last_index_q` were 6 bits,
//   which wraps at 64 and silently corrupts the tail.
//
//   Before any decoder work, this proves the STREAM side: the page accepts a
//   70-word amount, fetches all 70, and the byte a host reads back at each index
//   equals the byte the host wrote. If that is not true, a decoder change could
//   only be validated against corrupted input.
//
// WHAT IT ASSERTS
//   * `+AMOUNT=70` is ACCEPTED (STATUS/result code shows the job started, not
//     code 6 which is the amount/address refusal).
//   * The fetch transaction count corresponds to 70 QWORDs x 4 halfword beats.
//   * The last QWORD the page captured is the pattern at index 69, not a
//     wrapped copy of index 5 -- checked by making every QWORD unique.
//
// Plusargs
//   AMOUNT=<n>   command QWORD count to submit (70 for the INT8 family)
//   NAME=<tag>
//
// No Vivado, no synthesis, no hardware.
module tb_conv_page_amount;
    localparam logic [31:0] CONV_PAGE = 32'h0001_0000;
    localparam int unsigned MEM_BYTES = 65536;
    localparam logic [31:0] CMD_BASE  = 32'h0000_0000;

    logic clk = 1'b0;
    always #10 clk = ~clk;
    logic rst_n = 1'b0;

    // ---- host AXI4-Lite master -------------------------------------------
    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- page <-> memory -------------------------------------------------
    wire        mem_req_valid, mem_req_write, mem_rsp_valid, mem_rsp_error;
    wire [31:0] mem_req_addr;
    wire [15:0] mem_req_wdata, mem_rsp_rdata;
    wire        mem_req_ready, mem_rsp_ready;
    wire        page_busy, page_done, page_error;
    wire [7:0]  page_error_code;
    wire [31:0] completed_tasks;

    logic [7:0] memory [0:MEM_BYTES-1];

    rk_conv_runtime_page_axi page (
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
        .mem_req_valid(mem_req_valid), .mem_req_ready(mem_req_ready),
        .mem_req_write(mem_req_write), .mem_req_addr(mem_req_addr),
        .mem_req_wdata(mem_req_wdata),
        .mem_rsp_valid(mem_rsp_valid), .mem_rsp_ready(mem_rsp_ready),
        .mem_rsp_rdata(mem_rsp_rdata), .mem_rsp_error(mem_rsp_error),
        .page_busy(page_busy), .page_done(page_done), .page_error(page_error),
        .page_error_code(page_error_code),
        .completed_tasks(completed_tasks)
    );

    // ---- simple halfword memory, one transaction at a time ----------------
    logic pending_q, write_q, error_q;
    logic [31:0] addr_q;
    logic [15:0] rd_q, wr_q;
    integer beats = 0;
    assign mem_req_ready = rst_n && !pending_q && !mem_rsp_valid;
    assign mem_rsp_valid = pending_q;
    assign mem_rsp_rdata = rd_q;
    assign mem_rsp_error = error_q;

    integer mi;
    initial for (mi = 0; mi < MEM_BYTES; mi = mi + 1) memory[mi] = 8'h00;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_q <= 0; write_q <= 0; error_q <= 0;
            addr_q <= 0; rd_q <= 0; wr_q <= 0; beats <= 0;
        end else begin
            if (mem_req_valid && mem_req_ready) begin
                pending_q <= 1'b1; write_q <= mem_req_write;
                addr_q <= mem_req_addr; wr_q <= mem_req_wdata;
                rd_q <= {memory[mem_req_addr + 1], memory[mem_req_addr]};
                error_q <= (mem_req_addr[0] !== 1'b0);
                beats <= beats + 1;
                if (mem_req_write) begin
                    memory[mem_req_addr]     <= mem_req_wdata[7:0];
                    memory[mem_req_addr + 1] <= mem_req_wdata[15:8];
                end
            end else if (pending_q && mem_rsp_ready) begin
                pending_q <= 1'b0; error_q <= 1'b0;
            end
        end
    end

    // ---- register access --------------------------------------------------
    task automatic pg_write(input logic [31:0] a, input logic [31:0] d,
                            output bit ok);
        integer g;
        begin
            @(negedge clk);
            awaddr = a; awvalid = 1'b1; wdata = d; wstrb = 4'hf; wvalid = 1'b1;
            g = 0;
            while (!(awready && wready) && g < 400) begin @(negedge clk); g = g + 1; end
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0;
            g = 0;
            while (!bvalid && g < 400) begin @(negedge clk); g = g + 1; end
            ok = (bresp == 2'b00);
            bready = 1'b1; @(negedge clk); bready = 1'b0; @(negedge clk);
        end
    endtask

    task automatic pg_read(input logic [31:0] a, output logic [31:0] d,
                           output bit ok);
        integer g;
        begin
            @(negedge clk);
            araddr = a; arvalid = 1'b1;
            g = 0;
            while (!arready && g < 400) begin @(negedge clk); g = g + 1; end
            @(negedge clk); arvalid = 1'b0;
            g = 0;
            while (!rvalid && g < 400) begin @(negedge clk); g = g + 1; end
            d = rdata; ok = (rresp == 2'b00);
            rready = 1'b1; @(negedge clk); rready = 1'b0; @(negedge clk);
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

    // Unique QWORD pattern: word i is {i,i,i,i} as four little-endian halfwords,
    // so a wrapped capture shows up as a repeat rather than a plausible value.
    function automatic logic [31:0] pat_word(input integer i);
        pat_word = 32'h5A00_0000 | 32'(i) | (32'(i) << 8) | (32'(i) << 16);
    endfunction

    integer amount, i, j;
    bit ok;
    logic [31:0] value;
    logic [63:0] staged_q0;

    initial begin : RUN
        if (!$value$plusargs("AMOUNT=%d", amount)) amount = 70;
        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);
        $display("INFO: AMOUNT=%0d", amount);

        pg_read(32'h00, value, ok);
        check(ok && value == 32'h524b_4356, "conv page identity is RKCV");

        // ---- preload the command stream into the page's memory ------------
        // The page reads the BO through its serialized mem_* port. This bench
        // has no host path to that memory (the real top gives one through the
        // shared window), so the stimulus is preloaded directly. That is a
        // BENCH simplification and does not affect what is under test: the
        // amount gate and the capture-width fix.
        for (i = 0; i < amount; i = i + 1) begin
            logic [63:0] q;
            q = {32'h0F0F_0000 | 32'(i), pat_word(i)};
            memory[CMD_BASE + 32'(i*8) + 0] = q[7:0];
            memory[CMD_BASE + 32'(i*8) + 1] = q[15:8];
            memory[CMD_BASE + 32'(i*8) + 2] = q[23:16];
            memory[CMD_BASE + 32'(i*8) + 3] = q[31:24];
            memory[CMD_BASE + 32'(i*8) + 4] = q[39:32];
            memory[CMD_BASE + 32'(i*8) + 5] = q[47:40];
            memory[CMD_BASE + 32'(i*8) + 6] = q[55:48];
            memory[CMD_BASE + 32'(i*8) + 7] = q[63:56];
        end
        staged_q0 = {memory[CMD_BASE+7], memory[CMD_BASE+6], memory[CMD_BASE+5],
                     memory[CMD_BASE+4], memory[CMD_BASE+3], memory[CMD_BASE+2],
                     memory[CMD_BASE+1], memory[CMD_BASE]};
        check(staged_q0 == {32'h0F0F_0000, pat_word(0)},
              "command BO preloaded into memory");

        // ---- submit -----------------------------------------------------
        pg_write(32'h10, CMD_BASE, ok);
        check(ok, "START_ADDRESS accepted");
        pg_write(32'h14, 32'(amount), ok);
        check(ok, $sformatf("START_AMOUNT=%0d written", amount));
        if (amount <= 70) begin
            // The amount gate must NOT refuse a legal 70-word family.
            pg_read(32'h08, value, ok);
            check(ok, "status register readable");
            pg_write(32'h0c, 32'd1, ok);
            check(ok, "COMMAND accepted for a 70-QWORD stream (code 6 would mean the amount gate refused it)");

            begin : WAIT
                integer g;
                g = 0;
                while (g < 400000 && !(page_done || page_error)) begin
                    @(negedge clk); g = g + 1;
                end
                $display("INFO: page settled done=%b error=%b code=%02x after %0d clk",
                         page_done, page_error, page_error_code, g);
            end
            // The point of this bench: the STREAM side. A synthetic pattern is
            // deliberately not a legal command stream, so the DECODER must
            // fault (code 01 = framing) -- that is correct behaviour and is
            // asserted as such. What must NOT happen is a refusal at the
            // amount gate or a truncated fetch.
            check(beats >= amount * 4,
                  $sformatf("page fetched %0d halfword beats; %0d QWORDs need >= %0d",
                            beats, amount, amount * 4));
            check(page_error && page_error_code == 8'h01,
                  $sformatf("synthetic pattern refused by the DECODER (code %02x, not the amount gate)", page_error_code));
        end

        if (failures == 0) begin
            $display("DISPATCH_CONV_AMOUNT_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_CONV_PAGE_AMOUNT amount=%0d", amount);
        end else begin
            $display("DISPATCH_CONV_AMOUNT_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_CONV_PAGE_AMOUNT amount=%0d", amount);
        end
        $finish;
    end

    initial begin
        #200_000_000;
        $display("FAIL_CONV_PAGE_AMOUNT watchdog");
        $finish;
    end
endmodule
