// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Vector-driven C x K INT8 array test.
//
// The runner places count.mem, data.mem, weight.mem, tag.mem and expected.mem
// in the working directory.  count.mem holds the frame count; expected.mem is
// a flat frame-major list of K signed 32-bit dot products.
module tb_cmac_int8_array;
    parameter int unsigned C = 32;
    parameter int unsigned K = 8;
    parameter int unsigned TAG_WIDTH = 35;
    localparam int unsigned MAX_FRAMES = 8192;

    logic clk;
    logic rst_n;
    logic in_valid;
    wire in_ready;
    logic [C*8-1:0] in_data;
    logic [K*C*8-1:0] in_weight;
    logic [C-1:0] in_data_mask;
    logic [K*C-1:0] in_weight_mask;
    logic [TAG_WIDTH-1:0] in_tag;
    logic out_valid;
    logic out_ready;
    wire [K*32-1:0] out_values;
    wire [TAG_WIDTH-1:0] out_tag;
    wire error;

    logic [C*8-1:0] data_mem [0:MAX_FRAMES-1];
    logic [K*C*8-1:0] weight_mem [0:MAX_FRAMES-1];
    logic [C-1:0] data_mask_mem [0:MAX_FRAMES-1];
    logic [K*C-1:0] weight_mask_mem [0:MAX_FRAMES-1];
    logic [TAG_WIDTH-1:0] tag_mem [0:MAX_FRAMES-1];
    logic signed [31:0] expected_mem [0:MAX_FRAMES*K-1];
    logic [31:0] count_mem [0:0];
    logic [31:0] held_mem [0:K-1];

    integer f, k, errors, checks, holds, n_frames, hold_cycles;

    rk_cmac_int8_array #(
        .ATOMIC_C(C),
        .ATOMIC_K(K),
        .TAG_WIDTH(TAG_WIDTH)
    ) dut(
        .clk(clk),
        .rst_n(rst_n),
        .in_valid(in_valid),
        .in_ready(in_ready),
        .in_data(in_data),
        .in_weight(in_weight),
        .in_data_mask(in_data_mask),
        .in_weight_mask(in_weight_mask),
        .in_tag(in_tag),
        .out_valid(out_valid),
        .out_ready(out_ready),
        .out_values(out_values),
        .out_tag(out_tag),
        .error(error)
    );

    always #5 clk = ~clk;

    initial begin
        clk = 1'b0;
        rst_n = 1'b0;
        in_valid = 1'b0;
        out_ready = 1'b0;
        in_data = '0;
        in_weight = '0;
        in_data_mask = '1;
        in_weight_mask = '1;
        in_tag = '0;
        errors = 0;
        checks = 0;
        holds = 0;

        $readmemh("count.mem", count_mem);
        $readmemh("data.mem", data_mem);
        $readmemh("weight.mem", weight_mem);
        $readmemh("data_mask.mem", data_mask_mem);
        $readmemh("weight_mask.mem", weight_mask_mem);
        $readmemh("tag.mem", tag_mem);
        $readmemh("expected.mem", expected_mem);
        n_frames = count_mem[0];

        if (n_frames < 1 || n_frames > MAX_FRAMES) begin
            $display("FAIL INT8 array frame count %0d outside 1..%0d", n_frames, MAX_FRAMES);
            $finish;
        end

        repeat (5) @(posedge clk);
        rst_n = 1'b1;
        @(posedge clk);
        if (error !== 1'b0) begin
            errors = errors + 1;
            $display("FAIL error asserted after reset");
        end

        for (f = 0; f < n_frames; f = f + 1) begin
            @(negedge clk);
            in_valid = 1'b1;
            in_data = data_mem[f];
            in_weight = weight_mem[f];
            in_data_mask = data_mask_mem[f];
            in_weight_mask = weight_mask_mem[f];
            in_tag = tag_mem[f];
            out_ready = 1'b0;

            while (!in_ready) @(negedge clk);
            @(posedge clk);
            @(negedge clk);
            in_valid = 1'b0;

            while (!out_valid) @(negedge clk);

            if (out_tag !== tag_mem[f]) begin
                errors = errors + 1;
                $display("FAIL frame %0d tag got=%0h expected=%0h", f, out_tag, tag_mem[f]);
            end
            for (k = 0; k < K; k = k + 1) begin
                checks = checks + 1;
                held_mem[k] = out_values[k*32 +: 32];
                if ($signed(out_values[k*32 +: 32]) !== expected_mem[f*K + k]) begin
                    errors = errors + 1;
                    if (errors <= 10)
                        $display("FAIL frame %0d kernel %0d got=%0d expected=%0d",
                                 f, k, $signed(out_values[k*32 +: 32]), expected_mem[f*K + k]);
                end
            end

            // Hold the result for a deterministic number of cycles and verify
            // both the valid level and every output bit stay stable.
            hold_cycles = f % 4;
            repeat (hold_cycles) begin
                @(posedge clk);
                holds = holds + 1;
                if (!out_valid) begin
                    errors = errors + 1;
                    $display("FAIL frame %0d output dropped during hold", f);
                end
                for (k = 0; k < K; k = k + 1)
                    if (out_values[k*32 +: 32] !== held_mem[k]) begin
                        errors = errors + 1;
                        $display("FAIL frame %0d kernel %0d changed during hold", f, k);
                    end
            end

            @(negedge clk);
            out_ready = 1'b1;
            @(posedge clk);
            @(negedge clk);
            out_ready = 1'b0;
            if (out_valid) begin
                errors = errors + 1;
                $display("FAIL frame %0d output did not retire", f);
            end
            if (error !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL frame %0d error asserted", f);
            end
        end

        // Queue +1 per lane, offer -1 under backpressure, then retire and
        // replace on the same edge. Distinct tags catch stale metadata.
        @(negedge clk);
        in_valid = 1'b1;
        in_data = {C{8'h01}};
        in_weight = {K*C{8'h01}};
        in_data_mask = '1;
        in_weight_mask = '1;
        in_tag = '0;
        @(posedge clk);
        if (in_ready !== 1'b1) $fatal(1, "empty array refused input");
        @(negedge clk);
        in_data = {C{8'hff}};
        in_tag = '1;
        @(posedge clk);
        if (in_ready !== 1'b0 || out_valid !== 1'b1 || out_tag !== '0 ||
            out_values !== {K{C}})
            $fatal(1, "stalled array accepted input or changed output");
        @(negedge clk);
        out_ready = 1'b1;
        @(posedge clk);
        if (in_ready !== 1'b1 || out_valid !== 1'b1 || out_tag !== '0 ||
            out_values !== {K{C}})
            $fatal(1, "simultaneous retirement and acceptance failed");
        @(negedge clk);
        in_valid = 1'b0;
        @(posedge clk);
        if (out_valid !== 1'b1 || out_tag !== '1 ||
            out_values !== {K{(-$signed(C))}} || error !== 1'b0)
            $fatal(1, "replacement frame missing or corrupt");
        @(negedge clk);
        out_ready = 1'b0;
        if (out_valid !== 1'b0) $fatal(1, "replacement failed to retire");

        // Reset must drop a pending result.  Present one frame and do not
        // consume it, then assert reset.
        @(negedge clk);
        in_valid = 1'b1;
        in_data = data_mem[0];
        in_weight = weight_mem[0];
        in_data_mask = data_mask_mem[0];
        in_weight_mask = weight_mask_mem[0];
        in_tag = tag_mem[0];
        out_ready = 1'b0;
        while (!in_ready) @(negedge clk);
        @(posedge clk);
        @(negedge clk);
        in_valid = 1'b0;
        while (!out_valid) @(negedge clk);
        rst_n = 1'b0;
        @(negedge clk);
        if (out_valid) begin
            errors = errors + 1;
            $display("FAIL reset did not drop pending output");
        end
        if (error !== 1'b0) begin
            errors = errors + 1;
            $display("FAIL error asserted after reset drop");
        end
        rst_n = 1'b1;
        repeat (3) @(posedge clk);

        if (errors == 0)
            $display("PASS INT8 array C=%0d K=%0d frames=%0d outputs=%0d holds=%0d reset_drops=1",
                     C, K, n_frames, checks, holds);
        else
            $display("FAIL INT8 array errors=%0d checks=%0d", errors, checks);
        $finish;
    end
endmodule
