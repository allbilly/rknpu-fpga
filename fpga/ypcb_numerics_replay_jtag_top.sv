// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Pin-free host-drivable numerics-replay image: the USER2 JTAG mailbox drives
// the replay image's AXI4-Lite slave, exactly like the pooling-corpus wrapper.
//
// The bare replay top cannot become a bitstream because its 32-bit AXI slave
// is a top-level port with no board pins (`NSTD-1`/`UCIO-1`). This wrapper
// removes that blocker without changing the image RTL: the only package pins
// are the audited clock and the three LEDs.
//
// Topology:
//
//   BSCANE2 (USER2) -> otpu_jtag_mailbox -> rk_jtag_axil_bridge -> AXI4-Lite
//                                                                     |
//                                           ypcb_numerics_replay_top <---
//
// The mailbox opcodes are the frozen OpenTPU ones (1 register read, 2 register
// write, 3 64-byte read, 4 64-byte write). The adapter maps opcodes 3/4 onto 16
// consecutive AXI beats, so the host streams corpus vectors through the same
// register lines the simulation replay proves. No arithmetic, layout or
// address translation is introduced here.
//
// LEDs: LED0 = any engine completion (result_valid of ALU/PROD/POOLMAX/POOLMIN),
//       LED1 = mailbox/bridge fault, LED2 = heartbeat. Polarity is the explicit
//       LED_ACTIVE_LOW parameter.
module ypcb_numerics_replay_jtag_top #(
    parameter bit LED_ACTIVE_LOW = 1'b0,
    parameter int unsigned RESET_HOLD_CYCLES = 64,
    parameter int unsigned BRIDGE_TIMEOUT_CYCLES = 65536
) (
    input  wire SYS_CLK,
    output wire [2:0] led_3bits_tri_o
);
    wire clk_ib, clk, reset_n;
    wire tck, capture, shift, update, sel, tdi, tdo;

    // The audited board has a single-ended 50 MHz oscillator; route it through
    // IBUF/BUFG exactly like the other images in this repository.
    IBUF u_ibuf50 (.I(SYS_CLK), .O(clk_ib));
    BUFG u_bufg50 (.I(clk_ib), .O(clk));
    rk_startup_reset #(.HOLD_CYCLES(64)) startup (
        .clk(clk), .request_reset(1'b0), .rst_n(reset_n)
    );

    wire req_valid, req_ready, rsp_valid;
    wire [603:0] req;
    wire [511:0] rsp_data;
    wire [7:0] rsp_status;
    wire [15:0] rsp_seq;
    wire fault;

    (* DONT_TOUCH = "TRUE" *) BSCANE2 #(.JTAG_CHAIN(2)) u_bscan (
        .TCK(tck), .DRCK(), .CAPTURE(capture), .SHIFT(shift), .UPDATE(update),
        .SEL(sel), .TDI(tdi), .TDO(tdo), .RESET(), .RUNTEST(), .TMS()
    );
    // The preserved hierarchy is part of fpga/host/mailbox_cdc.tcl's exact
    // scope: the CDC constraints address u_mailbox/held_reg* and the
    // synchronizer chains by name.
    (* KEEP_HIERARCHY = "TRUE" *) otpu_jtag_mailbox u_mailbox (
        .clk, .rst(!reset_n), .tck, .capture, .shift, .update, .sel, .tdi,
        .tdo,
        .req_valid, .req_ready, .req,
        .rsp_valid, .rsp_data, .rsp_status, .rsp_seq
    );

    wire [31:0] s_axil_awaddr, s_axil_wdata, s_axil_araddr, s_axil_rdata;
    wire [2:0] s_axil_awprot, s_axil_arprot;
    wire [3:0] s_axil_wstrb;
    wire [1:0] s_axil_bresp, s_axil_rresp;
    wire s_axil_awvalid, s_axil_awready, s_axil_wvalid, s_axil_wready;
    wire s_axil_bvalid, s_axil_bready, s_axil_arvalid, s_axil_arready;
    wire s_axil_rvalid, s_axil_rready;

    rk_jtag_axil_bridge #(.TIMEOUT_CYCLES(BRIDGE_TIMEOUT_CYCLES)) bridge (
        .clk, .rst_n(reset_n),
        .req_valid, .req_ready, .req,
        .rsp_valid, .rsp_data, .rsp_status, .rsp_seq, .fault,
        .s_axil_awaddr, .s_axil_awprot, .s_axil_awvalid, .s_axil_awready,
        .s_axil_wdata, .s_axil_wstrb, .s_axil_wvalid, .s_axil_wready,
        .s_axil_bresp, .s_axil_bvalid, .s_axil_bready,
        .s_axil_araddr, .s_axil_arprot, .s_axil_arvalid, .s_axil_arready,
        .s_axil_rdata, .s_axil_rresp, .s_axil_rvalid, .s_axil_rready
    );

    // The replay image's own startup reset must not run a second release, so
    // its RESET_HOLD_CYCLES is kept at the minimum and the top-level reset
    // stays authoritative (same pattern as the pooling-corpus wrapper).
    wire [3:0] result_valid;

    ypcb_numerics_replay_top #(.RESET_HOLD_CYCLES(RESET_HOLD_CYCLES)) image (
        .SYS_CLK(clk),
        .s_axil_awaddr, .s_axil_awprot, .s_axil_awvalid, .s_axil_awready,
        .s_axil_wdata, .s_axil_wstrb, .s_axil_wvalid, .s_axil_wready,
        .s_axil_bresp, .s_axil_bvalid, .s_axil_bready,
        .s_axil_araddr, .s_axil_arprot, .s_axil_arvalid, .s_axil_arready,
        .s_axil_rdata, .s_axil_rresp, .s_axil_rvalid, .s_axil_rready,
        .result_valid(result_valid)
    );

    logic [25:0] heartbeat;
    initial heartbeat = 0;
    always_ff @(posedge clk) begin
        if (!reset_n) heartbeat <= 26'd0;
        else heartbeat <= heartbeat + 1'b1;
    end

    assign led_3bits_tri_o = {heartbeat[25],
                               fault,
                               (|result_valid) | fault}
                              ^ {3{LED_ACTIVE_LOW}};
endmodule
