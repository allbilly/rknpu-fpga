// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Exhaustive signed 8x8 product test for one INT8 cell lane, plus two
// constant-mask instances.  Clocked so the same bench runs under both
// simulators without time-delay loop optimizations.
module tb_cmac_int8_cell;
    localparam int unsigned C = 1;

    logic clk;
    wire [C*8-1:0] data;
    wire [C*8-1:0] weight;
    wire signed [31:0] result;
    wire signed [31:0] data_masked_result;
    wire signed [31:0] weight_masked_result;

    rk_cmac_int8_cell #(.ATOMIC_C(C)) dut(
        .data(data),
        .weight(weight),
        .data_mask(1'b1),
        .weight_mask(1'b1),
        .result(result)
    );

    // A masked lane must contribute zero even for (-128)*(-128).
    rk_cmac_int8_cell #(.ATOMIC_C(C)) data_mask_check(
        .data(8'h80),
        .weight(8'h80),
        .data_mask(1'b0),
        .weight_mask(1'b1),
        .result(data_masked_result)
    );

    rk_cmac_int8_cell #(.ATOMIC_C(C)) weight_mask_check(
        .data(8'h80),
        .weight(8'h80),
        .data_mask(1'b1),
        .weight_mask(1'b0),
        .result(weight_masked_result)
    );

    integer a, b, errors, checks, state;

    always #5 clk = ~clk;

    assign data = a[7:0];
    assign weight = b[7:0];

    initial begin
        clk = 1'b0;
        a = 0;
        b = 0;
        errors = 0;
        checks = 0;
        state = 0;
    end

    always @(posedge clk) begin
        case (state)
            0: begin
                a <= -128;
                b <= -128;
                errors <= 0;
                checks <= 0;
                state <= 1;
            end
            1: begin
                if (result !== a * b) begin
                    errors <= errors + 1;
                    if (errors <= 10)
                        $display("FAIL product a=%0d b=%0d got=%0d expected=%0d",
                                 a, b, result, a * b);
                end
                checks <= checks + 1;
                if (b == 127) begin
                    b <= -128;
                    a <= a + 1;
                end else begin
                    b <= b + 1;
                end
                if (a == 127 && b == 127)
                    state <= 2;
            end
            2: begin
                checks <= checks + 2;
                if (data_masked_result !== 32'sd0) begin
                    errors <= errors + 1;
                    $display("FAIL data mask got=%0d expected=0", data_masked_result);
                end
                if (weight_masked_result !== 32'sd0) begin
                    errors <= errors + 1;
                    $display("FAIL weight mask got=%0d expected=0", weight_masked_result);
                end
                state <= 3;
            end
            default: begin
                if (errors == 0)
                    $display("PASS INT8 cell products=65536 masks=2 checks=%0d", checks);
                else
                    $display("FAIL INT8 cell errors=%0d checks=%0d", errors, checks);
                $finish;
            end
        endcase
    end
endmodule
