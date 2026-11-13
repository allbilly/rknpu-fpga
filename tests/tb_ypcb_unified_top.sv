// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Mailbox->AXI scaffolding bench for the FINAL-GOAL top `ypcb_unified_top`.
//
// WHAT THIS PROVES (and nothing more): with the real USER2 mailbox transport,
// the real reviewed `rk_jtag_axil_bridge`, and the unified address decode, the
// one unified image reaches EVERY page the final goal needs, distinguishes all
// eight identities, keeps the shared 64 KiB window intact, and fails closed
// (explicit SLVERR) on the deliberate holes -- never silently aliasing a stale
// Image-B address onto the new map. That is the integration contract of the
// merged image. It is NOT a family replay.
//
// This is the sibling of tests/tb_ypcb_merged_top.sv (Image A). Deliberate
// differences:
//   * page identities are read from the UNIFIED map: conv 0x0001_0000,
//     GEMM 0x0001_1000, EW control 0x0002_3000, ew-int 0x0002_4000;
//   * the pooling band is probed at its RELOCATED base 0x0004_0000 (Image B
//     used 0x0001_0000) and its 0x13000-byte span is checked including the
//     last page 0x0005_2000..0x0005_2FFF;
//   * the two sparse apertures are exercised inside their REAL banks
//     (0x1000_1000 A, 0x1002_0000 B, 0x1004_0000 D for EW;
//     0x1100_1000..0x1100_4000 A/B/D/C for ew-int);
//   * the deliberate holes are checked explicitly: 0x0002_1000..0x0002_2FFF
//     (Image B's OLD band range -- must SLVERR, not alias), 0x0001_2000 gap,
//     0x0003_0000, and aperture holes.
//
// Simulation-only glue: tests/merged/merged_primitive_stubs.sv provides the
// Xilinx IBUF/BUFG/BSCANE2 models; this bench forces the BSCANE2 user pins with
// its own TCK/DR signals (tests/host/mailbox_scan.svh, the same shared mailbox
// driver used by tests/tb_ypcb_merged_top.sv and tests/tb_ypcb_jtag_dual.sv).
// Nothing here claims a physical TAP, a real FPGA, or RK silicon behaviour.
//
// Run (from the repo root):
//   iverilog -g2012 -o /tmp/unified.vvp -s tb_ypcb_unified_top \
//       tests/merged/merged_primitive_stubs.sv \
//       $(python3 -c "import tools.merged.vivado_merged_image as t; \
//            print(' '.join(n for n in t.load_spec(profile='unified')['sources']))") \
//       tests/tb_ypcb_unified_top.sv
//   vvp /tmp/unified.vvp
module tb_ypcb_unified_top #(
    // One downstream-error address per run. The reviewed bridge QUARANTINES
    // itself on the first downstream AXI error: it returns exactly one status-7
    // response and then refuses further requests. That is documented, correct
    // behaviour (not a bench bug), so only ONE error transaction can be
    // exercised per session and the quarantine is itself an assertion.
    parameter integer HOLE_INDEX = 0
);
    // ---- unified map (must match fpga/ypcb_unified_top.sv localparams) ----
    localparam logic [31:0] PAGE_RKCV       = 32'h0001_0000;
    localparam logic [31:0] PAGE_RKOP = 32'h0002_0000;

    // EW command bank (not declared below) + the REAL frozen, host-patched
    // command BO staged by tools/merged/stage_ew_page_case.py. The operand
    // banks EW_AP_BANK_A/B/D are declared with the other aperture bases below.
    localparam logic [31:0] EW_CMD_BANK = 32'h100E_0000;
    logic [31:0] ew_cmd_words [0:43];
    initial $readmemh("tests/ew_page_cmd_for_integration.hex", ew_cmd_words);
    localparam logic [31:0] PAGE_RKCM       = 32'h0001_1000;
    localparam logic [31:0] PAGE_RKEW       = 32'h0002_3000;
    localparam logic [31:0] PAGE_RKEI       = 32'h0002_4000;
    localparam logic [31:0] BAND_BASE       = 32'h0004_0000;
    localparam logic [31:0] BAND_LAST_PAGE  = 32'h0005_2000;
    localparam logic [31:0] EW_AP_BANK_A    = 32'h1000_1000;
    localparam logic [31:0] EW_AP_BANK_B    = 32'h1002_0000;
    localparam logic [31:0] EW_AP_BANK_D    = 32'h1004_0000;
    localparam logic [31:0] EWI_AP_BANK_A   = 32'h1100_1000;
    localparam logic [31:0] EWI_AP_BANK_B   = 32'h1100_2000;
    localparam logic [31:0] EWI_AP_BANK_D   = 32'h1100_3000;
    localparam logic [31:0] EWI_AP_BANK_C   = 32'h1100_4000;
    // Identities (PAGE_ID register at offset 0x00 of each control page).
    localparam logic [31:0] ID_RKCV         = 32'h524b_4356;  // "RKCV"
    localparam logic [31:0] ID_RKCM         = 32'h524b_434d;  // "RKCM"
    localparam logic [31:0] ID_RKEW         = 32'h524b_4557;  // "RKEW"
    localparam logic [31:0] ID_RKEI         = 32'h524b_4549;  // "RKEI"
    // The pooling corpus band's per-page identity is NOT the retired stub
    // constant 0x524b5050 ("RKPP"): each of the 19 pages is a distinct real
    // corpus engine. `rtl/ppu/rk_ppu_pool_corpus_case.sv` sets
    // CASE_DEVICE_ID = 0x524b5001 for page 0 ... 0x524b5013 for page 18, i.e.
    // 0x524b5000 + page + 1, and the PROVEN corpus bench asserts exactly that
    // (tests/tb_ypcb_ppu_corpus.sv:234-235). The 0x524b5050 value survives only
    // in a dead `page_id()` helper in fpga/ypcb_image_b_top.sv:186-194 with zero
    // call sites in either top. See
    // build/unified-image/POOL_BAND_FIX_20261112.md section 6.
    function automatic logic [31:0] band_page_id(input int unsigned page);
        band_page_id = 32'h524b_5000 + 32'(page) + 32'd1;
    endfunction

    logic clk = 0;
    always #10 clk = ~clk;   // 20 ns / 50 MHz, the constrained sys_clk

    wire [2:0] leds;

    ypcb_unified_top #(.LED_ACTIVE_LOW(1'b0)) dut (
        .SYS_CLK(clk),
        .led_3bits_tri_o(leds)
    );

    // Simulation-only: drive the BSCANE2 user pins from the local scan driver.
    // The instance names u_mailbox/u_bscan are preserved by the top because the
    // reviewed fpga/host/mailbox_cdc.tcl CDC constraints address them by name.
    logic tck = 0, capture = 0, shift = 0, update = 0, sel = 0, tdi = 0;
    wire tdo = dut.u_bscan.TDO;
    initial begin
        force dut.u_bscan.TCK = tck;
        force dut.u_bscan.CAPTURE = capture;
        force dut.u_bscan.SHIFT = shift;
        force dut.u_bscan.UPDATE = update;
        force dut.u_bscan.SEL = sel;
        force dut.u_bscan.TDI = tdi;
    end

    `include "host/mailbox_scan.svh"

    logic [15:0] sequence_q = 16'h0;
    integer frames = 0;
    integer checks = 0;
    integer page_probes = 0;
    logic [31:0] value;
    logic [511:0] frame_data, readback;

    // One mailbox frame, one transaction; poll for the matching sequence.
    task automatic command(input logic [7:0] opcode, input logic [31:0] address,
                           input logic [511:0] data, input logic [3:0] strobes,
                           output logic [511:0] result,
                           input logic [7:0] status_expected = 0);
        logic [639:0] packet, received;
        integer polls;
        begin
            sequence_q = sequence_q + 1;
            packet = {36'b0, 32'h4f54504a, sequence_q, opcode, strobes,
                      address, data};
            scan_frame(packet, received);
            polls = 0;
            while ((received[567:536] != 32'h4f54504a ||
                    received[535:520] != sequence_q) && polls < 8) begin
                scan_frame(0, received);
                polls = polls + 1;
            end
            if (received[567:536] != 32'h4f54504a ||
                received[535:520] != sequence_q ||
                received[519:512] != status_expected)
                $fatal(1, "UNIFIED frame %0d op=%0d status=%02x expected=%02x addr=%08x magic=%08x seq_got=%04x seq_want=%04x",
                       sequence_q, opcode, received[519:512], status_expected, address,
                       received[567:536], received[535:520], sequence_q);
            result = received[511:0];
            frames = frames + 1;
            checks = checks + 1;
        end
    endtask

    task automatic write_word(input logic [31:0] address, input logic [31:0] data,
                              input logic [7:0] status_expected = 0);
        logic [511:0] unused;
        command(8'd2, address, {480'h0, data}, 4'hf, unused, status_expected);
    endtask

    task automatic read_word(input logic [31:0] address, output logic [31:0] data,
                             input logic [7:0] status_expected = 0);
        logic [511:0] value512;
        command(8'd1, address, 512'h0, 4'hf, value512, status_expected);
        data = value512[31:0];
    endtask

    task automatic write_block(input logic [31:0] address, input logic [511:0] data,
                               input logic [7:0] status_expected = 0);
        logic [511:0] unused;
        command(8'd4, address, data, 4'hf, unused, status_expected);
    endtask

    task automatic read_block(input logic [31:0] address, output logic [511:0] data,
                              input logic [7:0] status_expected = 0);
        command(8'd3, address, 512'h0, 4'hf, data, status_expected);
    endtask

    task automatic expect_word(input logic [31:0] address, input logic [31:0] expected,
                               input string label);
        read_word(address, value);
        if (value !== expected)
            $fatal(1, "UNIFIED %s: address=%08x got=%08x expected=%08x",
                   label, address, value, expected);
        checks = checks + 1;
    endtask

    task automatic expect_block(input logic [31:0] address, input logic [511:0] expected,
                                input string label);
        read_block(address, readback);
        if (readback !== expected)
            $fatal(1, "UNIFIED %s: block at %08x differs (got %0128x expected %0128x)",
                   label, address, readback, expected);
        checks = checks + 1;
    endtask

    // A page answers its identity at offset 0x00 only if the unified decode
    // actually routed the transaction to that page. Reading identity is the
    // cheapest end-to-end proof that base+decode+page-bus+arbiter all agree.
    task automatic probe_identity(input logic [31:0] base, input logic [31:0] id,
                                  input string label);
        read_word(base, value);
        if (value !== id)
            $fatal(1, "UNIFIED page identity %s: base=%08x got=%08x expected=%08x",
                   label, base, value, id);
        page_probes = page_probes + 1;
        checks = checks + 1;
    endtask

    integer i;
    logic [511:0] pattern_a, pattern_b, pattern_c;

    initial begin : TEST
        // The top's startup reset releases after RESET_HOLD_CYCLES (64) SYS_CLK
        // cycles; leave margin before the first JTAG frame.
        repeat (200) @(posedge clk);

        // ---- 1. every control page answers its identity in the UNIFIED map --
        // This is the core integration claim: one image, all engines reachable.
        probe_identity(PAGE_RKCV, ID_RKCV, "conv runtime page (bit1)");
        probe_identity(PAGE_RKCM, ID_RKCM, "GEMM page (bit2)");
        probe_identity(PAGE_RKEW, ID_RKEW, "EW control page (bit4)");
        probe_identity(PAGE_RKEI, ID_RKEI, "ew-int control page (bit6)");
        // The pooling band's 19 pages are DISTINCT real corpus engines with
        // distinct identities (0x524b5001 + page, see band_page_id above), not
        // one re-exported stub ID. Mirrors the proven corpus bench
        // (tests/tb_ypcb_ppu_corpus.sv:234-235). The fix that made the band
        // register-accessible is `page_offset()` in
        // `rtl/ppu/rk_ppu_pool_band_axi.sv`; its band-level proof lives in
        // `build/pool-band-fix/` (19/19 under both simulators, plus a pre-fix
        // negative control that reproduces the bug).
        //
        // ON BY DEFAULT as of 2026-11-12: with the fix in place this bench
        // reports pages=6 checks=53. It was opt-in (`+define+EXPECT_BAND_IDENTITY`)
        // only while the RTL was still broken, so that a pre-fix tree could still
        // run the rest of the bench instead of dying on the first band read.
        // Pass `+define+SKIP_BAND_IDENTITY` to omit it when simulating a
        // pre-fix `rk_ppu_pool_band_axi.sv`.
`ifndef SKIP_BAND_IDENTITY
        probe_identity(BAND_BASE, band_page_id(0), "pool band page 0 (bit3, relocated)");
        probe_identity(BAND_LAST_PAGE, band_page_id(18), "pool band page 18 (last 4 KiB)");
