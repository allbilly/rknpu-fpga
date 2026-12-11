// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Sequential INT8 convolution core for the two captured conv-simple shapes.
//
// Contract: signed packed input (u-128), effective weight (raw+128), packed
// int32 bias, int32 accumulation, logical = clip(round(acc/255), 0, 255),
// raw output = (logical-128) in [group][x][y][16].
//
// A 16-bit word memory port is used; byte reads select the addressed half. The
// engine is deliberately sequential (one byte read per cycle) for the small
// captured shapes. It is a Stage 2 core, not yet integrated into the page.
module rk_conv_int8_core (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        start,
    input  logic        mem_ready,
    input  logic        cfg_depthwise,
    input  logic [5:0]  cfg_in_h,
    input  logic [5:0]  cfg_in_w,
    input  logic [6:0]  cfg_in_c,
    input  logic [5:0]  cfg_out_h,
    input  logic [5:0]  cfg_out_w,
    input  logic [6:0]  cfg_out_c,
    input  logic [2:0]  cfg_kernel,
    input  logic [31:0] cfg_input_base,
    input  logic [31:0] cfg_weight_base,
    input  logic [31:0] cfg_bias_base,
    input  logic [31:0] cfg_output_base,
    output logic        busy,
    output logic        done,
    output logic        error,
    output logic [7:0]  error_code,
    output logic [31:0] mem_addr,
    output logic        mem_read,
    input  logic [15:0] mem_rdata,
    output logic        mem_write,
    output logic [15:0] mem_wdata
);
    typedef enum logic [3:0] {
        IDLE, BIAS_LO, BIAS_HI, TAP_IN, TAP_W, REQUANT, LINE_WRITE, FINISH, FAULT
    } state_t;
    state_t state;

    logic [6:0]  g, c, ic, out_groups;
    logic [5:0]  ox, oy, ky, kx;
    logic [2:0]  w;
    logic [7:0]  line [0:15];
    logic [7:0]  in_byte, w_byte;
    logic [15:0] bias_lo;
    integer      acc;
    logic [31:0] oc, ich;
    logic [1:0]  u;
    logic [3:0]  cin;
    logic [31:0] line_index, input_addr, weight_addr;

    assign out_groups = 7'((cfg_out_c + 15) / 16);
    assign oc = g * 16 + c;
    assign ich = cfg_depthwise ? oc : ic;
    assign u = 2'(ich / 16);
    assign cin = 4'(ich % 16);
    assign line_index = (g * cfg_out_w + ox) * cfg_out_h + oy;
    assign input_addr = cfg_input_base +
                        (((u * cfg_in_w) + (ox + kx)) * cfg_in_h +
                         (oy + ky)) * 16 + cin;
    assign weight_addr = cfg_depthwise
        ? cfg_weight_base + (kx * cfg_kernel + ky) * 64 + oc
        : cfg_weight_base +
          ((((oc / 32) * cfg_kernel + kx) * cfg_kernel + ky) * 512) +
          (oc % 32) * 16 + ic;

    always_comb begin
        mem_addr = 32'd0;
        mem_read = 1'b0;
        mem_write = 1'b0;
        mem_wdata = 16'd0;
        case (state)
            BIAS_LO: begin
                mem_addr = cfg_bias_base + 4 * oc;
                mem_read = 1'b1;
            end
            BIAS_HI: begin
                mem_addr = cfg_bias_base + 4 * oc + 2;
                mem_read = 1'b1;
            end
            TAP_IN: begin
                mem_addr = input_addr;
                mem_read = 1'b1;
            end
            TAP_W: begin
                mem_addr = weight_addr;
                mem_read = 1'b1;
            end
            LINE_WRITE: begin
                mem_addr = cfg_output_base + line_index * 16 + 2 * w;
                mem_write = 1'b1;
                mem_wdata = {line[2 * w + 1], line[2 * w]};
            end
            default: begin
            end
        endcase
    end

    function automatic logic [7:0] byte_at(input logic [15:0] word,
                                           input logic [31:0] address);
        byte_at = address[0] ? word[15:8] : word[7:0];
    endfunction

    function automatic logic [7:0] requant(input integer value);
        // Exact floor(y/255) for 32-bit y without a variable divider:
        // q = (y * 0x8080_8081) >> 39, with the standard -1 correction for the
        // ceil reciprocal. The remainder then selects round-half-even, which
        // for the odd divisor 255 has no exact tie (the donor's np.round still
        // matches for every integer accumulator).
        logic [31:0] y, q, r;
        logic [63:0] product;
        begin
            if (value <= 0) requant = 8'd0;
            else begin
                y = 32'(value);
                product = 64'(y) * 64'h0000_0000_8080_8081;
                q = 32'(product >> 39);
                r = y - q * 32'd255;
                if (r >= 32'd255) begin
                    q = q + 32'd1;
                    r = r - 32'd255;
                end
                if ((2 * r > 255) || (2 * r == 255 && (q[0] != 1'b0))) q = q + 32'd1;
                if (q > 32'd255) q = 32'd255;
                requant = 8'(q);
            end
        end
    endfunction

    task automatic fail(input logic [7:0] code);
        begin
            error <= 1'b1; error_code <= code;
            busy <= 1'b0; done <= 1'b0;
            state <= FAULT;
        end
    endtask

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE; busy <= 1'b0; done <= 1'b0;
            error <= 1'b0; error_code <= 8'd0;
            g <= 7'd0; c <= 7'd0; ox <= 6'd0; oy <= 6'd0;
            ky <= 6'd0; kx <= 6'd0; ic <= 7'd0; w <= 3'd0;
            acc <= 0; bias_lo <= 16'd0; in_byte <= 8'd0; w_byte <= 8'd0;
            for (integer i = 0; i < 16; i = i + 1) line[i] <= 8'd0;
        end else if (mem_ready) begin
            case (state)
                IDLE: begin
                    if (start) begin
                        done <= 1'b0;
                        if ((cfg_out_c != 7'd32 && cfg_out_c != 7'd64) ||
                            (cfg_in_c != 7'd8 && cfg_in_c != 7'd64) ||
                            (cfg_kernel != 3'd3 && cfg_kernel != 3'd5)) begin
                            fail(8'd2);
                        end else begin
                            busy <= 1'b1; error <= 1'b0; error_code <= 8'd0;
                            g <= 7'd0; c <= 7'd0; ox <= 6'd0; oy <= 6'd0;
                            ky <= 6'd0; kx <= 6'd0; ic <= 7'd0; w <= 3'd0;
                            state <= BIAS_LO;
                        end
                    end
                end
                BIAS_LO: begin
                    bias_lo <= mem_rdata;
                    state <= BIAS_HI;
                end
                BIAS_HI: begin
                    acc <= $signed({mem_rdata, bias_lo});
                    ky <= 6'd0; kx <= 6'd0; ic <= 7'd0;
                    state <= TAP_IN;
                end
                TAP_IN: begin
                    in_byte <= byte_at(mem_rdata, mem_addr);
                    state <= TAP_W;
                end
                TAP_W: begin
                    acc <= acc + ($signed(in_byte) *
                                  $signed({1'b0,
                                           (byte_at(mem_rdata, mem_addr) + 8'd128)}));
                    if (ic + 7'd1 < (cfg_depthwise ? 7'd1 : cfg_in_c)) begin
                        ic <= ic + 7'd1;
                        state <= TAP_IN;
                    end else begin
                        ic <= 7'd0;
                        if (kx + 6'd1 < 6'(cfg_kernel)) begin
                            kx <= kx + 6'd1;
                            state <= TAP_IN;
                        end else begin
                            kx <= 6'd0;
                            if (ky + 6'd1 < 6'(cfg_kernel)) begin
                                ky <= ky + 6'd1;
                                state <= TAP_IN;
                            end else begin
                                state <= REQUANT;
                            end
                        end
                    end
                end
                REQUANT: begin
                    line[c] <= (requant(acc) - 8'd128);
                    if (c + 7'd1 < 7'd16) begin
                        c <= c + 7'd1;
                        state <= BIAS_LO;
                    end else begin
                        w <= 3'd0;
                        state <= LINE_WRITE;
                    end
                end
                LINE_WRITE: begin
                    if (w < 3'd7) begin
                        w <= w + 3'd1;
                    end else begin
                        w <= 3'd0; c <= 7'd0;
                        if (oy + 6'd1 < cfg_out_h) begin
                            oy <= oy + 6'd1;
                            state <= BIAS_LO;
                        end else if (ox + 6'd1 < cfg_out_w) begin
                            oy <= 6'd0; ox <= ox + 6'd1;
                            state <= BIAS_LO;
                        end else if (g + 7'd1 < out_groups) begin
                            oy <= 6'd0; ox <= 6'd0; g <= g + 7'd1;
                            state <= BIAS_LO;
                        end else begin
                            busy <= 1'b0; done <= 1'b1;
                            state <= FINISH;
                        end
                    end
                end
                FINISH: begin
                    done <= 1'b1; busy <= 1'b0;
                    state <= IDLE;
                end
                default: begin
                    busy <= 1'b0;
                end
            endcase
        end
    end
endmodule
