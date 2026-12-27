// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Mailbox->AXI scaffolding bench for the FINAL-GOAL top `ypcb_unified_top`.
//
// WHAT THIS PROVES (and nothing more): with the real USER2 mailbox transport,
// the real reviewed `rk_jtag_axil_bridge`, and the unified address decode, the
// one unified image reaches EVERY page the final goal needs, checks the engine
// identities and RKOP path, keeps the shared 64 KiB window intact, and fails closed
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
//   * RKOP is active at 0x0002_0000; the old band remainder
//     0x0002_1000..0x0002_2FFF and 0x0001_2000 gap,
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
    logic [31:0] ew_fdiv_cmd_words [0:43];
    logic [31:0] ewint_cmd_words [0:35];
    logic [31:0] ewint_a_words [0:1023];
    logic [31:0] ewint_b_words [0:1023];
    logic [31:0] ewint_expected_words [0:15];
    logic [31:0] ewint_mask_words [0:15];
    // Shared staging arrays for the optional raw conv -> pool -> GEMM sequence.
    // One array set is reused only after the previous engine has completed.
    logic [32767:0] mix_input_words;
    logic [32767:0] mix_second_words;
    logic [32767:0] mix_command_words;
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
    // These are the pinned, source-relocated BO placements for the three
    // optional mixed-family fixtures. The Python runner checks each against
    // its job/manifest declarations before invoking this simulation.
    localparam logic [31:0] MIX_CONV_INPUT  = 32'h0000_1000;
    localparam logic [31:0] MIX_CONV_WEIGHT = 32'h0000_2000;
    localparam logic [31:0] MIX_CONV_OUTPUT = 32'h0000_3000;
    localparam logic [31:0] MIX_CONV_COMMAND = 32'h0000_9000;
    localparam logic [31:0] MIX_POOL_INPUT  = 32'h0000_1000;
    localparam logic [31:0] MIX_POOL_OUTPUT = 32'h0000_2000;
    localparam logic [31:0] MIX_POOL_COMMAND = 32'h0000_0000;
    localparam logic [31:0] MIX_GEMM_INPUT  = 32'h0000_1000;
    localparam logic [31:0] MIX_GEMM_WEIGHT = 32'h0000_2000;
    localparam logic [31:0] MIX_GEMM_OUTPUT = 32'h0000_3000;
    localparam logic [31:0] MIX_GEMM_COMMAND = 32'h0000_0000;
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
            if ($test$plusargs("SCAFFOLD_PROGRESS")) begin
                $display("UNIFIED completed frame=%0d time=%0t", frames, $time);
                $fflush();
            end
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

    task automatic load_mix_words(input string filename,
                                  output integer count,
                                  inout logic [32767:0] words);
        integer fd, got;
        logic [31:0] word;
        begin
            count = 0;
            fd = $fopen(filename, "r");
            if (fd == 0) $fatal(1, "UNIFIED mix cannot open %s", filename);
            while (count < 1024) begin
                got = $fscanf(fd, "%h\n", word);
                if (got != 1) break;
                words[count*32 +: 32] = word;
                count = count + 1;
            end
            $fclose(fd);
        end
    endtask

    task automatic stage_mix_words(input logic [31:0] base,
                                   input integer count,
                                   input logic [32767:0] words);
        integer first, lane, remaining;
        logic [511:0] block;
        begin
            for (first = 0; first < count; first = first + 16) begin
                remaining = count - first;
                if (remaining >= 16) begin
                    block = '0;
                    for (lane = 0; lane < 16; lane = lane + 1)
                        block[lane*32 +: 32] = words[(first + lane)*32 +: 32];
                    write_block(base + 32'(first * 4), block);
                end else begin
                    for (lane = 0; lane < remaining; lane = lane + 1)
                        write_word(base + 32'((first + lane) * 4),
                                   words[(first + lane)*32 +: 32]);
                end
            end
        end
    endtask

    task automatic dump_mix_output(input string filename,
                                   input logic [31:0] base,
                                   input integer bytes);
        integer fd, offset, lane;
        logic [511:0] block;
        begin
            if ((bytes % 64) != 0)
                $fatal(1, "UNIFIED mix dump length %0d is not a mailbox block multiple", bytes);
            fd = $fopen(filename, "w");
            if (fd == 0) $fatal(1, "UNIFIED mix cannot create %s", filename);
            for (offset = 0; offset < bytes; offset = offset + 64) begin
                read_block(base + 32'(offset), block);
                for (lane = 0; lane < 16; lane = lane + 1)
                    $fdisplay(fd, "%08x", block[lane*32 +: 32]);
            end
            $fclose(fd);
            checks = checks + 1;
        end
    endtask

    task automatic mix_submit(input logic [31:0] op,
                              input logic [31:0] command_base,
                              input logic [31:0] qwords,
                              input logic [31:0] tag,
                              input logic [31:0] engine_slot,
                              input string label);
        integer cycles;
        begin
            // Every mixed job explicitly ACKs the prior result before the next
            // raw descriptor is installed. This exercises the same dispatcher
            // instance, not merely repeated transactions against idle pages.
            write_word(PAGE_RKOP + 32'h0c, 32'd2);
            write_word(PAGE_RKOP + 32'h10, op);
            write_word(PAGE_RKOP + 32'h14, command_base);
            write_word(PAGE_RKOP + 32'h18, qwords);
            write_word(PAGE_RKOP + 32'h1c, tag);
            write_word(PAGE_RKOP + 32'h0c, 32'd1);
            cycles = 0;
            while ((dut.disp_done !== 1'b1) && (dut.disp_error !== 1'b1) &&
                   (cycles < (1 << 20))) begin
                @(posedge clk);
                cycles = cycles + 1;
            end
            if (dut.disp_done !== 1'b1 || dut.disp_error !== 1'b0)
                $fatal(1, "UNIFIED mix %s dispatch timeout/error after %0d cycles code=%02x",
                       label, cycles, dut.disp_error_code);
            expect_word(PAGE_RKOP + 32'h28, 32'd0,
                        $sformatf("%s RESULT_CODE", label));
            expect_word(PAGE_RKOP + 32'h20, tag,
                        $sformatf("%s RESULT_TAG", label));
            expect_word(PAGE_RKOP + 32'h24, 32'd1,
                        $sformatf("%s RESULT_TASKS", label));
            expect_word(PAGE_RKOP + 32'h2c, engine_slot,
                        $sformatf("%s RESULT_ENGINE", label));
            $display("PASS YPCB_UNIFIED_MIX op=%0d slot=%0d tag=%08x cycles=%0d",
                     op, engine_slot, tag, cycles);
        end
    endtask

    task automatic fill_mix_canary(input logic [31:0] base,
                                   input logic [31:0] canary);
        integer lane;
        logic [511:0] block;
        begin
            for (lane = 0; lane < 16; lane = lane + 1)
                block[lane*32 +: 32] = canary;
            for (lane = 0; lane < 4096; lane = lane + 64)
                write_block(base + 32'(lane), block);
            checks = checks + 1;
        end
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
    integer has_fdiv_cmd;
    integer fdiv_k, fdiv_j;
    string fdiv_cmd_file;
    integer has_ewint_cmd, has_ewint_a, has_ewint_b;
    integer has_ewint_expected, has_ewint_mask;
    integer ewint_k, ewint_j, ewint_asserted_bytes;
    integer mix_input_count, mix_second_count, mix_command_count;
    string ewint_cmd_file, ewint_a_file, ewint_b_file;
    string ewint_expected_file, ewint_mask_file;
    integer mix_conv_args, mix_pool_args, mix_gemm_args;
    string mix_conv_input_file, mix_conv_weight_file;
    string mix_conv_command_file, mix_conv_output_file;
    string mix_pool_input_file, mix_pool_out_init_file;
    string mix_pool_command_file, mix_pool_output_file;
    string mix_gemm_input_file, mix_gemm_weight_file;
    string mix_gemm_command_file, mix_gemm_output_file;
    string mix_gemm_repeat_output_file;
    string mixed_progress = "startup";
    logic [511:0] pattern_a, pattern_b, pattern_c;
    logic [511:0] fdiv_a_line, fdiv_b_line, fdiv_result;
    logic [511:0] ewint_a_line, ewint_b_line, ewint_output_line;
    logic [511:0] ewint_expected_line, ewint_mask_line;

    initial begin : TEST
        // The top's startup reset releases after RESET_HOLD_CYCLES (64) SYS_CLK
        // cycles; leave margin before the first JTAG frame.
        repeat (200) @(posedge clk);
        has_fdiv_cmd = $value$plusargs("FDIV_CMD_FILE=%s", fdiv_cmd_file);
        if (has_fdiv_cmd) $readmemh(fdiv_cmd_file, ew_fdiv_cmd_words);
        has_ewint_cmd = $value$plusargs("EWINT_CMD_FILE=%s", ewint_cmd_file);
        has_ewint_a = $value$plusargs("EWINT_A_FILE=%s", ewint_a_file);
        has_ewint_b = $value$plusargs("EWINT_B_FILE=%s", ewint_b_file);
        has_ewint_expected = $value$plusargs(
            "EWINT_EXPECTED_FILE=%s", ewint_expected_file);
        has_ewint_mask = $value$plusargs("EWINT_MASK_FILE=%s", ewint_mask_file);
        if ((has_ewint_cmd + has_ewint_a + has_ewint_b +
             has_ewint_expected + has_ewint_mask) != 0 &&
            (has_ewint_cmd + has_ewint_a + has_ewint_b +
             has_ewint_expected + has_ewint_mask) != 5)
            $fatal(1, "EWINT test requires command, A, B, expected and mask files together");

        // Optional mixed-family run keeps one compiled unified top alive while
        // the same raw-command boundary is rearmed across conv -> fixed pool
        // page 0 -> GEMM. The page-0 case is explicit; no descriptor selector
        // is inferred for any other pooling page.
        mix_conv_args = 0;
        mix_conv_args = mix_conv_args +
            $value$plusargs("MIX_CONV_INPUT=%s", mix_conv_input_file);
        mix_conv_args = mix_conv_args +
            $value$plusargs("MIX_CONV_WEIGHT=%s", mix_conv_weight_file);
        mix_conv_args = mix_conv_args +
            $value$plusargs("MIX_CONV_COMMAND=%s", mix_conv_command_file);
        mix_conv_args = mix_conv_args +
            $value$plusargs("MIX_CONV_OUTPUT=%s", mix_conv_output_file);
        mix_pool_args = 0;
        mix_pool_args = mix_pool_args +
            $value$plusargs("MIX_POOL_INPUT=%s", mix_pool_input_file);
        mix_pool_args = mix_pool_args +
            $value$plusargs("MIX_POOL_OUT_INIT=%s", mix_pool_out_init_file);
        mix_pool_args = mix_pool_args +
            $value$plusargs("MIX_POOL_COMMAND=%s", mix_pool_command_file);
        mix_pool_args = mix_pool_args +
            $value$plusargs("MIX_POOL_OUTPUT=%s", mix_pool_output_file);
        mix_gemm_args = 0;
        mix_gemm_args = mix_gemm_args +
            $value$plusargs("MIX_GEMM_INPUT=%s", mix_gemm_input_file);
        mix_gemm_args = mix_gemm_args +
            $value$plusargs("MIX_GEMM_WEIGHT=%s", mix_gemm_weight_file);
        mix_gemm_args = mix_gemm_args +
            $value$plusargs("MIX_GEMM_COMMAND=%s", mix_gemm_command_file);
        mix_gemm_args = mix_gemm_args +
            $value$plusargs("MIX_GEMM_OUTPUT=%s", mix_gemm_output_file);
        mix_gemm_args = mix_gemm_args +
            $value$plusargs("MIX_GEMM_REPEAT_OUTPUT=%s", mix_gemm_repeat_output_file);
        if ((mix_conv_args + mix_pool_args + mix_gemm_args) != 0 &&
            (mix_conv_args != 4 || mix_pool_args != 4 || mix_gemm_args != 5))
            $fatal(1, "mixed replay requires complete conv, pool and GEMM file sets");
        if ((mix_conv_args + mix_pool_args + mix_gemm_args) != 0 &&
            (!has_fdiv_cmd || !has_ewint_cmd))
            $fatal(1, "mixed family replay also requires FDIV and ew-int fixtures");
        if (has_ewint_cmd) begin
            $readmemh(ewint_cmd_file, ewint_cmd_words);
            $readmemh(ewint_a_file, ewint_a_words);
            $readmemh(ewint_b_file, ewint_b_words);
            $readmemh(ewint_expected_file, ewint_expected_words);
            $readmemh(ewint_mask_file, ewint_mask_words);
        end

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

        // Optional second descriptor: route the real captured FDIV command
        // stream through RKOP op=5, ACK/rearm the prior result, and launch the
        // same EW page through slot 5. The fixture supplies the command QWORDs;
        // this directed input pattern (1.0 / 8.0) is initialized through the
        // real aperture host port and has the exact binary16 result 0.125.
        // This is a bounded top-level dispatch/rearm smoke, not corpus coverage.
        if (has_fdiv_cmd) begin : FDIV_REARM
            fdiv_a_line = '0;
            fdiv_b_line = '0;
            for (fdiv_j = 0; fdiv_j < 32; fdiv_j = fdiv_j + 1) begin
                fdiv_a_line[fdiv_j*16 +: 16] = 16'h3c00;
                fdiv_b_line[fdiv_j*16 +: 16] = 16'h4800;
            end
            write_block(EW_AP_BANK_A, fdiv_a_line);
            write_block(EW_AP_BANK_B, fdiv_b_line);
            for (fdiv_k = 0; fdiv_k < 48; fdiv_k = fdiv_k + 16) begin
                pattern_c = '0;
                for (fdiv_j = 0; fdiv_j < 16; fdiv_j = fdiv_j + 1)
                    if ((fdiv_k + fdiv_j) < 44)
                        pattern_c[fdiv_j*32 +: 32] =
                            ew_fdiv_cmd_words[fdiv_k + fdiv_j];
                write_block(EW_CMD_BANK + 32'(fdiv_k * 4), pattern_c);
            end

            write_word(PAGE_RKOP + 32'h0c, 32'd2);  // ACK the prior ADD result
            write_word(PAGE_RKOP + 32'h10, 32'd5);  // FDIV op
            write_word(PAGE_RKOP + 32'h14, EW_CMD_BANK);
            write_word(PAGE_RKOP + 32'h18, 32'd22);
            write_word(PAGE_RKOP + 32'h1c, 32'hD15C_0003);
            write_word(PAGE_RKOP + 32'h0c, 32'd1);  // submit/rearm
            begin : WAIT_FDIV
                integer tries;
                logic [31:0] st;
                tries = 0;
                read_word(PAGE_RKOP + 32'h08, st);
                while ((st[5] == 1'b0) && (tries < 120)) begin
                    read_word(PAGE_RKOP + 32'h08, st);
                    tries = tries + 1;
                end
                if (st[5] !== 1'b1)
                    $fatal(1, "UNIFIED FDIV dispatch did not complete: STATUS=%08x",
                           st);
            end
            expect_word(PAGE_RKOP + 32'h28, 32'h0,
                        "rearmed FDIV descriptor RESULT_CODE=0");
            expect_word(PAGE_RKOP + 32'h20, 32'hD15C_0003,
                        "rearmed FDIV descriptor echoes TAG");
            expect_word(PAGE_RKOP + 32'h2c, 32'd5,
                        "FDIV descriptor reports engine slot 5");
            read_block(EW_AP_BANK_D, fdiv_result);
            if (fdiv_result[127:0] !==
                128'h3000_3000_3000_3000_3000_3000_3000_3000)
                $fatal(1, "UNIFIED FDIV outputs %032x, expected eight 0.125 halfs",
                       fdiv_result[127:0]);
            read_block(EW_AP_BANK_A, readback);
            if (readback !== fdiv_a_line)
                $fatal(1, "UNIFIED FDIV modified input A");
            read_block(EW_AP_BANK_B, readback);
            if (readback !== fdiv_b_line)
                $fatal(1, "UNIFIED FDIV modified input B");
            checks = checks + 1;
            $display("PASS YPCB_UNIFIED_FDIV_REARM op=5 slot=5 qwords=22 outputs=8");
        end

        // Optional captured ew-int descriptor, dispatched by the same real
        // unified top after the FP16/FDIV sequence. The stager supplies the raw
        // patched 18-QWORD command and unchanged fixture BO words; the host
        // writes the first physical input line through the real EW-int aperture.
        // This checks descriptor routing to slot 3 and the source-declared 16
        // asserted output bytes under the fixture's full-BO byte mask.
        if (has_ewint_cmd) begin : EWINT_DISPATCH
            ewint_a_line = '0;
            ewint_b_line = '0;
            ewint_expected_line = '0;
            ewint_mask_line = '0;
            for (ewint_j = 0; ewint_j < 16; ewint_j = ewint_j + 1) begin
                ewint_a_line[ewint_j*32 +: 32] = ewint_a_words[ewint_j];
                ewint_b_line[ewint_j*32 +: 32] = ewint_b_words[ewint_j];
                ewint_expected_line[ewint_j*32 +: 32] =
                    ewint_expected_words[ewint_j];
                ewint_mask_line[ewint_j*32 +: 32] = ewint_mask_words[ewint_j];
            end
            write_block(EWI_AP_BANK_A, ewint_a_line);
            write_block(EWI_AP_BANK_B, ewint_b_line);
            for (ewint_k = 0; ewint_k < 48; ewint_k = ewint_k + 16) begin
                pattern_c = '0;
                for (ewint_j = 0; ewint_j < 16; ewint_j = ewint_j + 1)
                    if ((ewint_k + ewint_j) < 36)
                        pattern_c[ewint_j*32 +: 32] =
                            ewint_cmd_words[ewint_k + ewint_j];
                write_block(EWI_AP_BANK_C + 32'(ewint_k * 4), pattern_c);
            end

            write_word(PAGE_RKOP + 32'h0c, 32'd2);  // ACK preceding FDIV result
            write_word(PAGE_RKOP + 32'h10, 32'd4);  // EW-int op
            write_word(PAGE_RKOP + 32'h14, EWI_AP_BANK_C);
            write_word(PAGE_RKOP + 32'h18, 32'd18);
            write_word(PAGE_RKOP + 32'h1c, 32'hD15C_0004);
            write_word(PAGE_RKOP + 32'h0c, 32'd1);  // submit/rearm
            begin : WAIT_EWINT
                integer tries;
                logic [31:0] st;
                tries = 0;
                read_word(PAGE_RKOP + 32'h08, st);
                while ((st[5] == 1'b0) && (tries < 120)) begin
                    read_word(PAGE_RKOP + 32'h08, st);
                    tries = tries + 1;
                end
                if (st[5] !== 1'b1)
                    $fatal(1, "UNIFIED ew-int dispatch did not complete: STATUS=%08x",
                           st);
            end
            expect_word(PAGE_RKOP + 32'h28, 32'h0,
                        "rearmed ew-int descriptor RESULT_CODE=0");
            expect_word(PAGE_RKOP + 32'h20, 32'hD15C_0004,
                        "rearmed ew-int descriptor echoes TAG");
            expect_word(PAGE_RKOP + 32'h2c, 32'd3,
                        "ew-int descriptor reports engine slot 3");
            read_block(EWI_AP_BANK_D, ewint_output_line);
            ewint_asserted_bytes = 0;
            for (ewint_j = 0; ewint_j < 64; ewint_j = ewint_j + 1) begin
                if (ewint_mask_line[ewint_j*8 +: 8] != 8'h00) begin
                    ewint_asserted_bytes = ewint_asserted_bytes + 1;
                    if (ewint_output_line[ewint_j*8 +: 8] !==
                        ewint_expected_line[ewint_j*8 +: 8])
                        $fatal(1, "UNIFIED ew-int output byte %0d got=%02x expected=%02x mask=%02x",
                               ewint_j, ewint_output_line[ewint_j*8 +: 8],
                               ewint_expected_line[ewint_j*8 +: 8],
                               ewint_mask_line[ewint_j*8 +: 8]);
                end
            end
            if (ewint_asserted_bytes != 16)
                $fatal(1, "EWINT fixture mask asserted %0d bytes, expected 16",
                       ewint_asserted_bytes);
            read_block(EWI_AP_BANK_A, readback);
            if (readback !== ewint_a_line)
                $fatal(1, "UNIFIED ew-int modified input A");
            read_block(EWI_AP_BANK_B, readback);
            if (readback !== ewint_b_line)
                $fatal(1, "UNIFIED ew-int modified input B");
            checks = checks + 1;
            $display("PASS YPCB_UNIFIED_EWINT_DISPATCH op=4 slot=3 qwords=18 asserted_bytes=%0d",
                     ewint_asserted_bytes);
        end

        // Same compiled unified top and same RKOP sequencer, after EW ADD ->
        // FDIV -> ew-int have already completed. The sequence deliberately
        // reuses low-memory BO bases only after each preceding job has ended;
        // source QWORDs are staged as-is after the declared address patches.
        if (mix_conv_args + mix_pool_args + mix_gemm_args != 0) begin : MIXED_TOP
            mixed_progress = "conv staging";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            load_mix_words(mix_conv_input_file, mix_input_count, mix_input_words);
            load_mix_words(mix_conv_weight_file, mix_second_count, mix_second_words);
            load_mix_words(mix_conv_command_file, mix_command_count, mix_command_words);
            if (mix_input_count != 128 || mix_second_count != 64 ||
                mix_command_count != 104)
                $fatal(1, "UNIFIED mix conv pinned lengths changed: input=%0d weight=%0d command=%0d",
                       mix_input_count, mix_second_count, mix_command_count);
            stage_mix_words(MIX_CONV_INPUT, mix_input_count, mix_input_words);
            stage_mix_words(MIX_CONV_WEIGHT, mix_second_count, mix_second_words);
            stage_mix_words(MIX_CONV_COMMAND, mix_command_count, mix_command_words);
            mixed_progress = "conv dispatch";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            mix_submit(32'd0, MIX_CONV_COMMAND, 32'd52, 32'hC04C_0011,
                       32'd0, "mixed conv");
            mixed_progress = "conv full-BO readback";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            dump_mix_output(mix_conv_output_file, MIX_CONV_OUTPUT, 4096);

            mixed_progress = "pool staging";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            load_mix_words(mix_pool_input_file, mix_input_count, mix_input_words);
            load_mix_words(mix_pool_out_init_file, mix_second_count, mix_second_words);
            load_mix_words(mix_pool_command_file, mix_command_count, mix_command_words);
            if (mix_input_count != 1024 || mix_second_count != 1024 ||
                mix_command_count != 56)
                $fatal(1, "UNIFIED mix pool page-0 pinned lengths changed: input=%0d out_init=%0d command=%0d",
                       mix_input_count, mix_second_count, mix_command_count);
            stage_mix_words(MIX_POOL_INPUT, mix_input_count, mix_input_words);
            stage_mix_words(MIX_POOL_OUTPUT, mix_second_count, mix_second_words);
            stage_mix_words(MIX_POOL_COMMAND, mix_command_count, mix_command_words);
            mixed_progress = "pool dispatch";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            mix_submit(32'd1, MIX_POOL_COMMAND, 32'd28, 32'hB001_0011,
                       32'd4, "mixed fixed pool page 0");
            mixed_progress = "pool full-BO readback";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            dump_mix_output(mix_pool_output_file, MIX_POOL_OUTPUT, 4096);

            mixed_progress = "GEMM staging";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            load_mix_words(mix_gemm_input_file, mix_input_count, mix_input_words);
            load_mix_words(mix_gemm_weight_file, mix_second_count, mix_second_words);
            load_mix_words(mix_gemm_command_file, mix_command_count, mix_command_words);
            if (mix_input_count != 1024 || mix_second_count != 1024 ||
                mix_command_count != 100)
                $fatal(1, "UNIFIED mix GEMM pinned lengths changed: input=%0d weight=%0d command=%0d",
                       mix_input_count, mix_second_count, mix_command_count);
            stage_mix_words(MIX_GEMM_INPUT, mix_input_count, mix_input_words);
            stage_mix_words(MIX_GEMM_WEIGHT, mix_second_count, mix_second_words);
            stage_mix_words(MIX_GEMM_COMMAND, mix_command_count, mix_command_words);
            // job.json declares this as output-only, so only the test harness
            // supplies initial contents. The captured device oracle covers the
            // output surface; the runner requires every remaining byte to retain
            // this exact canary.
            fill_mix_canary(MIX_GEMM_OUTPUT, 32'hA5C3_5A3C);
            mixed_progress = "GEMM dispatch";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            mix_submit(32'd2, MIX_GEMM_COMMAND, 32'd45, 32'h6E11_0C11,
                       32'd1, "mixed GEMM");
            mixed_progress = "GEMM full-BO readback";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            dump_mix_output(mix_gemm_output_file, MIX_GEMM_OUTPUT, 4096);
            // Repeat the same raw command on the same live top after ACK. The
            // new tag distinguishes this completion from stale status, while
            // the complete second output read proves repeat determinism and
            // preservation of the tail canary.
            mixed_progress = "GEMM repeat dispatch";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            mix_submit(32'd2, MIX_GEMM_COMMAND, 32'd45, 32'h6E11_0C12,
                       32'd1, "mixed repeated GEMM");
            mixed_progress = "GEMM repeat full-BO readback";
            $display("INFO UNIFIED mixed progress=%s time=%0t", mixed_progress, $time);
            dump_mix_output(mix_gemm_repeat_output_file, MIX_GEMM_OUTPUT, 4096);
            $display("PASS YPCB_UNIFIED_MIX_REPEAT op=2 slot=1 tag=6e110c12");
            $display("PASS YPCB_UNIFIED_MIXED_SIX_FAMILY families=6 dispatched_jobs=7 order=ew-add,fdiv,ew-int,conv,pool-page0,gemm,gemm-repeat");
        end

        // ---- 4d. sequencer launch failures reach the RKOP result registers --
        // First make the real EW page latch an engine error using a nonzero but
        // unsupported raw QWORD count. Then submit again: its COMMAND=2 ACK is
        // refused because the page holds an error result, and the subsequent
        // START_ADDRESS write is refused by rk_job_control. The top must report
        // the sequencer's exact step code through RKOP rather than waiting for
        // the dispatcher watchdog. This is deliberately last among engine jobs:
        // the page's error result is sticky until reset.
        begin : SEQUENCER_FAILURE_REPORT
            integer tries;
            logic [31:0] st;
            write_word(PAGE_RKOP + 32'h0c, 32'd2);
            write_word(PAGE_RKOP + 32'h10, 32'd3); // EW-FP16
            write_word(PAGE_RKOP + 32'h14, EW_CMD_BANK);
            write_word(PAGE_RKOP + 32'h18, 32'd1); // nonzero, rejected by EW DMA
            write_word(PAGE_RKOP + 32'h1c, 32'hD15C_E001);
            write_word(PAGE_RKOP + 32'h0c, 32'd1);
            tries = 0;
            read_word(PAGE_RKOP + 32'h08, st);
            while ((st[5] == 1'b0) && (tries < 120)) begin
                read_word(PAGE_RKOP + 32'h08, st);
                tries = tries + 1;
            end
            if (st[5] !== 1'b1)
                $fatal(1, "UNIFIED malformed EW descriptor did not terminate: STATUS=%08x",
                       st);
            expect_word(PAGE_RKOP + 32'h28, 32'd7,
                        "EW engine failure uses RKOP code 0x07");
            expect_word(PAGE_RKOP + 32'h30, 32'd7,
                        "EW DMA error code is forwarded");
            expect_word(PAGE_RKOP + 32'h20, 32'hD15C_E001,
                        "failed EW descriptor tag is retained");
            read_word(PAGE_RKEW + 32'h08, value);
            if (value[3] !== 1'b1)
                $fatal(1, "EW page did not retain its failed result: STATUS=%08x", value);

            write_word(PAGE_RKOP + 32'h0c, 32'd2);
            write_word(PAGE_RKOP + 32'h10, 32'd3);
            write_word(PAGE_RKOP + 32'h14, EW_CMD_BANK);
            write_word(PAGE_RKOP + 32'h18, 32'd22);
            write_word(PAGE_RKOP + 32'h1c, 32'hD15C_E002);
            write_word(PAGE_RKOP + 32'h0c, 32'd1);
            tries = 0;
            read_word(PAGE_RKOP + 32'h08, st);
            while ((st[5] == 1'b0) && (tries < 120)) begin
                read_word(PAGE_RKOP + 32'h08, st);
                tries = tries + 1;
            end
            if (st[5] !== 1'b1)
                $fatal(1, "UNIFIED refused EW relaunch did not terminate: STATUS=%08x",
                       st);
            expect_word(PAGE_RKOP + 32'h28, 32'd7,
                        "sequencer refusal is host-visible as RKOP code 0x07");
            expect_word(PAGE_RKOP + 32'h30, 32'h11,
                        "sequencer START_ADDRESS refusal code 0x11 is forwarded");
            expect_word(PAGE_RKOP + 32'h20, 32'hD15C_E002,
                        "sequencer failure retains the new descriptor tag");
            expect_word(PAGE_RKOP + 32'h24, 32'd0,
                        "failed launch reports zero completed tasks");
            expect_word(PAGE_RKOP + 32'h2c, 32'd2,
                        "sequencer failure identifies EW slot 2");
            if (dut.seq_error_code !== 8'h11)
                $fatal(1, "sequencer internal failure code=%02x expected 11",
                       dut.seq_error_code);
            checks = checks + 1;
            $display("PASS YPCB_UNIFIED_SEQ_FAILURE result_code=07 engine_code=11 slot=2");
        end

        // ---- 5. deliberate holes must SLVERR, never alias ------------------
        // 0x0002_0000 is the active RKOP descriptor page. The old Image-B
        // pooling-band range after that page (0x0002_1000..0x0002_2FFF) remains
        // an explicit hole; a stale driver must fail closed rather than alias.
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

    // The original 80 ms allowance covered the scaffold and one-family replay,
    // but the first same-instance six-family run reached it after 3,816.565 s
    // wall time with EW/FDIV/ew-int/conv complete and before the pool marker.
    // At that observed rate, 400 ms simulation corresponds to about 5.3 h,
    // within the runner's independent 8 h host timeout. Per-dispatch cycle
    // limits and every result/data assertion remain unchanged.
    initial begin
        #400_000_000;   // 400 ms simulated
        $fatal(1, "UNIFIED timeout phase=%s after %0d checks time=%0t disp_busy=%b disp_done=%b disp_error=%b code=%02x",
               mixed_progress, checks, $time, dut.disp_busy, dut.disp_done,
               dut.disp_error, dut.disp_error_code);
    end
endmodule
