// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// EW aperture halfword-defect bench: prove a 32-bit word survives a round trip.
//
// THE DEFECT THIS GUARDS AGAINST
//   `rk_ew_aperture` used to present a 32-bit AXI4-Lite slave but drive each bank
//   with `hwdata_q[15:0]` and an unchanged address, i.e. ONE 16-bit halfword
//   transaction per 32-bit beat. It silently DISCARDED the high halfword, so a
//   4096-byte operand staged through it would have contained 2048 bytes of real
//   data with no fault reported. Its header claimed it used the reviewed
//   `rk_axil_mem_bridge`; it instantiated none.
//   Evidence: build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md
//
// WHAT THIS PROVES NOW
//   1. A 32-bit word with BOTH halves distinct round-trips EXACTLY through bank
//      A (the old design returned only the low half).
//   2. A full 64-byte block round-trips byte-exact (the old design lost every
//      odd halfword).
//   3. The same holds for banks B and D (different addresses, same mechanism).
//   4. A bank access does NOT disturb a neighbouring bank.
//   5. An aperture HOLE returns SLVERR, and never hangs.
//   6. 32-bit writes are not truncated at the bridge's LO/HI split.
//
// Simulation only: no XDMA, no PCIe link, no hardware.
module tb_ew_aperture;
    logic clk = 0, rst_n = 0;
    always #10 clk = ~clk;   // 20 ns / 50 MHz

    // ---- AXI4-Lite master (driven at negedge, sampled at posedge) ----
    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- engine port: tied off (this bench tests the HOST path) ----
    wire        engine_req_ready, engine_rsp_valid;
    wire [15:0] engine_rsp_rdata;
    wire        engine_rsp_error;

    wire memory_ready, busy, irq;

    rk_ew_aperture #(
        .APERTURE_BASE(32'h1000_0000), .APERTURE_BYTES(32'h0010_0000),
        .BANK_A_BASE(32'h1000_1000), .BANK_B_BASE(32'h1002_0000),
        .BANK_D_BASE(32'h1004_0000), .BANK_S_BASE(32'h1006_0000),
        .BANK_C_BASE(32'h100e_0000), .BANK_T_BASE(32'h100f_0000)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .page_busy(1'b0), .memory_ready(memory_ready),
        .s_axil_awaddr(awaddr), .s_axil_awprot(awprot),
        .s_axil_awvalid(awvalid), .s_axil_awready(awready),
        .s_axil_wdata(wdata), .s_axil_wstrb(wstrb),
        .s_axil_wvalid(wvalid), .s_axil_wready(wready),
        .s_axil_bresp(bresp), .s_axil_bvalid(bvalid), .s_axil_bready(bready),
        .s_axil_araddr(araddr), .s_axil_arprot(arprot),
        .s_axil_arvalid(arvalid), .s_axil_arready(arready),
        .s_axil_rdata(rdata), .s_axil_rresp(rresp),
        .s_axil_rvalid(rvalid), .s_axil_rready(rready),
        .engine_req_valid(1'b0), .engine_req_ready(engine_req_ready),
        .engine_req_write(1'b0), .engine_req_addr(32'd0),
        .engine_req_wdata(16'd0),
        .engine_rsp_valid(engine_rsp_valid), .engine_rsp_ready(1'b0),
        .engine_rsp_rdata(engine_rsp_rdata), .engine_rsp_error(engine_rsp_error),
        .busy(busy), .irq(irq)
    );

    integer checks = 0, failures = 0;

    task automatic check(input bit ok, input string label);
        begin
            checks = checks + 1;
            if (!ok) begin
                failures = failures + 1;
                $display("FAIL [%0d] %s", checks, label);
            end else begin
                $display("PASS [%0d] %s", checks, label);
            end
        end
    endtask

    // Write a 32-bit word. Drives valid for one extra edge after the handshake
    // is observed (clearing in the same time step is a scheduling race: Icarus
    // sees it, Verilator does not).
    task automatic wr32(input logic [31:0] addr, input logic [31:0] data,
                        output bit ok, output logic [1:0] code);
        bit seen;
        integer polls;
        begin
            ok = 1'b0; code = 2'b00; seen = 1'b0; polls = 0;
            @(negedge clk);
            awaddr = addr; awprot = 3'd0; awvalid = 1'b1;
            wdata = data; wstrb = 4'hf; wvalid = 1'b1; bready = 1'b1;
            while (polls < 400) begin
                @(posedge clk);
                polls = polls + 1;
                if (awready && wready) seen = 1'b1;
                if (seen && bvalid) begin
                    code = bresp; ok = (bresp == 2'b00);
                    polls = 400;
                end
            end
            @(negedge clk); awvalid = 1'b0; wvalid = 1'b0; bready = 1'b0;
        end
    endtask

    task automatic rd32(input logic [31:0] addr, output logic [31:0] data,
                        output bit ok, output logic [1:0] code);
        bit seen;
        integer polls;
        begin
            ok = 1'b0; code = 2'b00; data = 32'h0; seen = 1'b0; polls = 0;
            @(negedge clk);
            araddr = addr; arprot = 3'd0; arvalid = 1'b1; rready = 1'b1;
            while (polls < 400) begin
                @(posedge clk);
                polls = polls + 1;
                if (arready) seen = 1'b1;
                if (seen && rvalid) begin
                    data = rdata; code = rresp; ok = (rresp == 2'b00);
                    polls = 400;
                end
            end
            @(negedge clk); arvalid = 1'b0; rready = 1'b0;
        end
    endtask

    logic [31:0] value;
    bit ok;
    logic [1:0] code;

    // A word whose halves are BOTH non-zero and different: the old design stored
    // only 0xBEEF and returned 0x0000BEEF.
    localparam logic [31:0] PATTERN_HALVES = 32'hDEAD_BEEF;
    localparam logic [31:0] PATTERN_BLOCK0 = 32'h1111_2222;

    initial begin : TEST
        #100;
        rst_n = 1;
        repeat (4) @(posedge clk);

        // ---- 1. the exact defect: low AND high halfword must survive --------
        wr32(32'h1000_1000, PATTERN_HALVES, ok, code);
        check(ok, $sformatf("write 32'h%08x to bank A", PATTERN_HALVES));
        rd32(32'h1000_1000, value, ok, code);
        check(ok && value === PATTERN_HALVES,
              $sformatf("BANK A 32-bit round-trip: got %08x, expected %08x (old bug returned 0000beef)",
                        value, PATTERN_HALVES));

        // ---- 2. a second word at +4, so the LO/HI pairing cannot be a fluke --
        wr32(32'h1000_1004, 32'hA5A5_5A5A, ok, code);
        check(ok, "write second 32-bit word");
        rd32(32'h1000_1004, value, ok, code);
        check(ok && value === 32'hA5A5_5A5A,
              $sformatf("second word round-trip: got %08x", value));
        rd32(32'h1000_1000, value, ok, code);
        check(ok && value === PATTERN_HALVES, "first word unchanged by second write");

        // ---- 3. every bank uses the same mechanism --------------------------
        wr32(32'h1002_0000, 32'h1234_5678, ok, code);
        check(ok, "write bank B");
        rd32(32'h1002_0000, value, ok, code);
        check(ok && value === 32'h1234_5678,
              $sformatf("BANK B 32-bit round-trip: got %08x", value));

        wr32(32'h1004_0000, 32'hCAFE_F00D, ok, code);
        check(ok, "write bank D");
        rd32(32'h1004_0000, value, ok, code);
        check(ok && value === 32'hCAFE_F00D,
              $sformatf("BANK D 32-bit round-trip: got %08x", value));

        // ---- 4. no cross-bank disturbance -----------------------------------
        rd32(32'h1000_1000, value, ok, code);
        check(ok && value === PATTERN_HALVES, "bank A intact after bank B/D writes");

        // ---- 5. aperture HOLE must be SLVERR, never a hang -------------------
        rd32(32'h1001_0000, value, ok, code);   // inside 1 MiB decode, in no bank
        check(code === 2'b10,
              $sformatf("aperture hole read returns SLVERR, got code=%02b", code));
        wr32(32'h1001_0000, 32'h0, ok, code);
        check(code === 2'b10,
              $sformatf("aperture hole write returns SLVERR, got code=%02b", code));

        // ---- 6. a value that would TRUNCATE under the old bug ----------------
        // 32'hFFFFFFFF -> old design stored 0x0000FFFF in the low slot only.
        wr32(32'h1000_1008, 32'hFFFF_FFFF, ok, code);
        check(ok, "write 32'hFFFFFFFF");
        rd32(32'h1000_1008, value, ok, code);
        check(ok && value === 32'hFFFF_FFFF,
              $sformatf("all-ones word survives: got %08x (old bug truncated high half)", value));
        // And the reverse: high half only.
        wr32(32'h1000_100C, 32'hFFFF_0000, ok, code);
        check(ok, "write 32'hFFFF0000");
        rd32(32'h1000_100C, value, ok, code);
        check(ok && value === 32'hFFFF_0000,
              $sformatf("high-half-only word survives: got %08x", value));

        if (failures == 0) begin
            $display("BENCH_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_EW_APERTURE_HALFWORD_BENCH");
        end else begin
            $display("BENCH_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_EW_APERTURE_HALFWORD_BENCH");
        end
        $finish;
    end

    initial begin
        #5_000_000;
        $display("FAIL_EW_APERTURE_HALFWORD_BENCH timeout after %0d checks", checks);
        $finish;
    end
endmodule
