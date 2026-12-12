// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Handshake adapter for rk_conv_int8_core and the conv page's 16-bit memory
// master. The core stalls one cycle per request; this wrapper converts its
// combinational read/write port into req/rsp handshakes. No page/top wiring is
// included yet.
module rk_conv_int8_engine (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        start,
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
    output logic        mem_req_valid,
    input  logic        mem_req_ready,
    output logic        mem_req_write,
    output logic [31:0] mem_req_addr,
    output logic [15:0] mem_req_wdata,
    input  logic        mem_rsp_valid,
    output logic        mem_rsp_ready,
    input  logic [15:0] mem_rsp_rdata,
    input  logic        mem_rsp_error
);
    typedef enum logic [1:0] {IDLE, REQ, WAIT, RESP} wstate_t;
    wstate_t state;
    logic core_ready;
    logic core_read, core_write;
    logic [31:0] core_addr;
    logic [15:0] core_wdata, core_rdata;
    logic req_write_q;
    logic [31:0] req_addr_q;
    logic [15:0] req_wdata_q;
    // Memory response errors must be explicit: the shared BRAM rejects
    // out-of-range/odd accesses and holds the previous data. Latch a fault and
    // stop issuing requests; the page reports error code 5 and moves to ERR.
    logic core_busy, core_done, core_error;
    logic [7:0] core_error_code;
    logic fault_q;

    rk_conv_int8_core core (
        .clk(clk), .rst_n(rst_n), .start(start), .mem_ready(core_ready),
        .cfg_depthwise(cfg_depthwise),
        .cfg_in_h(cfg_in_h), .cfg_in_w(cfg_in_w), .cfg_in_c(cfg_in_c),
        .cfg_out_h(cfg_out_h), .cfg_out_w(cfg_out_w), .cfg_out_c(cfg_out_c),
        .cfg_kernel(cfg_kernel),
        .cfg_input_base(cfg_input_base), .cfg_weight_base(cfg_weight_base),
        .cfg_bias_base(cfg_bias_base), .cfg_output_base(cfg_output_base),
        .busy(core_busy), .done(core_done), .error(core_error),
        .error_code(core_error_code),
        .mem_addr(core_addr), .mem_read(core_read), .mem_rdata(core_rdata),
        .mem_write(core_write), .mem_wdata(core_wdata)
    );

    assign busy  = core_busy && !fault_q;
    assign done  = core_done && !fault_q;
    assign error = core_error || fault_q;
    assign error_code = fault_q ? 8'd5 : core_error_code;

    assign core_ready = (!core_read && !core_write) || (state == RESP);
    assign mem_req_valid = (state == REQ);
    assign mem_req_write = req_write_q;
    assign mem_req_addr = req_addr_q;
    assign mem_req_wdata = req_wdata_q;
    assign mem_rsp_ready = (state == WAIT);

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE;
            req_write_q <= 1'b0; req_addr_q <= 32'd0; req_wdata_q <= 16'd0;
            core_rdata <= 16'd0; fault_q <= 1'b0;
        end else begin
            case (state)
                IDLE: begin
                    if (!fault_q && (core_read || core_write)) begin
                        req_write_q <= core_write;
                        // The shared BRAM is halfword-addressed and rejects odd
                        // byte addresses (`rk_bram.addr_ok`). The core still
                        // selects the byte from the returned halfword using its
                        // own unmasked `mem_addr[0]`, so issue the aligned
                        // halfword read here. Without this, odd input bytes were
                        // served from the memory's previous halfword (the stale
                        // data path was invisible to the older byte-addressed
                        // test models but reproduced on the card).
                        req_addr_q <= {core_addr[31:1], 1'b0};
                        req_wdata_q <= core_wdata;
                        state <= REQ;
                    end
                end
                REQ: begin
                    if (mem_req_ready) state <= WAIT;
                end
                WAIT: begin
                    if (mem_rsp_valid) begin
                        if (mem_rsp_error) begin
                            fault_q <= 1'b1;
                            state <= IDLE;
                        end else begin
                            core_rdata <= mem_rsp_rdata;
                            state <= RESP;
                        end
                    end
                end
                RESP: begin
                    state <= IDLE;
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
