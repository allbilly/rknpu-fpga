// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Directed RKOP PAGE_INDEX contract test (no full top).
//
//  * OP_POOL, PAGE_INDEX=18: accepted, job_page_index=18, slot 4 start,
//    clean completion.
//  * OP_POOL, PAGE_INDEX=19: refused with code 0x09, no start.
//  * OP_CONV, PAGE_INDEX=1: refused with code 0x0a, no start.
//  * COMMAND=2 clears PAGE_INDEX to 0 (readback).
module tb_op_dispatch_page;
    logic clk = 1'b0;
    always #10 clk = ~clk;
    logic rst_n = 1'b0;

    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    wire [5:0] eng_start_valid, eng_start_ready;
    wire [5:0][31:0] eng_start_address, eng_start_amount;
    wire [31:0] eng_start_tag;
    wire [5:0] eng_busy, eng_error;
    logic [5:0] eng_done = 6'h00;
    wire [5:0][7:0] eng_error_code;
    wire [5:0][31:0] eng_completed_tasks;
    wire irq, busy, done, error;
    wire [7:0] error_code, engine_error_code;
    wire [31:0] result_tag, result_tasks, job_page_index;
    wire [7:0] result_engine;

    assign eng_start_ready = 6'h3f;
    assign eng_busy = 6'h00;
    assign eng_error = 6'h00;
    assign eng_error_code = 48'd0;
    assign eng_completed_tasks = 192'd0;

    rk_op_dispatch #(.NENGINES(6), .POOL_PAGES(19),
                     .START_TIMEOUT_CYCLES(64), .JOB_TIMEOUT_CYCLES(1000))
    dut (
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
        .irq(irq), .busy(busy), .done(done), .error(error),
        .error_code(error_code), .engine_error_code(engine_error_code),
        .result_tag(result_tag), .result_tasks(result_tasks),
        .result_engine(result_engine), .job_page_index(job_page_index)
    );

    task automatic wr(input logic [31:0] a, input logic [31:0] d,
                      output bit ok);
        integer g;
        begin
            @(negedge clk);
            awaddr = a; awvalid = 1'b1;
            wdata = d; wstrb = 4'hf; wvalid = 1'b1;
            g = 0;
            while (!(awready && wready) && g < 100) begin
                @(negedge clk); g = g + 1;
            end
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0;
            g = 0;
            while (!bvalid && g < 100) begin @(negedge clk); g = g + 1; end
            ok = (bresp == 2'b00) && bvalid;
            bready = 1'b1; @(negedge clk); bready = 1'b0;
        end
    endtask

    task automatic rd(input logic [31:0] a, output logic [31:0] d,
                      output bit ok);
        integer g;
        begin
            @(negedge clk);
            araddr = a; arvalid = 1'b1;
            g = 0;
            while (!arready && g < 100) begin @(negedge clk); g = g + 1; end
            @(negedge clk); arvalid = 1'b0;
            g = 0;
            while (!rvalid && g < 100) begin @(negedge clk); g = g + 1; end
            d = rdata; ok = (rresp == 2'b00) && rvalid;
            rready = 1'b1; @(negedge clk); rready = 1'b0;
        end
    endtask

    integer checks = 0;
    task automatic ck(input bit cond, input string what);
        begin
            checks = checks + 1;
            if (cond !== 1'b1) $fatal(1, "FAIL_OP_DISPATCH_PAGE %s checks=%0d", what, checks);
        end
    endtask

    task automatic ack;
        bit ok;
        begin
            wr(32'h0c, 32'd2, ok);
            ck(ok, "ack write accepted");
        end
    endtask

    task automatic program_job(input logic [31:0] op, input logic [31:0] addr,
                           input logic [31:0] amount, input logic [31:0] tag,
                           input logic [31:0] page);
        bit ok;
        begin
            wr(32'h10, op, ok); ck(ok, "op write");
            wr(32'h14, addr, ok); ck(ok, "addr write");
            wr(32'h18, amount, ok); ck(ok, "amount write");
            wr(32'h1c, tag, ok); ck(ok, "tag write");
            wr(32'h34, page, ok); ck(ok, "page write");
        end
    endtask

    task automatic expect_refusal(input logic [31:0] op, input logic [31:0] page,
                                  input logic [31:0] code, input string label);
        logic [31:0] value;
        bit ok;
        begin
            ack;
            program_job(op, 32'h100, 32'd4, 32'hA5A5_0001, page);
            wr(32'h0c, 32'd1, ok);
            ck(ok, {label, ": submit write accepted"});
            @(negedge clk); @(negedge clk);
            rd(32'h28, value, ok);
            ck(ok && value == code, {label, ": result code"});
            rd(32'h08, value, ok);
            ck(ok && value[2] == 1'b1, {label, ": sticky error status"});
            ck(eng_start_valid == 6'h00, {label, ": no engine start"});
            rd(32'h34, value, ok);
            ck(ok && value == page, {label, ": page readback"});
        end
    endtask

    initial begin : RUN
        rst_n = 1'b0; repeat (5) @(posedge clk); rst_n = 1'b1;
        repeat (2) @(posedge clk);

        // Positive: pool page 18 is accepted and routed to slot 4.
        ack;
        program_job(32'd1, 32'h100, 32'd4, 32'hA5A5_0012, 32'd18);
        begin : SUBMIT_POS
            bit ok;
            wr(32'h0c, 32'd1, ok);
            ck(ok, "positive: submit accepted");
        end
        repeat (5) @(negedge clk);
        ck(job_page_index == 32'd18, "positive: job_page_index 18");
        eng_done = 6'h10;
        begin : WAIT_DONE
            integer g;
            g = 0;
            while (!done && g < 100) begin @(posedge clk); g = g + 1; end
        end
        ck(done && !error, "positive: clean completion");
        @(negedge clk); eng_done = 6'h00;
        begin
            logic [31:0] value; bit ok;
            rd(32'h28, value, ok);
            ck(ok && value == 0, "positive: result code 0");
            rd(32'h2c, value, ok);
            ck(ok && value == 4, "positive: result engine 4");
        end

        // Negative: pool page 19 is out of range.
        expect_refusal(32'd1, 32'd19, 32'd9, "pool page 19");
        // Negative: non-pool OP with a nonzero page selector.
        expect_refusal(32'd0, 32'd1, 32'd10, "conv page 1");
        // ACK clears the page register.
        ack;
        begin
            logic [31:0] value; bit ok;
            rd(32'h34, value, ok);
            ck(ok && value == 0, "ack clears page index");
        end

        $display("PASS_OP_DISPATCH_PAGE checks=%0d", checks);
        $finish;
    end

    initial begin
        #5_000_000;
        $fatal(1, "FAIL_OP_DISPATCH_PAGE watchdog");
    end
endmodule
