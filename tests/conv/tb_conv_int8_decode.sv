// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
module tb_conv_int8_decode;
    logic clk = 1'b0;
    always #5 clk = ~clk;
    logic rst_n = 1'b0, cmd_valid = 1'b0, cmd_last = 1'b0;
    logic [63:0] cmd_data = 1'b0;
    wire cmd_ready, config_valid, error;
    wire [7:0] error_code;
    logic config_ready = 1'b0;
    wire cfg_depthwise;
    wire [5:0] cfg_in_h, cfg_in_w, cfg_out_h, cfg_out_w;
    wire [6:0] cfg_in_c, cfg_out_c, cfg_groups;
    wire [2:0] cfg_kernel;
    wire [31:0] cfg_input_base, cfg_weight_base, cfg_bias_base, cfg_output_base;
    wire [31:0] cfg_out_cvt_offset, cfg_out_cvt_scale, cfg_out_cvt_shift;
    wire [31:0] cfg_bs_cfg, cfg_bs_ow_cfg, cfg_surface_add, cfg_dst_stride;
    wire [31:0] cfg_rdma_feature_mode;
    wire [7:0] cfg_pc_op_enable;
    integer checks = 0;
    logic [63:0] cmds [0:69];
    string file_a, file_b;

    rk_conv_int8_decode dut (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
        .cmd_data(cmd_data), .cmd_last(cmd_last),
        .config_valid(config_valid), .config_ready(config_ready),
        .error(error), .error_code(error_code),
        .cfg_depthwise(cfg_depthwise),
        .cfg_in_h(cfg_in_h), .cfg_in_w(cfg_in_w), .cfg_in_c(cfg_in_c),
        .cfg_out_h(cfg_out_h), .cfg_out_w(cfg_out_w), .cfg_out_c(cfg_out_c),
        .cfg_kernel(cfg_kernel), .cfg_groups(cfg_groups),
        .cfg_input_base(cfg_input_base), .cfg_weight_base(cfg_weight_base),
        .cfg_bias_base(cfg_bias_base), .cfg_output_base(cfg_output_base),
        .cfg_out_cvt_offset(cfg_out_cvt_offset),
        .cfg_out_cvt_scale(cfg_out_cvt_scale),
        .cfg_out_cvt_shift(cfg_out_cvt_shift),
        .cfg_bs_cfg(cfg_bs_cfg), .cfg_bs_ow_cfg(cfg_bs_ow_cfg),
        .cfg_surface_add(cfg_surface_add), .cfg_dst_stride(cfg_dst_stride),
        .cfg_rdma_feature_mode(cfg_rdma_feature_mode),
        .cfg_pc_op_enable(cfg_pc_op_enable)
    );

    task automatic ck(input logic condition, input string what);
        begin
            checks = checks + 1;
            if (condition !== 1'b1)
                $fatal(1, "FAIL_CONV_INT8_DECODE %s checks=%0d", what, checks);
        end
    endtask

    task automatic reset_dut;
        begin
            @(negedge clk);
            rst_n = 1'b0; cmd_valid = 1'b0; cmd_last = 1'b0;
            cmd_data = 64'd0; config_ready = 1'b0;
            repeat (2) @(posedge clk);
            #1;
            @(negedge clk);
            rst_n = 1'b1;
            @(posedge clk);
            #1;
        end
    endtask

    task automatic send(input logic [63:0] data, input logic last);
        integer timeout;
        begin
            @(negedge clk);
            cmd_data = data; cmd_valid = 1'b1; cmd_last = last;
            timeout = 0;
            while (!cmd_ready && timeout < 100) begin
                @(negedge clk);
                timeout = timeout + 1;
            end
            ck(cmd_ready, "cmd_ready");
            @(posedge clk);
            #1;
            @(negedge clk);
            cmd_valid = 1'b0; cmd_last = 1'b0;
        end
    endtask

    task automatic wait_result(output logic ok);
        integer timeout;
        begin
            timeout = 0;
            while (!config_valid && !error && timeout < 100) begin
                @(posedge clk);
                #1;
                timeout = timeout + 1;
            end
            ok = config_valid || error;
            ck(ok, "result appeared");
        end
    endtask

    task automatic clear_config;
        begin
            @(negedge clk);
            config_ready = 1'b1;
            @(posedge clk);
            #1;
            @(negedge clk);
            config_ready = 1'b0;
        end
    endtask

    task automatic run_ok(input string file, input logic depth,
                         input logic [6:0] in_c, out_c, groups,
                         input logic [5:0] out_h, out_w,
                         input logic [2:0] kernel,
                         input logic [31:0] bs_ow, surface, stride, rdma_mode);
        integer i;
        logic ok;
        begin
            $readmemh(file, cmds);
            reset_dut();
            for (i = 0; i < 70; i = i + 1)
                send(cmds[i], i == 69);
            wait_result(ok);
            ck(!error && config_valid, "valid shape");
            ck(cfg_depthwise === depth, "depthwise");
            ck(cfg_in_h == 6'd8 && cfg_in_w == 6'd8, "input H/W");
            ck(cfg_in_c == in_c, "input C");
            ck(cfg_out_h == out_h && cfg_out_w == out_w && cfg_out_c == out_c,
               "output geometry");
            ck(cfg_kernel == kernel && cfg_groups == groups, "kernel/groups");
            ck(cfg_bs_ow_cfg == bs_ow && cfg_surface_add == surface &&
               cfg_dst_stride == stride && cfg_rdma_feature_mode == rdma_mode,
               "BS/address fields");
            ck(cfg_out_cvt_offset == 32'hffff_ff80 &&
               cfg_out_cvt_scale == 32'h0000_4041 &&
               cfg_out_cvt_shift == 32'h0000_0016, "CVT constants");
            ck(cfg_bs_cfg == 32'h0002_0150 && cfg_pc_op_enable == 8'h1d,
               "BS/PC constants");
            ck(cfg_input_base == 32'd0 && cfg_weight_base == 32'd0 &&
               cfg_bias_base == 32'd0 && cfg_output_base == 32'd0,
               "raw zero addresses");
            clear_config();
        end
    endtask

    task automatic run_neg(input string file, input logic [6:0] words_to_send,
                           input logic [6:0] last_index, input logic [7:0] expected_code,
                           input string label);
        integer i;
        logic ok;
        begin
            $readmemh(file, cmds);
            reset_dut();
            for (i = 0; i < words_to_send; i = i + 1)
                send(cmds[i], i == last_index);
            wait_result(ok);
            ck(error && error_code == expected_code, label);
        end
    endtask

    initial begin
        if (!$value$plusargs("CMD_A=%s", file_a)) $fatal(1, "missing CMD_A");
        if (!$value$plusargs("CMD_B=%s", file_b)) $fatal(1, "missing CMD_B");

        run_ok(file_a, 1'b0, 7'd8, 7'd32, 7'd1, 6'd4, 6'd4, 3'd5,
               32'h0000_0124, 32'h0000_0200, 32'h0000_0100, 32'h0000_7810);
        run_ok(file_b, 1'b1, 7'd64, 7'd64, 7'd64, 6'd6, 6'd6, 3'd3,
               32'h0000_036c, 32'h0000_0900, 32'h0000_0240, 32'h0000_7816);

        // Wrong tag at word 3. Stop sending once the decoder errors.
        $readmemh(file_a, cmds);
        cmds[3][63:48] = 16'hdead;
        reset_dut();
        for (integer j = 0; j < 4; j = j + 1) send(cmds[j], j == 3);
        begin logic ok; wait_result(ok); end
        ck(error && error_code == 8'd1, "wrong tag -> code 1");

        // Wrong length: last at word 68.
        run_neg(file_a, 7'd69, 7'd68, 8'd3, "wrong length -> code 3");

        // Nonzero padding word 69.
        $readmemh(file_a, cmds);
        cmds[69] = 64'h0000_0000_0001_0000;
        reset_dut();
        for (integer k = 0; k < 70; k = k + 1) send(cmds[k], k == 69);
        begin logic ok2; wait_result(ok2); end
        ck(error && error_code == 8'd4, "nonzero pad -> code 4");

        // Unsupported shape signature (weight-size field).
        $readmemh(file_a, cmds);
        cmds[11][47:16] = 32'h0404_0020;
        reset_dut();
        for (integer m = 0; m < 70; m = m + 1) send(cmds[m], m == 69);
        begin logic ok3; wait_result(ok3); end
        ck(error && error_code == 8'd2, "unsupported shape -> code 2");

        $display("PASS_CONV_INT8_DECODE checks=%0d", checks);
        $finish;
    end
endmodule
