// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
module tb_conv_int8_engine;
    logic clk = 1'b0;
    always #5 clk = ~clk;
    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic config_ready = 1'b0;
    logic [63:0] cmd_data = 64'd0;
    logic cmd_valid = 1'b0, cmd_last = 1'b0;
    wire cmd_ready, config_valid, dec_error, core_busy, core_done, core_error;
    wire [7:0] dec_error_code, core_error_code;
    wire cfg_depthwise;
    wire [5:0] cfg_in_h, cfg_in_w, cfg_out_h, cfg_out_w;
    wire [6:0] cfg_in_c, cfg_out_c, cfg_groups;
    wire [2:0] cfg_kernel;
    wire [31:0] cfg_input_base, cfg_weight_base, cfg_bias_base, cfg_output_base;
    wire [31:0] cfg_out_cvt_offset, cfg_out_cvt_scale, cfg_out_cvt_shift;
    wire [31:0] cfg_bs_cfg, cfg_bs_ow_cfg, cfg_surface_add, cfg_dst_stride;
    wire [31:0] cfg_rdma_feature_mode;
    wire [7:0] cfg_pc_op_enable;
    wire mem_req_valid, mem_req_ready, mem_req_write;
    wire [31:0] mem_req_addr;
    wire [15:0] mem_req_wdata;
    wire mem_rsp_valid, mem_rsp_ready;
    wire [15:0] mem_rsp_rdata;
    logic [15:0] mem [0:32767];
    logic pending, rsp_valid;
    logic [2:0] delay;
    logic req_write_q, req_error_q;
    logic [31:0] req_addr_q;
    logic [15:0] req_wdata_q, last_data;
    logic [63:0] cmds [0:69];
    integer out_bytes, checks = 0;
    string mem_file, cmd_file, out_file;
    integer fd, i;
    logic [7:0] byte_out;

    assign mem_req_ready = !pending && !rsp_valid;
    assign mem_rsp_valid = rsp_valid;
    // rk_bram model: odd addresses are rejected and the previous halfword is
    // retained. The engine must never issue one; the check below enforces it.
    assign mem_rsp_rdata = last_data;
    assign mem_rsp_error = req_error_q;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pending <= 1'b0; rsp_valid <= 1'b0; delay <= 3'd0;
            req_write_q <= 1'b0; req_error_q <= 1'b0;
            req_addr_q <= 32'd0; req_wdata_q <= 16'd0; last_data <= 16'd0;
        end else begin
            if (mem_req_valid && mem_req_ready) begin
                if (mem_req_addr[0])
                    $fatal(1, "FAIL_CONV_INT8_ENGINE odd memory address %08x",
                           mem_req_addr);
                pending <= 1'b1; delay <= 3'd3;
                req_write_q <= mem_req_write; req_error_q <= 1'b0;
                req_addr_q <= mem_req_addr; req_wdata_q <= mem_req_wdata;
                last_data <= mem[mem_req_addr[15:1]];
            end else if (pending) begin
                if (delay != 3'd0) delay <= delay - 3'd1;
                else begin
                    if (req_write_q) mem[req_addr_q[15:1]] <= req_wdata_q;
                    rsp_valid <= 1'b1; pending <= 1'b0;
                end
            end
            if (rsp_valid && mem_rsp_ready) rsp_valid <= 1'b0;
        end
    end

    rk_conv_int8_decode dec (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
        .cmd_data(cmd_data), .cmd_last(cmd_last),
        .config_valid(config_valid), .config_ready(config_ready),
        .error(dec_error), .error_code(dec_error_code),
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

    rk_conv_int8_engine engine (
        .clk(clk), .rst_n(rst_n), .start(start),
        .cfg_depthwise(cfg_depthwise),
        .cfg_in_h(cfg_in_h), .cfg_in_w(cfg_in_w), .cfg_in_c(cfg_in_c),
        .cfg_out_h(cfg_out_h), .cfg_out_w(cfg_out_w), .cfg_out_c(cfg_out_c),
        .cfg_kernel(cfg_kernel),
        .cfg_input_base(cfg_input_base), .cfg_weight_base(cfg_weight_base),
        .cfg_bias_base(cfg_bias_base), .cfg_output_base(cfg_output_base),
        .busy(core_busy), .done(core_done), .error(core_error),
        .error_code(core_error_code),
        .mem_req_valid(mem_req_valid), .mem_req_ready(mem_req_ready),
        .mem_req_write(mem_req_write), .mem_req_addr(mem_req_addr),
        .mem_req_wdata(mem_req_wdata),
        .mem_rsp_valid(mem_rsp_valid), .mem_rsp_ready(mem_rsp_ready),
        .mem_rsp_rdata(mem_rsp_rdata), .mem_rsp_error(mem_rsp_error)
    );

    task automatic ck(input logic condition, input string what);
        begin
            checks = checks + 1;
            if (condition !== 1'b1)
                $fatal(1, "FAIL_CONV_INT8_ENGINE %s checks=%0d", what, checks);
        end
    endtask

    task automatic send_cmd(input logic [63:0] value, input logic last);
        integer timeout;
        begin
            @(negedge clk);
            cmd_data = value; cmd_valid = 1'b1; cmd_last = last;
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

    initial begin
        if (!$value$plusargs("MEM=%s", mem_file)) $fatal(1, "missing MEM");
        if (!$value$plusargs("CMD=%s", cmd_file)) $fatal(1, "missing CMD");
        if (!$value$plusargs("OUT=%s", out_file)) $fatal(1, "missing OUT");
        if (!$value$plusargs("OUT_BYTES=%d", out_bytes)) $fatal(1, "missing OUT_BYTES");
        $readmemh(mem_file, mem);
        $readmemh(cmd_file, cmds);
        @(negedge clk);
        rst_n = 1'b0;
        repeat (2) @(posedge clk);
        @(negedge clk);
        rst_n = 1'b1;
        @(posedge clk);
        #1;
        for (i = 0; i < 70; i = i + 1)
            send_cmd(cmds[i], i == 69);
        begin : WAIT_CFG
            integer timeout;
            timeout = 0;
            while (!config_valid && !dec_error && timeout < 100) begin
                @(posedge clk);
                #1;
                timeout = timeout + 1;
            end
        end
        ck(!dec_error && config_valid, "decoder config");
        $display("INFO CFG out_base=%08x in_base=%08x w_base=%08x b_base=%08x out_c=%0d out_h=%0d out_w=%0d depth=%b in_c=%0d",
                 cfg_output_base, cfg_input_base, cfg_weight_base, cfg_bias_base,
                 cfg_out_c, cfg_out_h, cfg_out_w, cfg_depthwise, cfg_in_c);
        $display("INFO MEM bias0=%04x input0=%04x weight0=%04x",
                 mem[cfg_bias_base >> 1], mem[cfg_input_base >> 1], mem[cfg_weight_base >> 1]);
        @(negedge clk);
        config_ready = 1'b1;
        @(posedge clk);
        #1;
        @(negedge clk);
        config_ready = 1'b0;
        @(negedge clk);
        start = 1'b1;
        @(posedge clk);
        #1;
        @(negedge clk);
        start = 1'b0;
        begin : WAIT_DONE
            integer timeout;
            timeout = 0;
            while (!core_done && !core_error && timeout < 2000000) begin
                @(posedge clk);
                #1;
                timeout = timeout + 1;
            end
        end
        ck(core_done && !core_error, "core completion");
        $display("INFO CORE done=%b busy=%b err=%b mem0=%04x mem1=%04x mem2=%04x",
                 core_done, core_busy, core_error,
                 mem[cfg_output_base >> 1], mem[(cfg_output_base >> 1) + 1],
                 mem[(cfg_output_base >> 1) + 2]);
        fd = $fopen(out_file, "w");
        if (fd == 0) $fatal(1, "cannot open output dump");
        for (i = 0; i < out_bytes; i = i + 1) begin
            byte_out = mem[(cfg_output_base + i) >> 1] >>
                       (8 * ((cfg_output_base + i) & 1));
            $fdisplay(fd, "%02x", byte_out);
        end
        $fclose(fd);
        $display("PASS_CONV_INT8_ENGINE checks=%0d", checks);
        $finish;
    end
endmodule
