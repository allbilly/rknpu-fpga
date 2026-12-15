// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Exact captured INT8 C16 3x3/stride-3 Q16 average profile
// (int8_avg_q16_k3x3_valid_c16_h3w3).
(* keep_hierarchy = "yes", dont_touch = "true" *)
module rk_ppu_pool_avg_q16_i8_c16_k3x3 (
    input  logic         clk,
    input  logic         rst_n,
    input  logic         in_valid,
    output logic         in_ready,
    input  logic [127:0] in_atom,
    output logic         out_valid,
    input  logic         out_ready,
    output logic [127:0] out_atom,
    output logic         out_last
);
    rk_ppu_pool_i8_avg #(.KH(3), .KW(3)) core (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_ready(in_ready), .in_atom(in_atom),
        .out_valid(out_valid), .out_ready(out_ready),
        .out_atom(out_atom), .out_last(out_last));
endmodule
