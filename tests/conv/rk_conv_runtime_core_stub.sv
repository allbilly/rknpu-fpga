// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// TEST-ONLY stub for the FP16 runtime core.
//
// The Stage 3b page test targets the INT8 family. Keeping the real FP16 CMAC
// array in the simulation makes Icarus/Verilator compile and run the huge
// idle FP16 datapath for every cycle. This stub has the identical port list and
// parameters so the page elaborates unchanged, but the FP16 path is inactive.
// The FP16 page path is covered separately by tb_page_axi_contract with the
// real core and by the post-build six-op hardware regression. This module is
// never part of the synthesis source list.
module rk_conv_runtime_core #(
    parameter int unsigned ATOMIC_C = 16,
    parameter int unsigned ATOMIC_K = 16
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        cmd_valid,
    output logic        cmd_ready,
    input  logic [63:0] cmd_data,
    input  logic        cmd_last,
    output logic        busy,
    output logic        acknowledged,
    output logic        frame_done,
    output logic        done,
    output logic        error,
    output logic [7:0]  error_code,
    output logic        mem_req_valid,
    input  logic        mem_req_ready,
    output logic        mem_req_write,
    output logic [31:0] mem_req_addr,
    output logic [15:0] mem_req_wdata,
    input  logic        mem_rsp_valid,
    output logic        mem_rsp_ready,
    input  logic [15:0] mem_rsp_rdata,
    input  logic        mem_rsp_error,
    output logic [31:0] config_input_base,
    output logic [31:0] config_weight_base,
    output logic [31:0] config_output_base,
    output logic [31:0] input_bytes,
    output logic [31:0] weight_bytes,
    output logic [31:0] output_bytes,
    output logic [8:0]  obs_total_atoms,
    output logic [7:0]  obs_taps,
    output logic        obs_output_fp16
);
    // Accept and discard FP16 command words; the page drives no INT8 stream
    // here because cmd_valid is gated by the selected family.
    assign cmd_ready = rst_n;
    assign busy = 1'b0;
    assign acknowledged = 1'b0;
    assign frame_done = 1'b0;
    assign done = 1'b0;
    assign error = 1'b0;
    assign error_code = 8'd0;
    assign mem_req_valid = 1'b0;
    assign mem_req_write = 1'b0;
    assign mem_req_addr = 32'd0;
    assign mem_req_wdata = 16'd0;
    assign mem_rsp_ready = 1'b1;
    assign config_input_base = 32'd0;
    assign config_weight_base = 32'd0;
    assign config_output_base = 32'd0;
    assign input_bytes = 32'd0;
    assign weight_bytes = 32'd0;
    assign output_bytes = 32'd0;
    assign obs_total_atoms = 9'd0;
    assign obs_taps = 8'd0;
    assign obs_output_fp16 = 1'b1;

    // Keep unused inputs referenced so lint does not flag intentional ties.
    wire unused = cmd_valid | cmd_last | mem_req_ready | mem_rsp_valid |
                  mem_rsp_error | (|cmd_data) | (|mem_rsp_rdata);
endmodule
