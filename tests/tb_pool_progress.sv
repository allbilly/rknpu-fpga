`timescale 1ns/1ps
module tb_pool_progress;
    bit clk, rst_n, start, rsp;
    always #5 clk = !clk;
    wire req, wr, error, done;
    wire [31:0] addr;
    wire [7:0] code;
    logic [7:0] cmd [0:255];
    logic [15:0] data;
    rk_ppu_pool_corpus_dma #(.CASE(15), .TIMEOUT_CYCLES(8)) dma (
        .clk, .rst_n, .start_valid(start), .start_address(32'd0),
        .start_amount(32'd28), .result_ready(1'b1), .error, .error_code(code), .done,
        .mem_req_valid(req), .mem_req_ready(1'b1), .mem_req_write(wr),
        .mem_req_addr(addr), .mem_rsp_valid(rsp), .mem_rsp_rdata(data),
        .mem_rsp_error(1'b0));
    always @(posedge clk) begin
        rsp <= req;
        if (req) begin
            if (wr) $fatal(1, "fault path wrote output");
            data <= addr < 256 ? {cmd[addr+1], cmd[addr]} : 16'h0909;
        end
    end

    bit send, ready;
    wire mv, ml, iv, il;
    wire [127:0] ma, ia;
    logic [127:0] atom;
    rk_ppu_pool_max_k1s1_i8_c32 max_leaf (
        .clk, .rst_n, .in_valid(send), .in_atom(atom), .out_ready(ready),
        .out_valid(mv), .out_last(ml), .out_atom(ma));
    rk_ppu_pool_corpus_index_leaf index_leaf (
        .clk, .rst_n, .leaf_valid(send), .leaf_last(1'b1),
        .leaf_value_atom(128'd1), .leaf_index_atom(128'd2), .out_ready(ready),
        .out_valid(iv), .out_last(il), .out_atom(ia));

    task automatic tick;
        @(negedge clk);
    endtask
    initial begin
        #100000 $fatal(1, "stuck DMA");
    end
    initial begin
        $readmemh("cmd.hex", cmd);
        tick(); rst_n = 1; ready = 1; send = 1; atom = 1;
        tick(); ready = 0; atom = 2;
        tick(); send = 0;
        repeat (3) begin
            if ({mv,iv,ml,il} !== 4'b1100 || ma !== 1 || ia !== 1)
                $fatal(1, "first beat lost under backpressure");
            tick();
        end
        ready = 1;
        for (int n = 0; n < 2; n++) begin
            while (!mv || !iv) tick();
            if (ma !== n+1 || ia !== n+1 || ml !== n[0] || il !== n[0])
                $fatal(1, "wrong beat %0d", n);
            tick();
            if (mv || iv) $fatal(1, "duplicate registered transfer");
        end
        for (int mode = 0; mode < 3; mode++) begin
            rst_n = 0; tick(); rst_n = 1; start = 1; tick(); start = 0;
            case (mode)
                0: begin
                    force dma.case_in_ready = 0;
                    force dma.case_in_valid = 0;
                end
                1: force dma.leaf_out_valid = 0;
                2: begin
                    wait (dma.leaf_rst_n);
                    // Bad last on the edge that would issue an input request.
                    force dma.leaf_out_valid = 1;
                    force dma.leaf_out_last = 0;
                end
            endcase
            wait (error || done); tick();
            if (!error || code !== (mode == 2 ? 6 : 8) ||
                dma.gate_rst_n || dma.leaf_rst_n || req)
                $fatal(1, "mode %0d wrong terminal state code %0d", mode, code);
            if (mode == 1 && dma.in_atom_q !== 9) $fatal(1, "early timeout");
            release dma.case_in_ready;
            release dma.case_in_valid;
            release dma.leaf_out_valid;
            release dma.leaf_out_last;
        end
        $display("PASS pool progress and registered transfers");
        $finish;
    end
endmodule
