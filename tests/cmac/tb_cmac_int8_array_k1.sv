// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Fixed C32/K1 elaboration used to exercise the K parameter.
module tb_cmac_int8_array_k1;
    tb_cmac_int8_array #(.C(32), .K(1), .TAG_WIDTH(35)) inner();
endmodule
