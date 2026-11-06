// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Out-of-context synthesis wrapper for the C32 x K8 INT8 array.  All inputs
// are registered so a 50 MHz clock constraint measures the array's
// combinational dot-product path rather than an unconstrained port path.
// This is an internal area/timing experiment, not a board top and not a
// bitstream-producing design.
module int8_array_area_top (
    input  wire clk,
    input  wire rst_n,
    input  wire in_valid,
    input  wire [255:0] in_data,
    input  wire [2047:0] in_weight,
    input  wire [31:0] in_data_mask,
    input  wire [255:0] in_weight_mask,
    input  wire [34:0] in_tag,
    input  wire out_ready,
    output wire out_valid,
    output wire [255:0] out_values,
    output wire [34:0] out_tag,
    output wire error
);
    logic q_in_valid;
    logic [255:0] q_in_data;
    logic [2047:0] q_in_weight;
    logic [31:0] q_in_data_mask;
    logic [255:0] q_in_weight_mask;
    logic [34:0] q_in_tag;
    logic q_out_ready;

    always_ff @(posedge clk) begin
        q_in_valid <= in_valid;
        q_in_data <= in_data;
        q_in_weight <= in_weight;
        q_in_data_mask <= in_data_mask;
        q_in_weight_mask <= in_weight_mask;
        q_in_tag <= in_tag;
        q_out_ready <= out_ready;
    end

    rk_cmac_int8_array #(
        .ATOMIC_C(32),
        .ATOMIC_K(8),
        .TAG_WIDTH(35)
    ) dut(
        .clk(clk),
        .rst_n(rst_n),
        .in_valid(q_in_valid),
        .in_ready(),
        .in_data(q_in_data),
        .in_weight(q_in_weight),
        .in_data_mask(q_in_data_mask),
        .in_weight_mask(q_in_weight_mask),
        .in_tag(q_in_tag),
        .out_valid(out_valid),
        .out_ready(q_out_ready),
        .out_values(out_values),
        .out_tag(out_tag),
        .error(error)
    );
endmodule
