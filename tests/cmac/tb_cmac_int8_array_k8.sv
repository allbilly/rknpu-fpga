// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Fixed C32/K8 elaboration of the parameterized INT8 array bench.
module tb_cmac_int8_array_k8;
    tb_cmac_int8_array #(.C(32), .K(8), .TAG_WIDTH(35)) inner();
endmodule
