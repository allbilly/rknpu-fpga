// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Strict 70-QWORD decoder for the two READY INT8 conv-simple captures.
//
// It validates the captured canonical (target, offset) sequence word by word,
// the 69-word task boundary plus the zero padding QWORD, the two supported
// shape signatures, and the fixed INT8 CVT/BS fields. It decodes addresses and
// geometry for the integer engine; it does not execute the convolution.
//
// Error codes: 1 tag/framing, 2 unsupported shape or field, 3 length/cmd_last,
// 4 nonzero padding.
module rk_conv_int8_decode (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        cmd_valid,
    output logic        cmd_ready,
    input  logic [63:0] cmd_data,
    input  logic        cmd_last,
    output logic        config_valid,
    input  logic        config_ready,
    output logic        error,
    output logic [7:0]  error_code,
    output logic        cfg_depthwise,
    output logic [5:0]  cfg_in_h,
    output logic [5:0]  cfg_in_w,
    output logic [6:0]  cfg_in_c,
    output logic [5:0]  cfg_out_h,
    output logic [5:0]  cfg_out_w,
    output logic [6:0]  cfg_out_c,
    output logic [2:0]  cfg_kernel,
    output logic [6:0]  cfg_groups,
    output logic [31:0] cfg_input_base,
    output logic [31:0] cfg_weight_base,
    output logic [31:0] cfg_bias_base,
    output logic [31:0] cfg_output_base,
    output logic [31:0] cfg_out_cvt_offset,
    output logic [31:0] cfg_out_cvt_scale,
    output logic [31:0] cfg_out_cvt_shift,
    output logic [31:0] cfg_bs_cfg,
    output logic [31:0] cfg_bs_ow_cfg,
    output logic [31:0] cfg_surface_add,
    output logic [31:0] cfg_dst_stride,
    output logic [31:0] cfg_rdma_feature_mode,
    output logic [7:0]  cfg_pc_op_enable
);
    // Captured canonical sequence shared by both READY cases. Every entry is
    // {target[15:0], offset[15:0]} taken from the raw command BO.
    function automatic logic [31:0] seq_tag(input logic [6:0] idx);
        begin
            case (idx)
            7'd0: seq_tag = 32'h1001_4004;
            7'd1: seq_tag = 32'h2001_5004;
            7'd2: seq_tag = 32'h0201_100c;
            7'd3: seq_tag = 32'h0201_1010;
            7'd4: seq_tag = 32'h0201_1014;
            7'd5: seq_tag = 32'h0201_1020;
            7'd6: seq_tag = 32'h0201_1024;
            7'd7: seq_tag = 32'h0201_1028;
            7'd8: seq_tag = 32'h0201_102c;
            7'd9: seq_tag = 32'h0201_1030;
            7'd10: seq_tag = 32'h0201_1034;
            7'd11: seq_tag = 32'h0201_1038;
            7'd12: seq_tag = 32'h0201_1040;
            7'd13: seq_tag = 32'h0201_1044;
            7'd14: seq_tag = 32'h0201_104c;
            7'd15: seq_tag = 32'h0201_1050;
            7'd16: seq_tag = 32'h0201_1054;
            7'd17: seq_tag = 32'h0201_1058;
            7'd18: seq_tag = 32'h0201_105c;
            7'd19: seq_tag = 32'h0201_1068;
            7'd20: seq_tag = 32'h0201_1070;
            7'd21: seq_tag = 32'h0201_1078;
            7'd22: seq_tag = 32'h0201_107c;
            7'd23: seq_tag = 32'h0201_1080;
            7'd24: seq_tag = 32'h0201_1084;
            7'd25: seq_tag = 32'h0201_1088;
            7'd26: seq_tag = 32'h0201_1110;
            7'd27: seq_tag = 32'h0201_1180;
            7'd28: seq_tag = 32'h0201_1184;
            7'd29: seq_tag = 32'h0801_3010;
            7'd30: seq_tag = 32'h0801_3014;
            7'd31: seq_tag = 32'h0801_3018;
            7'd32: seq_tag = 32'h0801_301c;
            7'd33: seq_tag = 32'h0801_3030;
            7'd34: seq_tag = 32'h1001_400c;
            7'd35: seq_tag = 32'h1001_4010;
            7'd36: seq_tag = 32'h1001_4020;
            7'd37: seq_tag = 32'h1001_4024;
            7'd38: seq_tag = 32'h1001_4030;
            7'd39: seq_tag = 32'h1001_4034;
            7'd40: seq_tag = 32'h1001_4038;
            7'd41: seq_tag = 32'h1001_403c;
            7'd42: seq_tag = 32'h1001_4040;
            7'd43: seq_tag = 32'h1001_4044;
            7'd44: seq_tag = 32'h1001_4048;
            7'd45: seq_tag = 32'h1001_404c;
            7'd46: seq_tag = 32'h1001_4050;
            7'd47: seq_tag = 32'h1001_4054;
            7'd48: seq_tag = 32'h1001_4058;
            7'd49: seq_tag = 32'h1001_405c;
            7'd50: seq_tag = 32'h1001_4060;
            7'd51: seq_tag = 32'h1001_4070;
            7'd52: seq_tag = 32'h1001_4078;
            7'd53: seq_tag = 32'h1001_4080;
            7'd54: seq_tag = 32'h1001_4084;
            7'd55: seq_tag = 32'h1001_4088;
            7'd56: seq_tag = 32'h1001_40c0;
            7'd57: seq_tag = 32'h2001_500c;
            7'd58: seq_tag = 32'h2001_5010;
            7'd59: seq_tag = 32'h2001_5014;
            7'd60: seq_tag = 32'h2001_501c;
            7'd61: seq_tag = 32'h2001_5020;
            7'd62: seq_tag = 32'h2001_5034;
            7'd63: seq_tag = 32'h2001_5044;
            7'd64: seq_tag = 32'h2001_5068;
            7'd65: seq_tag = 32'h0101_0010;
            7'd66: seq_tag = 32'h0101_0014;
            7'd67: seq_tag = 32'h0041_0000;
            7'd68: seq_tag = 32'h0081_0008;
            7'd69: seq_tag = 32'h0000_0000;
                default: seq_tag = 32'h0000_0000;
            endcase
        end
    endfunction


    logic [63:0] words [0:69];
    logic [6:0]  count;
    logic        pending;

    assign cmd_ready = rst_n && !error && !config_valid && !pending;

    // Combinational decode of the complete captured stream.
    logic        dec_error;
    logic [7:0]  dec_code;
    logic        dec_valid;
    logic        dec_depthwise;
    logic [5:0]  dec_in_h, dec_in_w;
    logic [6:0]  dec_in_c;
    logic [5:0]  dec_out_h, dec_out_w;
    logic [6:0]  dec_out_c;
    logic [2:0]  dec_kernel;
    logic [6:0]  dec_groups;
    logic [31:0] dec_input_base, dec_weight_base, dec_bias_base, dec_output_base;
    logic [31:0] dec_cvt_offset, dec_cvt_scale, dec_cvt_shift;
    logic [31:0] dec_bs_cfg, dec_bs_ow, dec_surface_add, dec_dst_stride;
    logic [31:0] dec_rdma_mode;
    logic [7:0]  dec_pc_op;

    always_comb begin
        dec_error = 1'b0; dec_code = 8'd0; dec_valid = 1'b0;
        dec_depthwise = 1'b0;
        dec_in_h = 6'd0; dec_in_w = 6'd0; dec_in_c = 7'd0;
        dec_out_h = 6'd0; dec_out_w = 6'd0; dec_out_c = 7'd0;
        dec_kernel = 3'd0; dec_groups = 7'd0;
        dec_input_base = 32'd0; dec_weight_base = 32'd0;
        dec_bias_base = 32'd0; dec_output_base = 32'd0;
        dec_cvt_offset = 32'd0; dec_cvt_scale = 32'd0; dec_cvt_shift = 32'd0;
        dec_bs_cfg = 32'd0; dec_bs_ow = 32'd0; dec_surface_add = 32'd0;
        dec_dst_stride = 32'd0; dec_rdma_mode = 32'd0; dec_pc_op = 8'd0;
        if (words[69] != 64'd0) begin
            dec_error = 1'b1; dec_code = 8'd4;
        end else if (words[53][47:16] != 32'hffff_ff80 ||
                     words[54][47:16] != 32'h0000_4041 ||
                     words[55][47:16] != 32'h0000_0016 ||
                     words[42][47:16] != 32'h0002_0150 ||
                     words[60][47:16] != 32'h0000_0002 ||
                     words[68][47:16] != 32'h0000_001d) begin
            dec_error = 1'b1; dec_code = 8'd2;
        end else if (words[2][47:16] == 32'd0 &&
                     words[11][47:16] == 32'h0505_0020 &&
                     words[30][47:16] == 32'h0003_0003 &&
                     words[41][47:16] == 32'h001f_001f &&
                     words[38][47:16] == 32'd3 && words[39][47:16] == 32'd3 &&
                     words[37][47:16] == 32'h0000_0100 &&
                     words[46][47:16] == 32'h0000_0124 &&
                     words[56][47:16] == 32'h0000_0200 &&
                     words[63][47:16] == 32'h0000_7810) begin
            dec_valid = 1'b1;
            dec_in_h = 6'd8; dec_in_w = 6'd8; dec_in_c = 7'd8;
            dec_out_h = 6'd4; dec_out_w = 6'd4; dec_out_c = 7'd32;
            dec_kernel = 3'd5; dec_groups = 7'd1;
        end else if (words[2][47:16] == 32'd3 &&
                     words[11][47:16] == 32'h0303_0001 &&
                     words[30][47:16] == 32'h0005_0005 &&
                     words[41][47:16] == 32'h003f_003f &&
                     words[38][47:16] == 32'd5 && words[39][47:16] == 32'd5 &&
                     words[37][47:16] == 32'h0000_0240 &&
                     words[46][47:16] == 32'h0000_036c &&
                     words[56][47:16] == 32'h0000_0900 &&
                     words[63][47:16] == 32'h0000_7816) begin
            dec_valid = 1'b1; dec_depthwise = 1'b1;
            dec_in_h = 6'd8; dec_in_w = 6'd8; dec_in_c = 7'd64;
            dec_out_h = 6'd6; dec_out_w = 6'd6; dec_out_c = 7'd64;
            dec_kernel = 3'd3; dec_groups = 7'd64;
        end else begin
            dec_error = 1'b1; dec_code = 8'd2;
        end
        dec_input_base  = words[20][47:16];
        dec_weight_base = words[26][47:16];
        dec_output_base = words[36][47:16];
        dec_bias_base   = words[61][47:16];
        dec_cvt_offset  = words[53][47:16];
        dec_cvt_scale   = words[54][47:16];
        dec_cvt_shift   = words[55][47:16];
        dec_bs_cfg      = words[42][47:16];
        dec_bs_ow       = words[46][47:16];
        dec_surface_add = words[56][47:16];
        dec_dst_stride  = words[37][47:16];
        dec_rdma_mode   = words[63][47:16];
        dec_pc_op       = words[68][23:16];
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 7'd0; pending <= 1'b0;
            config_valid <= 1'b0; error <= 1'b0; error_code <= 8'd0;
            cfg_depthwise <= 1'b0;
            cfg_in_h <= 6'd0; cfg_in_w <= 6'd0; cfg_in_c <= 7'd0;
            cfg_out_h <= 6'd0; cfg_out_w <= 6'd0; cfg_out_c <= 7'd0;
            cfg_kernel <= 3'd0; cfg_groups <= 7'd0;
            cfg_input_base <= 32'd0; cfg_weight_base <= 32'd0;
            cfg_bias_base <= 32'd0; cfg_output_base <= 32'd0;
            cfg_out_cvt_offset <= 32'd0; cfg_out_cvt_scale <= 32'd0;
            cfg_out_cvt_shift <= 32'd0; cfg_bs_cfg <= 32'd0;
            cfg_bs_ow_cfg <= 32'd0; cfg_surface_add <= 32'd0;
            cfg_dst_stride <= 32'd0; cfg_rdma_feature_mode <= 32'd0;
            cfg_pc_op_enable <= 8'd0;
        end else begin
            if (config_valid && config_ready) begin
                config_valid <= 1'b0;
                count <= 7'd0;
            end
            if (pending) begin
                pending <= 1'b0;
                if (dec_error) begin
                    error <= 1'b1; error_code <= dec_code;
                end else if (dec_valid) begin
                    cfg_depthwise <= dec_depthwise;
                    cfg_in_h <= dec_in_h; cfg_in_w <= dec_in_w; cfg_in_c <= dec_in_c;
                    cfg_out_h <= dec_out_h; cfg_out_w <= dec_out_w;
                    cfg_out_c <= dec_out_c;
                    cfg_kernel <= dec_kernel; cfg_groups <= dec_groups;
                    cfg_input_base <= dec_input_base;
                    cfg_weight_base <= dec_weight_base;
                    cfg_bias_base <= dec_bias_base;
                    cfg_output_base <= dec_output_base;
                    cfg_out_cvt_offset <= dec_cvt_offset;
                    cfg_out_cvt_scale <= dec_cvt_scale;
                    cfg_out_cvt_shift <= dec_cvt_shift;
                    cfg_bs_cfg <= dec_bs_cfg;
                    cfg_bs_ow_cfg <= dec_bs_ow;
                    cfg_surface_add <= dec_surface_add;
                    cfg_dst_stride <= dec_dst_stride;
                    cfg_rdma_feature_mode <= dec_rdma_mode;
                    cfg_pc_op_enable <= dec_pc_op;
                    config_valid <= 1'b1;
                end else begin
                    error <= 1'b1; error_code <= 8'd2;
                end
            end
            if (cmd_valid && cmd_ready) begin
                words[count] <= cmd_data;
                if ({cmd_data[63:48], cmd_data[15:0]} != seq_tag(count)) begin
                    error <= 1'b1; error_code <= 8'd1;
                end else if (count == 7'd69) begin
                    if (!cmd_last) begin
                        error <= 1'b1; error_code <= 8'd3;
                    end else begin
                        pending <= 1'b1;
                    end
                end else if (cmd_last) begin
                    error <= 1'b1; error_code <= 8'd3;
                end else begin
                    count <= count + 7'd1;
                end
            end
        end
    end
endmodule
