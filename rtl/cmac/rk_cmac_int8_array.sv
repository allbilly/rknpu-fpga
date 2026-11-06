// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Standalone C32 x K8 INT8 arithmetic array: 256 parallel signed MACs and
// K signed 32-bit dot-product outputs per accepted frame.
//
// This is an arithmetic leaf, not a host execution interface.  The production
// RK3588 INT8 geometry is C32 x K32 (32 kernels per group); this K8 array is
// an explicitly reduced four-frame profile.  It must not be exposed through a
// host register.  Real command decoding, operand packing, CACC accumulation,
// DPU conversion and memory movement remain outside this module.
module rk_cmac_int8_array #(
    parameter int unsigned ATOMIC_C = 32,
    parameter int unsigned ATOMIC_K = 8,
    parameter int unsigned TAG_WIDTH = 35
) (
    input  wire clk,
    input  wire rst_n,
    input  wire in_valid,
    output wire in_ready,
    input  wire [ATOMIC_C*8-1:0] in_data,
    input  wire [ATOMIC_K*ATOMIC_C*8-1:0] in_weight,
    input  wire [ATOMIC_C-1:0] in_data_mask,
    input  wire [ATOMIC_K*ATOMIC_C-1:0] in_weight_mask,
    input  wire [TAG_WIDTH-1:0] in_tag,
    output logic out_valid,
    input  wire out_ready,
    output logic [ATOMIC_K*32-1:0] out_values,
    output logic [TAG_WIDTH-1:0] out_tag,
    output logic error
);
    wire [ATOMIC_K*32-1:0] values;
    logic configured, legal;

    initial if (ATOMIC_K == 0 || ATOMIC_C == 0 || TAG_WIDTH == 0)
        $fatal(1, "invalid INT8 CMAC dimensions");

    for (genvar k = 0; k < ATOMIC_K; k = k + 1) begin: kernels
        rk_cmac_int8_cell #(.ATOMIC_C(ATOMIC_C)) cell_core(
            .data(in_data),
            .weight(in_weight[k*ATOMIC_C*8 +: ATOMIC_C*8]),
            .data_mask(in_data_mask),
            .weight_mask(in_weight_mask[k*ATOMIC_C +: ATOMIC_C]),
            .result(values[k*32 +: 32])
        );
    end

    assign in_ready = rst_n && configured && !error && (!out_valid || out_ready);

    always_comb begin
        legal = 1'b1;
`ifndef SYNTHESIS
        if ((^{in_data, in_weight, in_data_mask, in_weight_mask, in_tag}) === 1'bx)
            legal = 1'b0;
`endif
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            configured <= 1'b0;
            out_valid <= 1'b0;
            out_values <= '0;
            out_tag <= '0;
            error <= 1'b0;
        end else begin
            configured <= 1'b1;
            if (out_valid && out_ready)
                out_valid <= 1'b0;
            if (in_valid && in_ready) begin
                if (!legal) begin
                    error <= 1'b1;
                    out_valid <= 1'b0;
                end else begin
                    out_values <= values;
                    out_tag <= in_tag;
                    out_valid <= 1'b1;
                end
            end
        end
    end
endmodule
