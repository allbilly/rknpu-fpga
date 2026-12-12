// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Stage 3b directed test: full conv page with a 70-QWORD INT8 stream.
//
// The page is exercised through its real AXI4-Lite control registers and its
// 16-bit memory master. A preloaded memory image contains the staged
// input/weight/bias BOs and the canonical 70-QWORD command stream at CMD_BASE.
// The test submits the job, waits for page completion, and dumps the complete
// output BO for byte-exact comparison against the device capture.
//
// Plusargs: MEM=<hex> OUT_BASE=<byte address> OUT_BYTES=<count>
module tb_conv_int8_page;
    localparam logic [31:0] CMD_BASE = 32'h0000_E900;
    localparam int unsigned MEM_WORDS = 32768;   // 64 KiB

    logic clk = 1'b0;
    always #10 clk = ~clk;
    logic rst_n = 1'b0;

    // ---- AXI4-Lite master ------------------------------------------------
    logic [15:0] awaddr = 0, araddr = 0;
    logic [31:0] wdata = 0;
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

    logic [15:0] memory [0:MEM_WORDS-1];

    rk_conv_runtime_page_axi page (
        .clk(clk), .rst_n(rst_n), .page_cancel(1'b0), .memory_ready(1'b1),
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

    // One outstanding halfword transaction, one-cycle response. The page's
    // fetch path and the INT8 engine both drive the same master.
    logic pending_q, write_q, error_q;
    logic [31:0] addr_q;
    logic [15:0] rd_q, wr_q;
    integer beats = 0;
    assign mem_req_ready = rst_n && !pending_q && !mem_rsp_valid;
    assign mem_rsp_valid = pending_q;
    assign mem_rsp_rdata = rd_q;
    assign mem_rsp_error = error_q;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending_q <= 1'b0; write_q <= 1'b0; error_q <= 1'b0;
            addr_q <= 32'd0; rd_q <= 16'd0; wr_q <= 16'd0; beats <= 0;
        end else begin
            if (mem_req_valid && mem_req_ready) begin
                if (mem_req_addr[0])
                    $fatal(1, "FAIL_CONV_INT8_PAGE odd memory address %08x",
                           mem_req_addr);
                pending_q <= 1'b1; write_q <= mem_req_write;
                addr_q <= mem_req_addr; wr_q <= mem_req_wdata;
                rd_q <= memory[mem_req_addr[15:1]];
                error_q <= 1'b0;
                beats <= beats + 1;
                if (mem_req_write) begin
                    memory[mem_req_addr[15:1]] <= mem_req_wdata;
                end
            end else if (pending_q && mem_rsp_ready) begin
                pending_q <= 1'b0; error_q <= 1'b0;
            end
        end
    end

    // ---- AXI4-Lite helpers ----------------------------------------------
    task automatic pg_write(input logic [15:0] a, input logic [31:0] d,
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

    task automatic pg_read(input logic [15:0] a, output logic [31:0] d,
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
            end else begin
                $display("PASS [%0d] %s", checks, what);
            end
        end
    endtask

    string mem_file, out_file;
    integer out_bytes, fd, i;
    logic [31:0] out_base, value;
    bit ok;
    logic [7:0] byte_out;

    initial begin : RUN
        if (!$value$plusargs("MEM=%s", mem_file)) $fatal(1, "missing +MEM");
        if (!$value$plusargs("OUT=%s", out_file)) $fatal(1, "missing +OUT");
        if (!$value$plusargs("OUT_BASE=%h", out_base)) $fatal(1, "missing +OUT_BASE");
        if (!$value$plusargs("OUT_BYTES=%d", out_bytes)) $fatal(1, "missing +OUT_BYTES");
        $readmemh(mem_file, memory);

        rst_n = 1'b0; repeat (10) @(posedge clk); rst_n = 1'b1;
        repeat (5) @(posedge clk);

        pg_read(32'h00, value, ok);
        check(ok && value == 32'h524b_4356, "conv page identity is RKCV");

        pg_write(32'h10, CMD_BASE, ok);
        check(ok, "START_ADDRESS accepted");
        pg_write(32'h14, 32'd70, ok);
        check(ok, "START_AMOUNT=70 accepted");
        pg_write(32'h18, 32'h1a78_5eed, ok);
        check(ok, "JOB_TAG accepted");
        pg_write(32'h0c, 32'd1, ok);
        check(ok, "COMMAND submit accepted");

        begin : WAIT
            integer g;
            g = 0;
            while (g < 3000000 && !(page_done || page_error)) begin
                @(negedge clk); g = g + 1;
            end
            $display("INFO page settled done=%b error=%b code=%02x after %0d clk, beats=%0d",
                     page_done, page_error, page_error_code, g, beats);
            $display("INFO family=%b amount=%0d cap0=%016x cap1=%016x dec_code=%02x",
                     page.int8_family_q, page.amount_q, page.capture[0],
                     page.capture[1], page.int8_dec_code);
            $display("INFO reg_start=%08x start_amount=%08x mem_e900=%04x fetch_addr=%08x",
                     page.reg_start_address, page.reg_start_amount,
                     memory[16'hE900 >> 1], page.fetch_addr);
        end
        check(page_done && !page_error,
              $sformatf("page completed cleanly (error=%b code=%02x)",
                        page_error, page_error_code));
        check(completed_tasks == 32'd1, "completed_tasks is 1");

        pg_read(32'h1c, value, ok);
        check(ok && value[0] == 1'b1 && value[1] == 1'b0,
              $sformatf("RESULT done/error = %08x", value));
        check(value[15:8] == 8'd1, "RESULT tasks = 1");
        pg_read(32'h20, value, ok);
        $display("INFO OBSERVATION=%08x INPUT_BYTES read pending", value);

        fd = $fopen(out_file, "w");
        if (fd == 0) $fatal(1, "cannot open output dump");
        for (i = 0; i < out_bytes; i = i + 1) begin
            byte_out = memory[(out_base + i) >> 1] >>
                       (8 * ((out_base + i) & 1));
            $fdisplay(fd, "%02x", byte_out);
        end
        $fclose(fd);

        if (failures == 0) begin
            $display("PASS_CONV_INT8_PAGE checks=%0d beats=%0d", checks, beats);
        end else begin
            $display("FAIL_CONV_INT8_PAGE checks=%0d failures=%0d", checks, failures);
        end
        $finish;
    end

    initial begin
        #500_000_000;
        $display("FAIL_CONV_INT8_PAGE watchdog");
        $finish;
    end
endmodule