`endif

        // ---- 2. shared 64 KiB window: first and last 64-byte line -----------
        pattern_a = 512'h0123_4567_89ab_cdef_fedc_ba98_7654_3210_dead_beef_0bad_f00d_1357_9bdf_2468_ace0;
        pattern_b = 512'hfeed_face_cafe_babe_0011_2233_4455_6677_8899_aabb_ccdd_eeff_1020_3040_5060_7080;
        write_block(32'h0000_0000, pattern_a);
        expect_block(32'h0000_0000, pattern_a, "window first line");
        write_block(32'h0000_FFC0, pattern_b);
        expect_block(32'h0000_FFC0, pattern_b, "window last line");
        write_word(32'h0000_FFF8, 32'hCAFE_BABE);
        expect_word(32'h0000_FFF8, 32'hCAFE_BABE, "window last word");

        // ---- 3. sparse aperture REAL banks are addressable -------------------
        // Each aperture decodes 1 MiB but only its captured banks are physical;
        // a read/write inside a bank must round-trip, proving the bank mux works
        // in the unified image.
        //
        // EW-APERTURE HALFWORD DEFECT: **FIXED 2026-11-12.**
        // The defect below used to be real: `rk_ew_aperture` drove the per-bank
        // `rk_bram` with `hwdata_q[15:0]` and an unchanged address, so it did
        // ONE 16-bit halfword transaction per 32-bit AXI beat and SILENTLY
        // DISCARDED the high halfword. It now instantiates the reviewed
        // `rk_axil_mem_bridge` per bank (mirroring the proven ew-int aperture),
        // and a 32-bit word round-trips intact -- proven 16/16 in both
        // simulators by tests/merged/test_ew_aperture_halfword.py, including
        // 32'hDEADBEEF (the old design returned 0x0000BEEF).
        //
        // The probes below are still written with distinct low halfwords, but
        // that is now a convenience, not a contract limitation. A full 32-bit
        // pattern is asserted by the dedicated gate.
        pattern_c = 512'h1111_2222_3333_4444_5555_6666_7777_8888_9999_aaaa_bbbb_cccc_dddd_eeee_ffff_0001;
        // Halfword-safe probes (each 16-bit halfword is a complete word to the
        // aperture, and every 32-bit word carries only its low halfword).
        write_word(EW_AP_BANK_A, 32'h0000_BEEF);
        expect_word(EW_AP_BANK_A, 32'h0000_BEEF, "EW aperture bank A low halfword");
        write_word(EW_AP_BANK_B, 32'h0000_CAFE);
        expect_word(EW_AP_BANK_B, 32'h0000_CAFE, "EW aperture bank B low halfword");
        write_word(EW_AP_BANK_D, 32'h0000_F00D);
        expect_word(EW_AP_BANK_D, 32'h0000_F00D, "EW aperture bank D low halfword");

        // ew-int aperture: full 32-bit round-trip IS expected (real bridge).
        write_block(EWI_AP_BANK_A, pattern_b);
        expect_block(EWI_AP_BANK_A, pattern_b, "ew-int aperture bank A");
        write_block(EWI_AP_BANK_B, pattern_c);
        expect_block(EWI_AP_BANK_B, pattern_c, "ew-int aperture bank B");
        write_block(EWI_AP_BANK_D, ~pattern_b);
        expect_block(EWI_AP_BANK_D, ~pattern_b, "ew-int aperture bank D");
        write_block(EWI_AP_BANK_C, ~pattern_a);
        expect_block(EWI_AP_BANK_C, ~pattern_a, "ew-int aperture bank C");

        // ---- 4. page isolation: writes land only on the addressed page ------
        write_word(PAGE_RKCM + 32'h18, 32'h1111_2222);          // GEMM JOB_TAG
        expect_word(PAGE_RKCM + 32'h18, 32'h1111_2222, "GEMM JOB_TAG round-trip");
        expect_word(PAGE_RKCV + 32'h00, ID_RKCV, "conv page not aliased by GEMM write");
        // A write to one aperture bank must not disturb a neighbouring bank.
        expect_word(EW_AP_BANK_A, 32'h0000_BEEF, "EW bank A survives bank D write");
        expect_block(EWI_AP_BANK_A, pattern_b, "ew-int bank A survives other writes");

        // ---- 4b. the OP-DISPATCH page ("RKOP") is reachable and real ------
        // This is the goal's central requirement made observable through the
        // REAL JTAG transport in the REAL top: a descriptor page exists, the
        // hardware -- not the host's address -- decides which engine runs.
        write_word(PAGE_RKOP + 32'h10, 32'd3);        // OP = EW-FP16
        expect_word(PAGE_RKOP + 32'h10, 32'd3, "RKOP descriptor OP round-trip");
        write_word(PAGE_RKOP + 32'h14, 32'h1000_1000); // CMD_ADDR
        expect_word(PAGE_RKOP + 32'h14, 32'h1000_1000, "RKOP CMD_ADDR round-trip");
        write_word(PAGE_RKOP + 32'h18, 32'd22);        // CMD_AMOUNT (QWORDs)
        expect_word(PAGE_RKOP + 32'h18, 32'd22, "RKOP CMD_AMOUNT round-trip");
        write_word(PAGE_RKOP + 32'h1c, 32'hD15C_0001); // TAG
        expect_word(PAGE_RKOP + 32'h1c, 32'hD15C_0001, "RKOP TAG round-trip");
        // A descriptor naming an OP this build cannot route must be refused
        // explicitly, and must not disturb the engines (fail-closed).
        write_word(PAGE_RKOP + 32'h10, 32'd7);        // OP 7 = undefined
        write_word(PAGE_RKOP + 32'h0c, 32'd1);        // SUBMIT -> must refuse
        read_word(PAGE_RKOP + 32'h28, value);          // RESULT_CODE
        expect_word(PAGE_RKOP + 32'h28, 32'h01,
                    "RKOP refuses an undefined OP with code 0x01");
        expect_word(PAGE_RKCV + 32'h00, ID_RKCV, "conv page not started by refused submit");

        // ---- 4c. ONE DESCRIPTOR RUNS A JOB THROUGH THE WHOLE IMAGE --------
        // This is the goal's central claim, exercised end-to-end through the
        // REAL JTAG transport in the REAL unified top:
        //   host writes ONE descriptor to RKOP
        //     -> rk_op_dispatch decodes OP and routes to the EW slot
        //     -> rk_op_dispatch_sequencer writes the EW page's own 4 registers
        //     -> rk_ew_axi -> bridge -> aperture -> banks -> EW engine
        //   -> the engine writes 9.0 into bank D, which the host reads back.
        //
        // Stage the tiny FP16 ADD job: a=1.0 (0x3c00), b=8.0 (0x4800),
        // expected 9.0 (0x4880). Operands are the low halfwords of the first
        // word of bank A and bank B; the command BO is the real frozen stream.
        write_word(EW_AP_BANK_A, 32'h0000_3C00);       // a[0]   = 1.0
        write_word(EW_AP_BANK_B, 32'h0000_4800);       // b[0]   = 8.0
        // Command BO: 22 QWORDs = 44 32-bit words, staged as 64-bit blocks
        // through the mailbox. `ew_cmd_words` is `$readmemh`d from the real
        // host-patched capture (tests/ew_page_cmd_for_integration.hex).
        begin : STAGE_CMD
            integer k, j;
            logic [511:0] line;
            // BLOCK staging: 16 words per mailbox frame instead of one, because a
            // word-per-frame loop costs 44 extra frames (~45 min of simulation
            // here) and this bench already needs ~45. The command QWORDs still
            // land verbatim: block writes are 64-byte line writes to consecutive
            // addresses, which is exactly what the aperture host port does.
            for (k = 0; k < 48; k = k + 16) begin
                line = 512'h0;
                for (j = 0; j < 16; j = j + 1)
                    if ((k + j) < 44) line[j*32 +: 32] = ew_cmd_words[k + j];
                write_block(EW_CMD_BANK + 32'(k * 4), line);
            end
        end
        // One descriptor: OP=EW-FP16, CMD_ADDR=command bank, CMD_AMOUNT=22 QWORDs.
        write_word(PAGE_RKOP + 32'h10, 32'd3);
        write_word(PAGE_RKOP + 32'h14, EW_CMD_BANK);
        write_word(PAGE_RKOP + 32'h18, 32'd22);
        write_word(PAGE_RKOP + 32'h1c, 32'hD15C_0002);
        write_word(PAGE_RKOP + 32'h0c, 32'd1);         // SUBMIT
        // Wait for the dispatcher to report completion (it exposes STATUS at
        // +0x08; bit5 = done). Poll a bounded number of frames.
        begin : WAIT_DISP
            integer tries;
            logic [31:0] st;
            tries = 0;
            read_word(PAGE_RKOP + 32'h08, st);
            while ((st[5] == 1'b0) && (tries < 120)) begin
                read_word(PAGE_RKOP + 32'h08, st);
                tries = tries + 1;
            end
            if (st[5] !== 1'b1)
                $fatal(1, "UNIFIED dispatch did not complete: STATUS=%08x after %0d polls",
                       st, tries);
            checks = checks + 1;
        end
        // The dispatched job must have completed cleanly...
        expect_word(PAGE_RKOP + 32'h28, 32'h0, "dispatched EW job RESULT_CODE=0");
        expect_word(PAGE_RKOP + 32'h20, 32'hD15C_0002,
                    "dispatched job echoes the descriptor TAG");
        expect_word(PAGE_RKOP + 32'h2C, 32'h2,
                    "dispatched job reports engine slot 2 (EW)");
        // ...and the ENGINE must have produced 9.0.
        expect_word(EW_AP_BANK_D, 32'h0000_4880,
                    "dispatched job wrote 9.0 (0x4880) into the destination bank");

        // ---- 5. deliberate holes must SLVERR, never alias ------------------
        // 0x0002_0000..0x0002_2FFF is Image B's OLD pooling-band range. A stale
        // Image-B driver would point here; it MUST fail closed rather than
        // silently landing on the conv/GEMM/EW pages that now sit nearby.
        // Exactly one hole per session because the bridge quarantines on the
        // first downstream error; the quarantine is asserted in section 6.
        // CHANGED 2026-11-12: 0x0002_0000 is NO LONGER a hole. It is now the
        // op-dispatch command page ("RKOP"), which the unified top's own address
        // map had already reserved for it. The address is still fail-closed for
        // everything else -- 0x0002_1000..0x0002_2FFF below remains SLVERR --
        // but a descriptor written at 0x0002_0000 now legitimately succeeds, so
        // asserting SLVERR there would be asserting that the dispatcher does not
        // exist. Hole 0 therefore probes the STILL-open part of the old band.
        case (HOLE_INDEX)
            0: read_word(32'h0002_2000, value, 8'd7);   // still-hole inside old band
            1: read_word(32'h0002_2FFC, value, 8'd7);   // OLD band last word (word-aligned)
            2: read_word(32'h0001_2000, value, 8'd7);   // gap between conv and GEMM pages
            3: read_word(32'h0003_0000, value, 8'd7);   // unused low window
            4: read_word(32'h1000_0000, value, 8'd7);   // EW aperture hole (bank A starts +0x1000)
            5: read_word(32'h1100_0000, value, 8'd7);   // ew-int aperture hole
            6: write_word(32'h000F_FFFC, 32'h0, 8'd7);  // low page space hole
            default: $fatal(1, "UNIFIED invalid HOLE_INDEX %0d", HOLE_INDEX);
        endcase

        // ---- 6. the bridge is quarantined: a new sequence gets no response --
        sequence_q = sequence_q + 1;
        scan_frame({36'b0, 32'h4f54504a, sequence_q, 8'd1, 4'hf,
                    PAGE_RKCV, 512'h0}, readback);
        if (readback[567:536] === 32'h4f54504a &&
            readback[535:520] === sequence_q)
            $fatal(1, "UNIFIED bridge recovered instead of staying quarantined");
        // The fault is visible on the LED outputs (polarity 0 => active high).
        if (leds[0] !== 1'b1 && leds[1] !== 1'b1)
            $fatal(1, "UNIFIED bridge fault not visible on the LEDs");
        checks = checks + 1;

        $display("PASS YPCB_UNIFIED_SCAFFOLD pages=%0d hole=%0d frames=%0d checks=%0d",
                 page_probes, HOLE_INDEX, frames, checks);
        $finish;
    end

    // Watchdog. Each mailbox frame is 640 JTAG scan cycles; this bench issues
    // ~40 frames per run. Observed Image-A sibling runs are ~1-2 min wall for
    // ~6.2 ms simulated, so allow a wide margin well above that.
    initial begin
        #80_000_000;   // 80 ms simulated
        $fatal(1, "UNIFIED timeout after %0d checks", checks);
    end
endmodule
