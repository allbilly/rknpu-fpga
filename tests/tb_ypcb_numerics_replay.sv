// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Pre-bitstream protocol gate for the numerics-replay image.
//
// This bench drives ypcb_numerics_replay_top over bare AXI4-Lite (the same
// register map the USER2 JTAG mailbox exposes to the host) and replays the
// ENTIRE raw-bit differential corpus through it, comparing every result against
// the oracle-expected words the runner extracted from the corpus. It is the
// simulation gate that proves the register map, the GO/STATUS/RESULT handshake
// and the four-atom pool feed are faithful BEFORE any bitstream is built; the
// numerical differential itself is collected separately (cocotb leaf replay for
// simulation, the hardware replay driver for the card).
//
// The runner (tools/numerics/run_numerics_replay_sim.py) writes, per family:
//   +ALU_IN_HEX / +ALU_EXP_HEX   three words per vector (A, B, op) / one word
//   +PROD_IN_HEX / +PROD_EXP_HEX two words per vector (A, B)     / one word
//   +PMAX_IN_HEX / +PMAX_EXP_HEX sixteen words per vector (4 atoms) / four words
//   +PMIN_IN_HEX / +PMIN_EXP_HEX sixteen words per vector         / four words
// plus +ALU_N +PROD_N +PMAX_N +PMIN_N vector counts. Pool expected words are the
// oracle result packed with harness.int8_atom, so RES0..RES3 compare word-for-word.
module tb_ypcb_numerics_replay;
    localparam integer ALU_MAX = 4096;
    localparam integer PROD_MAX = 1024;
    localparam integer POOL_MAX = 64;

    // Register lines (six 64-byte aligned lines).
    localparam logic [31:0] ALU_BASE      = 32'h0000_0000;
    localparam logic [31:0] PROD_BASE     = 32'h0000_0040;
    localparam logic [31:0] PMAX_CTRL     = 32'h0000_0080;
    localparam logic [31:0] PMAX_IN       = 32'h0000_00C0;
    localparam logic [31:0] PMIN_CTRL     = 32'h0000_0100;
    localparam logic [31:0] PMIN_IN       = 32'h0000_0140;

    logic SYS_CLK;
    initial SYS_CLK = 0;
    always #10 SYS_CLK = ~SYS_CLK;

    logic clk;
    assign clk = SYS_CLK;

    `include "tests/axil_host.svh"

    wire [3:0] result_valid;

    ypcb_numerics_replay_top dut (
        .SYS_CLK,
        .s_axil_awaddr, .s_axil_awprot, .s_axil_awvalid, .s_axil_awready,
        .s_axil_wdata, .s_axil_wstrb, .s_axil_wvalid, .s_axil_wready,
        .s_axil_bresp, .s_axil_bvalid, .s_axil_bready,
        .s_axil_araddr, .s_axil_arprot, .s_axil_arvalid, .s_axil_arready,
        .s_axil_rdata, .s_axil_rresp, .s_axil_rvalid, .s_axil_rready,
        .result_valid
    );

    logic [31:0] alu_in [0:3*ALU_MAX-1];
    logic [31:0] alu_exp [0:ALU_MAX-1];
    logic [31:0] prod_in [0:2*PROD_MAX-1];
    logic [31:0] prod_exp [0:PROD_MAX-1];
    logic [31:0] pmax_in [0:16*POOL_MAX-1];
    logic [31:0] pmax_exp [0:4*POOL_MAX-1];
    logic [31:0] pmin_in [0:16*POOL_MAX-1];
    logic [31:0] pmin_exp [0:4*POOL_MAX-1];

    integer alu_n, prod_n, pmax_n, pmin_n;
    integer index, half_i, polls;
    logic [31:0] value;
    string alu_in_hex, alu_exp_hex, prod_in_hex, prod_exp_hex;
    string pmax_in_hex, pmax_exp_hex, pmin_in_hex, pmin_exp_hex;

    // Poll a STATUS word until its busy bit (bit0) clears; result_valid is the
    // sticky bit1 the engine sets on the same completion edge.
    task automatic poll_status(input logic [31:0] status_addr);
        begin
            polls = 0;
            value = 32'hffff_ffff;
            while (value[0] && polls < 50_000) begin
                host_read(status_addr, value);
                polls = polls + 1;
            end
            if (value[0])
                $fatal(1, "STATUS poll timed out @%08h (busy never cleared)", status_addr);
            if (!value[1])
                $fatal(1, "STATUS @%08h cleared busy without setting result_valid", status_addr);
        end
    endtask

    initial begin : TEST
        if (!$value$plusargs("ALU_N=%d", alu_n))       $fatal(1, "missing +ALU_N");
        if (!$value$plusargs("PROD_N=%d", prod_n))     $fatal(1, "missing +PROD_N");
        if (!$value$plusargs("PMAX_N=%d", pmax_n))     $fatal(1, "missing +PMAX_N");
        if (!$value$plusargs("PMIN_N=%d", pmin_n))     $fatal(1, "missing +PMIN_N");
        if (!$value$plusargs("ALU_IN_HEX=%s", alu_in_hex))   $fatal(1, "missing +ALU_IN_HEX");
        if (!$value$plusargs("ALU_EXP_HEX=%s", alu_exp_hex)) $fatal(1, "missing +ALU_EXP_HEX");
        if (!$value$plusargs("PROD_IN_HEX=%s", prod_in_hex)) $fatal(1, "missing +PROD_IN_HEX");
        if (!$value$plusargs("PROD_EXP_HEX=%s", prod_exp_hex)) $fatal(1, "missing +PROD_EXP_HEX");
        if (!$value$plusargs("PMAX_IN_HEX=%s", pmax_in_hex)) $fatal(1, "missing +PMAX_IN_HEX");
        if (!$value$plusargs("PMAX_EXP_HEX=%s", pmax_exp_hex)) $fatal(1, "missing +PMAX_EXP_HEX");
        if (!$value$plusargs("PMIN_IN_HEX=%s", pmin_in_hex)) $fatal(1, "missing +PMIN_IN_HEX");
        if (!$value$plusargs("PMIN_EXP_HEX=%s", pmin_exp_hex)) $fatal(1, "missing +PMIN_EXP_HEX");
        if (alu_n < 0 || alu_n > ALU_MAX)   $fatal(1, "ALU_N=%0d out of range", alu_n);
        if (prod_n < 0 || prod_n > PROD_MAX) $fatal(1, "PROD_N=%0d out of range", prod_n);
        if (pmax_n < 0 || pmax_n > POOL_MAX) $fatal(1, "PMAX_N=%0d out of range", pmax_n);
        if (pmin_n < 0 || pmin_n > POOL_MAX) $fatal(1, "PMIN_N=%0d out of range", pmin_n);

        // Wait out the on-chip startup reset (rk_startup_reset, 64 hold cycles).
        for (index = 0; index < 128; index = index + 1) @(posedge SYS_CLK);

        // Identity binding: the host reads each line's ID before any write.
        host_expect(ALU_BASE  + 32'h00, 32'h414C5501);
        host_expect(PROD_BASE + 32'h00, 32'h50524F44);
        host_expect(PMAX_CTRL + 32'h00, 32'h504D4158);
        host_expect(PMIN_CTRL + 32'h00, 32'h504D494E);

        // Unmapped addresses are explicit SLVERR on both channels, never an alias.
        host_write (32'h0000_0200, 32'hdead_beef, 2'b10);
        host_read  (32'h0000_0200, value, 2'b10);
        host_write (32'h0000_0180, 32'hdead_beef, 2'b10);  // address[8:6] == 6
        host_read  (32'h0000_01C0, value, 2'b10);          // address[8:6] == 7
        host_write (32'hffff_ffff, 32'hdead_beef, 2'b10);
        host_read  (32'hffff_ffff, value, 2'b10);

        $readmemh(alu_in_hex, alu_in);
        $readmemh(alu_exp_hex, alu_exp);
        $readmemh(prod_in_hex, prod_in);
        $readmemh(prod_exp_hex, prod_exp);
        $readmemh(pmax_in_hex, pmax_in);
        $readmemh(pmax_exp_hex, pmax_exp);
        $readmemh(pmin_in_hex, pmin_in);
        $readmemh(pmin_exp_hex, pmin_exp);

        // FP16 ALU: write A, B, GO(op), poll, read RESULT (16-bit).
        for (index = 0; index < alu_n; index = index + 1) begin
            host_write(ALU_BASE + 32'h04, alu_in[3*index]);      // A
            host_write(ALU_BASE + 32'h08, alu_in[3*index + 1]);  // B
            host_write(ALU_BASE + 32'h0C, alu_in[3*index + 2]);  // GO, op in [2:0]
            poll_status(ALU_BASE + 32'h10);
            host_read(ALU_BASE + 32'h14, value);
            if (value[15:0] !== alu_exp[index][15:0])
                $fatal(1, "fp16-alu vector %0d: expected %04h got %04h",
                       index, alu_exp[index], value[15:0]);
        end

        // FP16 product: write A, B, GO, poll, read RESULT (32-bit FP32 bits).
        for (index = 0; index < prod_n; index = index + 1) begin
            host_write(PROD_BASE + 32'h04, prod_in[2*index]);      // A
            host_write(PROD_BASE + 32'h08, prod_in[2*index + 1]);  // B
            host_write(PROD_BASE + 32'h0C, 32'd0);                 // GO (no op)
            poll_status(PROD_BASE + 32'h10);
            host_read(PROD_BASE + 32'h14, value);
            if (value !== prod_exp[index])
                $fatal(1, "cmac-product vector %0d: expected %08h got %08h",
                       index, prod_exp[index], value);
        end

        // Pool maximum: sixteen IN words (four atoms), GO, poll, RES0..RES3.
        for (index = 0; index < pmax_n; index = index + 1) begin
            for (half_i = 0; half_i < 16; half_i = half_i + 1)
                host_write(PMAX_IN + 4*half_i, pmax_in[16*index + half_i]);
            host_write(PMAX_CTRL + 32'h08, 32'd0);   // GO restarts one frame
            poll_status(PMAX_CTRL + 32'h04);
            for (half_i = 0; half_i < 4; half_i = half_i + 1) begin
                host_read(PMAX_CTRL + 32'h10 + 4*half_i, value);
                if (value !== pmax_exp[4*index + half_i])
                    $fatal(1, "ppu-int-max vector %0d word %0d: expected %08h got %08h",
                           index, half_i, pmax_exp[4*index + half_i], value);
            end
        end

        // Pool minimum.
        for (index = 0; index < pmin_n; index = index + 1) begin
            for (half_i = 0; half_i < 16; half_i = half_i + 1)
                host_write(PMIN_IN + 4*half_i, pmin_in[16*index + half_i]);
            host_write(PMIN_CTRL + 32'h08, 32'd0);
            poll_status(PMIN_CTRL + 32'h04);
            for (half_i = 0; half_i < 4; half_i = half_i + 1) begin
                host_read(PMIN_CTRL + 32'h10 + 4*half_i, value);
                if (value !== pmin_exp[4*index + half_i])
                    $fatal(1, "ppu-int-min vector %0d word %0d: expected %08h got %08h",
                           index, half_i, pmin_exp[4*index + half_i], value);
            end
        end

        // Every engine block completed its last vector, so all four sticky
        // completion lines must still be asserted.
        if (result_valid !== 4'b1111)
            $fatal(1, "result_valid sticky lines not all set: %b", result_valid);

        $display("PASS NUMERICS_REPLAY alu=%0d prod=%0d pmax=%0d pmin=%0d result_valid=%b",
                 alu_n, prod_n, pmax_n, pmin_n, result_valid);
        $finish;
    end

    initial begin
        #200_000_000;
        $fatal(1, "numerics replay bench watchdog expired");
    end
endmodule
